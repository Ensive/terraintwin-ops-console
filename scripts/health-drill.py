"""Inject failures only in the dedicated disposable loopback team stack."""

import subprocess
import time

from health import check, space_warning

PROJECT = "terrain-team-drill"


def docker(*args):
    return subprocess.check_output(["docker", *args], text=True, timeout=30).strip()


if __name__ == "__main__":
    assert not (faults := check(PROJECT, 2048)), faults
    for service in ("worker", "edge"):
        container = f"{PROJECT}-{service}-1"
        docker("pause", container)
        try:
            start = time.monotonic()
            faults = check(PROJECT, 2048)
            assert len(faults) == 1 and faults[0].startswith(service + " paused"), (
                faults
            )
            print(
                f"{time.monotonic() - start:.2f} s · {faults[0]} API still healthy.",
                flush=True,
            )
        finally:
            docker("unpause", container)
        # Docker can mark a paused container unhealthy until its next probe.
        # Require a fresh healthy sample and fail any independent dependency fault.
        resumed = time.monotonic()
        while faults := check(PROJECT, 2048):
            assert len(faults) == 1 and faults[0].startswith(service + " "), faults
            assert time.monotonic() - resumed < 45, faults
            time.sleep(1)
        print(f"{service} healthy {time.monotonic() - resumed:.2f} s after unpause", flush=True)

    # Exercise a separate 8 MiB tmpfs to avoid filling a host disk.
    disk = docker(
        "run",
        "--rm",
        "-d",
        "--network",
        "none",
        "--read-only",
        "--tmpfs",
        "/scratch:size=8m",
        "terrain-team-drill-api:local",
        "sleep",
        "180",
    )
    try:
        assert not space_warning(disk, "scratch", "/scratch", 4)
        docker(
            "exec", disk, "dd", "if=/dev/zero", "of=/scratch/fill", "bs=1M", "count=6"
        )
        warning = space_warning(disk, "scratch", "/scratch", 4)
        assert warning and "2 MiB free" in warning
        print(warning)
        docker("exec", disk, "truncate", "-s", "0", "/scratch/fill")
        assert not space_warning(disk, "scratch", "/scratch", 4)
    finally:
        docker("stop", "-t", "1", disk)
    print("Dependency and disk probes returned healthy.")
