"""Receive DDS clock/odometry and persist canonical run events. No vehicle command topics."""

import functools
import json
import math
import os
import threading
import time

import rclpy
from nav_msgs.msg import Odometry
from rosgraph_msgs.msg import Clock as ClockMsg
from sensor_msgs.msg import BatteryState
from rclpy.node import Node
from rclpy.qos import QoSProfile, ReliabilityPolicy

from main import Transport, NETWORK_ERRORS
from simulation import Site
from spool import Spool
from normalization import Clock, Sample, normalize
from retention import retire_closed

ASSETS = ("uav-01", "ugv-01")
MODE = os.environ.get("SOURCE_MODE", "ros2")
DB = os.environ.get("EDGE_DB", "/data/bridge.sqlite")
CAPACITY = int(os.environ.get("EDGE_CAPACITY", "4096"))


class Recorder(Node):
    def __init__(self):
        if MODE not in ("ros2", "gazebo"):
            raise ValueError("Unknown recording profile")
        super().__init__("riverside_" + MODE + "_recorder")
        self.site = Site(os.getenv("SITE_DIR", "/site"))
        self.clock_source = Clock()
        self.spool = Spool(DB, CAPACITY, MODE)
        self.batteries = {}
        # Restart during a real disconnection continues previously discovered local recordings.
        self.rec_ids = tuple(
            row[0]
            for row in self.spool.db.execute(
                "SELECT id FROM runs WHERE json_extract(checkpoint,'$.capture_closed') IS NULL AND json_extract(checkpoint,'$.run.state')='running'"
            )
        )
        self.stop_event = threading.Event()
        qos = QoSProfile(depth=32, reliability=ReliabilityPolicy.BEST_EFFORT)
        self.create_subscription(ClockMsg, "/clock", self.clock_message, qos)
        for asset in ASSETS:
            topic = "/riverside/" + asset.replace("-", "_")
            self.create_subscription(
                Odometry, topic + "/odom", functools.partial(self.odometry, asset), qos
            )
            if MODE == "ros2":
                self.create_subscription(
                    BatteryState,
                    topic + "/battery",
                    functools.partial(self.battery, asset),
                    qos,
                )
        self.network = threading.Thread(target=self.upload, name="ros-ingest")
        self.network.start()

    def clock_message(self, message):
        raw = message.clock.sec * 1000 + message.clock.nanosec // 1_000_000
        previous = self.clock_source.epoch
        try:
            self.clock_source.observe(raw)
        except ValueError as error:
            self.get_logger().warning(str(error), throttle_duration_sec=5)
            return
        if previous != self.clock_source.epoch:
            self.batteries.clear()

    def battery(self, asset, message):
        percent = message.percentage
        if not math.isfinite(percent) or not 0 <= percent <= 1:
            return
        stamp = message.header.stamp
        self.batteries[asset] = (
            stamp.sec * 1000 + stamp.nanosec // 1_000_000,
            round(percent * 100, 3),
        )

    def odometry(self, asset, message):
        try:
            sample = Sample.from_odometry(message)
            battery = self.batteries.get(asset)
            pct = (
                battery[1]
                if battery and 0 <= sample.stamp_ms - battery[0] <= 1500
                else None
            )

            def prepare(state):
                if state.get("capture_closed"):
                    return []
                return normalize(
                    state, self.site, asset, sample, self.clock_source, pct
                )

            for rid in self.rec_ids:
                self.spool.record(rid, prepare)
        except ValueError as error:
            self.get_logger().warning(str(error), throttle_duration_sec=5)

    def upload(self):
        spool = Spool(DB, CAPACITY, MODE)
        client = Transport(os.environ.get("API_URL", "http://api:8000"))
        discovery_at = 0
        previous_active = None
        retry_at = {}
        active = {}
        try:
            while not self.stop_event.is_set():
                now = time.monotonic()
                if now >= discovery_at:
                    try:
                        runs = client.request("/edge/runs?source_mode=" + MODE)
                        active = {
                            r["id"]: r
                            for r in runs
                            if r["state"] == "running"
                            and r["config"]["source_mode"] == MODE
                        }
                        for run in active.values():
                            spool.discover(run, apply_control=True)
                        # Assignment publishes a new immutable collection to the DDS callback thread.
                        self.rec_ids = tuple(active)
                        if previous_active != set(active):
                            for summary in retire_closed(spool, active):
                                self.get_logger().info(
                                    "Recording cutoff " + json.dumps(summary)
                                )
                            previous_active = set(active)
                    except NETWORK_ERRORS as error:
                        self.get_logger().warning(str(error), throttle_duration_sec=4)
                    discovery_at = now + 0.25
                pending = [
                    r[0]
                    for r in spool.db.execute(
                        "SELECT DISTINCT run_id FROM queue UNION SELECT run_id FROM loss"
                    )
                ]
                for rid in set(retry_at) - set(pending):
                    del retry_at[rid]
                backlog = False
                for rid in pending:
                    run = active.get(rid)
                    if run and run["scenario_flags"]["link_down"]:
                        continue
                    if retry_at.get(rid, 0) > now:
                        continue
                    try:
                        # Emit a pending loss summary even after the ROS publisher stops.
                        if spool.db.execute(
                            "SELECT 1 FROM loss WHERE run_id=?", (rid,)
                        ).fetchone():
                            spool.record(rid, lambda state: [])
                        batch = spool.batch(rid)
                        if not batch:
                            continue
                        reply = client.request(f"/edge/{rid}/events", {"events": batch})
                        spool.ack(
                            rid, batch, reply["acknowledged"], reply["duplicates"]
                        )
                        backlog = backlog or spool.count(rid) >= 8
                    except NETWORK_ERRORS as error:
                        self.get_logger().warning(str(error), throttle_duration_sec=4)
                        retry_at[rid] = now + 0.5
                self.stop_event.wait(0.002 if backlog else 0.05)
        finally:
            client.client.close()
            spool.close()

    def shutdown(self):
        self.stop_event.set()
        self.network.join(timeout=8)
        self.spool.close()
        self.destroy_node()


if __name__ == "__main__":
    os.makedirs(os.path.dirname(os.path.abspath(DB)), exist_ok=True)
    rclpy.init()
    recorder = Recorder()
    try:
        while rclpy.ok() and recorder.network.is_alive():
            rclpy.spin_once(recorder, timeout_sec=0.25)
        if rclpy.ok() and not recorder.network.is_alive():
            raise RuntimeError("ROS upload loop exited")
    except KeyboardInterrupt:
        pass
    finally:
        recorder.shutdown()
        rclpy.try_shutdown()
