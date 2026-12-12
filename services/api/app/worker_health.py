"""Small Docker probe for successful processing passes, including idle queue polls."""

from pathlib import Path
import time

HEARTBEAT = Path("/tmp/terrain-worker-progress")


def progress():
    HEARTBEAT.touch()


def check():
    if not HEARTBEAT.exists() or not 0 <= time.time() - HEARTBEAT.stat().st_mtime < 45:
        raise SystemExit("Media worker stalled. Check worker logs, database connectivity and S3 retries.")


if __name__ == "__main__":
    check()
