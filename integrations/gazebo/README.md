# Riverside Bridge in Gazebo Harmonic

This headless Gazebo Sim 8 world moves two simulated inspection models over the same terrain used by the console. The application records their Gazebo-produced odometry through an actual ROS 2 Jazzy bridge. The core deterministic-edge demo starts independently.

## Start a recording

Run `make gazebo-demo` from the repository root. The command starts the core stack, opens a dedicated capture, starts the private world and prints the mission URL once both asset messages reach the API. Open the link to inspect the capture. Use `make gazebo-finish` to close it and stop this profile. The Gazebo container uses Ubuntu 24.04, ROS 2 Jazzy and Harmonic from the Jazzy vendor packages. These versions follow the Gazebo project's supported pair. [Dockerfile](Dockerfile) · [Compatibility guidance](https://gazebosim.org/docs/harmonic/ros_installation/) · [Compose profile](../compose.yaml)

## Model and observations

The generator reads `site.json`, `heightmap.json` and the synthetic terrain raster from the read-only local `/site` mount. It writes one OBJ in a temporary directory, including 10,285 vertices, 20,160 triangles, per-vertex normals and UV coordinates. The visual and DART collision shapes share this OBJ. Faces use the southeast-to-northwest diagonal from the web scene and the same metric interpolation as the deterministic simulator. Gazebo requires no external model or tile downloads. [World](riverside.sdf) · [Generator](fixture.py) · [Coordinate functions](../../services/simulator-edge/geo.py)

Both model origins are in metres in the local east/north/up frame. Positive yaw rotates counterclockwise from east and the body points along +X. The model system uses Gazebo simulation time to traverse the fixture route and reverse on reaching an endpoint. The UAV moves at 8 horizontal m/s and 32 m above the local surface. The UGV moves at 3 horizontal m/s with its body-frame origin at the ground contact height. Gazebo's built-in OdometryPublisher reads the updated model poses and computes velocities. This provides a reproducible kinematic integration case. Wheel slip, aerodynamic forces, navigation accuracy and physical inspection coverage are outside its scope. The world follows the original fixture route regardless of operator plan edits. [Motion system](inspection_motion.py) · [Gazebo odometry system](https://gazebosim.org/api/sim/8/classgz_1_1sim_1_1systems_1_1OdometryPublisher.html)

| Gazebo topic | ROS topic | ROS message | Delivery |
|---|---|---|---|
| `/model/uav_01/odometry` | `/riverside/uav_01/odom` | `nav_msgs/msg/Odometry` | 20 Hz, sensor-data QoS |
| `/model/ugv_01/odometry` | `/riverside/ugv_01/odom` | `nav_msgs/msg/Odometry` | 20 Hz, sensor-data QoS |
| `/world/riverside/clock` | `/clock` | `rosgraph_msgs/msg/Clock` | 100 Hz world step, clock QoS |

The one-way parameter bridge carries world clock stamps without wall-clock substitution. Odometry uses parent frame `map` and child frames `uav_01/base_link` and `ugv_01/base_link`. The ROS capture adapter maps the stamps onto a persisted run-relative timeline and opens a new source epoch when its clock resets. Synthetic GNSS/link conditions are applied in that adapter. Battery is unavailable for this source. Operator controls apply to application capture state and the simulated quality scenarios. The world has no vehicle-command subscription. [Topic configuration](bridge.yaml) · [Harmonic-to-ROS bridge](https://github.com/gazebosim/ros_gz/blob/ros2/ros_gz_bridge/README.md) · [Normalizer](../ros2/normalization.py)

## Executed independent topic check

Headless Gazebo Sim 8.15.0 and ros_gz_bridge 1.0.25 ran on arm64 in a dedicated container with networking disabled. Loopback carried local Gazebo Transport and DDS messages. An independent `rclpy` node subscribed to the actual topics, checked frames, clock/odometry monotonicity, quaternion headings, terrain heights, motion and agreement between odometry and the prescribed world-time trajectory. In the final run it received 150 clock messages and 30 messages per asset. Over 1.45 seconds of odometry the UAV moved 11.603 m and the UGV moved 4.350 m. The numerical comparison is a consistency check against scripted positions in the same model. It has no bearing on sensor accuracy in the field. The headless workflow exercises no Gazebo GUI renderer. [Raw readings](topic-smoke.json) · [Assertions](verify_topics.py)

The first run exposed a DART collision-loader failure on mesh faces without vertex normals. After adding normals to the generated OBJ, the world initialized and the measured models moved over the shared mesh. The bridge and simulator now exit together if either process stops. The outer capture supervisor also terminates their private process group on shutdown. [World launcher](launch.sh) · [Capture supervisor](../supervise.py)

To repeat the independent check after building the Gazebo image, run these commands from the repository root. The mounted directories are read-only and the API is outside this test.

```bash
docker run --name tt-gz-check --network none --rm -d \
  -e ROS_DOMAIN_ID=72 -e ROS_AUTOMATIC_DISCOVERY_RANGE=LOCALHOST -e GZ_IP=127.0.0.1 \
  -v "$PWD/integrations/gazebo:/integration/gazebo:ro" \
  -v "$PWD/apps/operator-ui/public/site:/site:ro" \
  -v "$PWD/services/simulator-edge:/edge:ro" \
  terraintwin-jazzy-gazebo:local bash /integration/gazebo/launch.sh
docker exec tt-gz-check bash -c 'source /opt/ros/jazzy/setup.bash && PYTHONPATH="/edge:$PYTHONPATH" python3 /integration/gazebo/verify_topics.py'
docker stop tt-gz-check
```
