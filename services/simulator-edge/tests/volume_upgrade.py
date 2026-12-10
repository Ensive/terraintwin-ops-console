"""Run inside the edge image as root with a disposable /data and a read-only source mount."""
import os
from pathlib import Path
import subprocess
import sys

EDGE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(EDGE))
from spool import Spool

DB = Path("/data/edge.sqlite")


def populate():
    db = Spool(DB).db
    db.execute("INSERT INTO runs VALUES ('run-1', 'checkpoint-with-receipt', 'before', 8)")
    db.execute("INSERT INTO queue VALUES ('event-8', 'run-1', 14000, 'pose', 'unacknowledged')")
    # Simulate interruption before SQLite closes the WAL. The transaction is committed.
    os._exit(0)


def verify():
    spool = Spool(DB)
    assert spool.db.execute("SELECT checkpoint FROM runs").fetchone()[0] == "checkpoint-with-receipt"
    assert spool.db.execute("SELECT body FROM queue").fetchone()[0] == "unacknowledged"
    spool.new_process_epoch()
    assert spool.db.execute("SELECT epoch FROM runs").fetchone()[0] != "before"
    assert os.geteuid() == os.getegid() == 10001
    assert os.getgroups() == []
    spool.close()


def run():
    assert not DB.exists(), "Use a fresh disposable /data"
    subprocess.run([sys.executable, __file__, "populate"], check=True)
    for path in [DB, Path(str(DB) + "-wal"), Path(str(DB) + "-shm")]:
        assert path.stat().st_uid == 0
    unrelated = DB.parent / "unrelated"
    unrelated.touch()
    for _ in range(2):
        subprocess.run(
            [sys.executable, "/usr/local/bin/edge-entrypoint.py", sys.executable, __file__, "verify"],
            check=True,
        )
    assert unrelated.stat().st_uid == 0
    print("Existing SQLite, WAL, queue, checkpoint, repeat startup and runtime identity passed.")


if __name__ == "__main__":
    {"populate": populate, "verify": verify, "run": run}[sys.argv[1] if len(sys.argv) > 1 else "run"]()
