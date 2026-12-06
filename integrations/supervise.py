"""One private ROS discovery domain per container. Stop both halves on failure or SIGTERM."""
import os
import signal
import subprocess
import sys
import time
from pathlib import Path


def main():
    directory = Path(__file__).parent
    mode = os.environ["SOURCE_MODE"]
    source = {
        "ros2": [sys.executable, str(directory / "ros2/publisher.py")],
        "gazebo": ["bash", str(directory / "gazebo/launch.sh")],
    }[mode]
    stopping = False
    children = []

    def stop(signum, frame):
        nonlocal stopping
        stopping = True

    signal.signal(signal.SIGTERM, stop)
    signal.signal(signal.SIGINT, stop)
    try:
        for command in [source, [sys.executable, str(directory / "ros2/bridge.py")]]:
            children.append(subprocess.Popen(command, start_new_session=True))
        while not stopping:
            for proc in children:
                if proc.poll() is not None:
                    print(f"Capture process {proc.args} exited with {proc.returncode}", flush=True)
                    return proc.returncode or 1
            time.sleep(0.25)
        return 0
    finally:
        for proc in children:
            try:
                os.killpg(proc.pid, signal.SIGTERM)
            except ProcessLookupError:
                pass
        for proc in children:
            try:
                proc.wait(timeout=3)
            except subprocess.TimeoutExpired:
                os.killpg(proc.pid, signal.SIGKILL)
                proc.wait()


if __name__ == "__main__":
    sys.exit(main())
