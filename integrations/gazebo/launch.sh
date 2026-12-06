#!/usr/bin/env bash
set -eo pipefail
source /opt/ros/jazzy/setup.bash
set -u
here=$(cd "$(dirname "$0")" && pwd)
export PYTHONPATH="$here:${TERRAIN_GEO_DIR:-/edge}:${PYTHONPATH:-}"
export GZ_SIM_SYSTEM_PLUGIN_PATH="$here:${GZ_SIM_SYSTEM_PLUGIN_PATH:-}"
export GZ_SIM_RESOURCE_PATH="${GZ_SIM_RESOURCE_PATH:-}"
world=$(mktemp -d)
sim_pid=
bridge_pid=
stop() {
  trap - EXIT INT TERM
  for pid in "$sim_pid" "$bridge_pid"; do
    [[ -z "$pid" ]] || kill -TERM "$pid" 2>/dev/null || true
  done
  wait 2>/dev/null || true
  rm -r -- "$world"
}
trap stop EXIT
trap 'exit 143' TERM
trap 'exit 130' INT
python3 "$here/fixture.py" "$world"
# Fail early if the image lacks the model system or its Python bindings.
python3 -c 'import inspection_motion'
gz sim -r -s -v 3 "$world/riverside.sdf" &
sim_pid=$!
"$(ros2 pkg prefix ros_gz_bridge)/lib/ros_gz_bridge/parameter_bridge" \
  --ros-args -p "config_file:=$here/bridge.yaml" &
bridge_pid=$!
# Both processes are required. If a child exits cleanly on its own the service still failed.
wait -n "$sim_pid" "$bridge_pid"
exit 1
