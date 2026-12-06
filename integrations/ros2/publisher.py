"""ROS 2 Jazzy DDS publisher for a scripted inspection path on the local site."""

import math
import os
import rclpy
from rclpy.node import Node
from rclpy.qos import qos_profile_sensor_data
from nav_msgs.msg import Odometry
from sensor_msgs.msg import BatteryState
from rosgraph_msgs.msg import Clock
from builtin_interfaces.msg import Time
from simulation import Site, Track


class RouteSource(Node):
    def __init__(self):
        super().__init__("riverside_scripted_source")
        self.site = Site(os.getenv("SITE_DIR", "/site"))
        self.track = Track(self.site.spec["route"], self.site.origin)
        self.time_ms = 0
        self.clock_tx = self.create_publisher(Clock, "/clock", qos_profile_sensor_data)
        self.odom_tx = {
            asset: self.create_publisher(
                Odometry,
                "/riverside/" + asset.replace("-", "_") + "/odom",
                qos_profile_sensor_data,
            )
            for asset in ("uav-01", "ugv-01")
        }
        self.battery_tx = {
            asset: self.create_publisher(
                BatteryState,
                "/riverside/" + asset.replace("-", "_") + "/battery",
                qos_profile_sensor_data,
            )
            for asset in self.odom_tx
        }
        self.create_timer(0.1, self.tick)

    def tick(self):
        stamp = Time(
            sec=self.time_ms // 1000, nanosec=(self.time_ms % 1000) * 1_000_000
        )
        self.clock_tx.publish(Clock(clock=stamp))
        for asset, publisher in self.odom_tx.items():
            speed = 15.0 if asset == "uav-01" else 3.0
            distance = speed * self.time_ms / 1000
            progress = distance % (2 * self.track.length)
            reverse = progress > self.track.length
            along = 2 * self.track.length - progress if reverse else progress
            e, n, bearing = self.track.at(along, reverse)
            message = Odometry()
            message.header.stamp = stamp
            message.header.frame_id = "map"
            message.child_frame_id = asset.replace("-", "_") + "/base_link"
            pose = message.pose.pose
            pose.position.x = e
            pose.position.y = n
            pose.position.z = self.site.surface(e, n) + (
                26.0 if asset == "uav-01" else 0.0
            )
            yaw = math.radians(90.0 - bearing)
            pose.orientation.z = math.sin(yaw / 2)
            pose.orientation.w = math.cos(yaw / 2)
            message.twist.twist.linear.x = speed
            if self.time_ms % 1000 == 0:
                battery = BatteryState()
                battery.header = message.header
                battery.percentage = max(0.0, 1.0 - self.time_ms / 15_000_000)
                battery.present = True
                battery.power_supply_status = (
                    BatteryState.POWER_SUPPLY_STATUS_DISCHARGING
                )
                for field in (
                    "voltage",
                    "temperature",
                    "current",
                    "charge",
                    "capacity",
                    "design_capacity",
                ):
                    setattr(battery, field, float("nan"))
                self.battery_tx[asset].publish(battery)
            publisher.publish(message)
        self.time_ms += 100


if __name__ == "__main__":
    rclpy.init()
    node = RouteSource()
    try:
        rclpy.spin(node)
    except KeyboardInterrupt:
        pass
    finally:
        node.destroy_node()
        rclpy.try_shutdown()
