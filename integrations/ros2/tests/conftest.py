from pathlib import Path
import sys

repo = Path(__file__).resolve().parents[3]
sys.path[:0] = [str(repo / "integrations/ros2"), str(repo / "services/simulator-edge")]
