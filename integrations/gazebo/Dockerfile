FROM ros:jazzy-ros-base-noble@sha256:c7f97b40c5f31c00622bad14535a1fda6cc4d650f3c4c1b21e898cb68e68f75c
RUN apt-get update && DEBIAN_FRONTEND=noninteractive apt-get install -y --no-install-recommends \
    'ros-jazzy-ros-gz-bridge=1.0.25-1noble.*' 'ros-jazzy-ros-gz-sim=1.0.25-1noble.*' \
    && rm -rf /var/lib/apt/lists/*
