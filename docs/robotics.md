# Optional simulated robotics sources

The core demo runs its deterministic edge without ROS. The two optional Compose profiles add real middleware and source-specific captures to the same local operator console. Each source uses its own container, ROS discovery scope, credential and SQLite outbox. Both profiles target Ubuntu 24.04, ROS 2 Jazzy and Gazebo Harmonic. This combination is listed in the [Gazebo compatibility matrix](https://gazebosim.org/docs/harmonic/ros_installation/). The [ROS–Gazebo bridge](https://github.com/gazebosim/ros_gz/blob/ros2/ros_gz_bridge/README.md) defines the supported message conversions.

## Run and inspect

```bash
make ros-demo
make gazebo-demo
```

Each command opens or resumes a dedicated recording mission, waits for actual odometry for both assets and prints its URL. The ordinary deterministic mission stays available. In a source recording the console identifies the telemetry producer, displays the stored route as an inspection reference and offers **Finish capture**. The private publisher and headless physics world use bundled site data. A plan edit on the console applies to a new deterministic run.

```bash
make ros-finish
make gazebo-finish
```

Finishing freezes the accepted database history at its committed cursor. Restore an injected link outage and let the upload catch up before finishing if full coverage is needed. A completed recording remains available in the mission library, replay workspace and export. The profile's next start opens a new capture. A process restart during capture resumes the current run.

Both launches passed locally with the supported tuple. The ROS 2 run recorded 204 poses and the Gazebo run recorded 342. Each survived a source-clock restart, disabled upload during the simulated link outage, and produced a completed capture that reopened in synchronized 2D/3D replay. Both optional containers were stopped after verification. [ROS 2 report](evidence/ros2-capture.json) · [Gazebo report](evidence/gazebo-capture.json)

## Source and clock contract

| Profile | Position input | Velocity and quality | Run time |
|---|---|---|---|
| ROS 2 | Independent rclpy publisher sends actual nav_msgs/Odometry for the scripted UAV and UGV | Odometry twist and a synthetic sensor_msgs/BatteryState topic. Position quality can be degraded through the simulator scenario controls. | Published rosgraph_msgs/Clock |
| Gazebo | Headless Gazebo publishes model odometry through ros_gz_bridge to the same ROS topic types | Measured simulator odometry for scripted motion. Battery is unavailable. | Gazebo world clock bridged to /clock |

DDS uses the container loopback domain. No robot networks, USB devices or command topics are configured. Geographic normalization converts site-local east/north metres to longitude/latitude, ROS +X-forward orientation to clockwise-from-north heading and local up to origin height and AGL. The recorder samples only published messages. The shared quality overlay retains the last reported fix during a positioning fault. A new source epoch and persisted offset handle clock resets while preserving recorded run time.

Source-specific bearer credentials restrict run discovery and ingestion. The deterministic simulator cannot dispatch or acknowledge vehicle commands for either external recording. One active capture per source mode is enforced transactionally in Postgres. Replay uses the same canonical history reader, bounded worker and renderer interfaces as the core mission.

## Reproduce the acceptance drills

With the requested recording running, the following commands subscribe independently to the three DDS topics, compare raw ENU positions with the application's geographic history, inject the two faults, restart the source container at nonzero run time and finish the recording. The browser check then seeks, selects both the map and terrain view, reloads the recorded state and returns to a current snapshot.

```bash
python3 integrations/verify_capture.py ros2
(cd apps/operator-ui && node tests/capture-replay.mjs ros2)
python3 integrations/verify_capture.py gazebo
(cd apps/operator-ui && node tests/capture-replay.mjs gazebo)
```

The ROS base image is pinned by digest. The Gazebo image adds version 1.0.25 of the architecture-specific ROS bridge and simulator packages from the Noble repositories. The initial download requires registry and apt access. Archive the resulting image to reproduce an identical operating-system dependency set after package repositories change. Allow approximately 4 GiB of extra local disk for both profiles.

The tested aarch64 image installed ros-jazzy-ros-gz-bridge 1.0.25-1noble.20261105.201232, ros-jazzy-ros-gz-sim 1.0.25-1noble.20261106.052704, gz-sim-vendor 0.0.13-1noble.20261030.123046 and rclpy 7.1.13-1noble.20261105.191212. The measured Gazebo Sim version was 8.15.0. See the [recording adapter](../integrations/ros2/README.md) and [world implementation](../integrations/gazebo/README.md).
