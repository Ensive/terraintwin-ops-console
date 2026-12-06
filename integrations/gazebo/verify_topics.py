"""Read-only check of live bridged clock, moving odometry and shared terrain alignment."""

import json
import math
import os
import platform
import time
from pathlib import Path

import rclpy
from nav_msgs.msg import Odometry
from rosgraph_msgs.msg import Clock
from rclpy.qos import qos_profile_sensor_data

from fixture import Riverside
from geo import terrain_height


def seconds(stamp):
    return stamp.sec + stamp.nanosec / 1e9


def verify():
    site = Riverside(Path(os.environ.get("SITE_DIR", "/site")))
    rclpy.init()
    node = rclpy.create_node("inspect_riverside_topics")
    clocks = []
    samples = {"uav_01": [], "ugv_01": []}
    subscriptions = [
        node.create_subscription(Clock, "/clock", lambda m: clocks.append(seconds(m.clock)), qos_profile_sensor_data)
    ]

    def observe(name, message):
        pose = message.pose.pose
        t = seconds(message.header.stamp)
        actual = (pose.position.x, pose.position.y, pose.position.z)
        expected = site.pose(name, t)
        # One physics step can separate the pose command and stamped PostUpdate.
        previous = site.pose(name, max(0, t - 0.01))
        yaw = 2 * math.atan2(pose.orientation.z, pose.orientation.w)
        yaw_error = min(abs(math.remainder(yaw - p[5], 2 * math.pi)) for p in (expected, previous))
        agl = actual[2] - terrain_height(*actual[:2], site.grid, site.heights)
        assert abs(agl - (32 if name == "uav_01" else 0)) < 0.01
        assert yaw_error < 0.001 and math.dist(actual, expected[:3]) < 0.12
        assert message.header.frame_id == "map" and message.child_frame_id == f"{name}/base_link"
        samples[name].append({"time_s": t, "enu_m": actual, "agl_m": agl, "yaw_rad": yaw,
                              "error_m": math.dist(actual, expected[:3])})

    for name in samples:
        subscriptions.append(node.create_subscription(
            Odometry, f"/riverside/{name}/odom",
            lambda m, asset=name: observe(asset, m), qos_profile_sensor_data
        ))

    try:
        deadline = time.monotonic() + 15
        while min(len(x) for x in [clocks, *samples.values()]) < 30 and time.monotonic() < deadline:
            rclpy.spin_once(node, timeout_sec=0.25)
        assert len(clocks) >= 30 and all(b > a for a, b in zip(clocks, clocks[1:])), "clock stalled or reversed"
        assert min(clocks) <= max(s[-1]["time_s"] for s in samples.values()) <= max(clocks) + 0.1
        report = {"arch": platform.machine(), "world": "riverside", "frame": "map",
                  "clock": {"samples": len(clocks), "first_s": clocks[0], "last_s": clocks[-1]}, "assets": {}}
        for name, series in samples.items():
            assert len(series) >= 30 and all(b["time_s"] > a["time_s"] for a, b in zip(series, series[1:]))
            first, last = series[0], series[-1]
            displacement = math.dist(first["enu_m"], last["enu_m"])
            assert displacement > 1, "Gazebo model did not move"
            report["assets"][name] = {
                "topic": f"/riverside/{name}/odom", "samples": len(series), "first": first, "last": last,
                "displacement_m": displacement, "max_route_error_m": max(s["error_m"] for s in series)
            }
        print(json.dumps(report, indent=2))
    finally:
        node.destroy_node()
        rclpy.shutdown()


if __name__ == "__main__":
    verify()
