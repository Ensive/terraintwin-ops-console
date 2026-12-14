"""Migrate the project's SQLite files on startup and run the edge as its service user."""

import os
from pathlib import Path
import stat
import sys

RUNTIME_UID = 10001
DATA = Path("/data")


def claim_spool():
    DATA.mkdir(exist_ok=True)
    directory = os.open(DATA, os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        # Only the configured SQLite database and its SQLite-managed sidecars belong
        # to the service. Other files on a mounted volume retain their ownership.
        database = Path(os.environ.get("EDGE_DB", "/data/edge.sqlite"))
        if database.parent == DATA:
            for suffix in ("", "-wal", "-shm", "-journal"):
                name = database.name + suffix
                try:
                    fd = os.open(name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=directory)
                except FileNotFoundError:
                    continue
                try:
                    info = os.fstat(fd)
                    if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1:
                        raise ValueError(f"Unexpected SQLite file type: {name}")
                    os.fchown(fd, RUNTIME_UID, RUNTIME_UID)
                finally:
                    os.close(fd)
        os.fchown(directory, RUNTIME_UID, RUNTIME_UID)
    finally:
        os.close(directory)


def main():
    args = sys.argv[1:]
    healthcheck = args == ["--health"]
    if os.geteuid() == 0:
        if not healthcheck:
            claim_spool()
        os.setgroups([])
        os.setgid(RUNTIME_UID)
        os.setuid(RUNTIME_UID)
    if healthcheck:
        args = [sys.executable, "/app/main.py", "health"]
    os.execvp(args[0], args)


if __name__ == "__main__":
    main()
