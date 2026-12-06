"""Read-only, bounded acceptance probe for the two ROS message topics plus simulation time."""
import json
import sys
import time

import rclpy
from nav_msgs.msg import Odometry
from rclpy.qos import qos_profile_sensor_data
from rosgraph_msgs.msg import Clock


def main():
    rclpy.init()
    node = rclpy.create_node("riverside_capture_probe")
    report = {}
    subscriptions = []

    def sample(asset):
        def receive(msg):
            p, q = msg.pose.pose.position, msg.pose.pose.orientation
            report[asset] = {
                "frame": msg.header.frame_id, "child": msg.child_frame_id,
                "stamp_ms": msg.header.stamp.sec * 1000 + msg.header.stamp.nanosec // 1000000,
                "enu": [p.x, p.y, p.z], "orientation_xyzw": [q.x, q.y, q.z, q.w],
            }
        return receive

    def clock(msg):
        report["clock_ms"] = msg.clock.sec * 1000 + msg.clock.nanosec // 1000000

    try:
        for asset in ["uav-01", "ugv-01"]:
            topic = "/riverside/" + asset.replace("-", "_") + "/odom"
            subscriptions.append(node.create_subscription(Odometry, topic, sample(asset), qos_profile_sensor_data))
        subscriptions.append(node.create_subscription(Clock, "/clock", clock, qos_profile_sensor_data))
        deadline = time.monotonic() + 20
        while len(report) < 3 and time.monotonic() < deadline:
            rclpy.spin_once(node, timeout_sec=0.25)
        if len(report) != 3:
            raise TimeoutError("Missing odometry or /clock from the simulated source")
        print(json.dumps(report))
    finally:
        node.destroy_node()
        rclpy.shutdown()


if __name__ == "__main__":
    sys.exit(main())
