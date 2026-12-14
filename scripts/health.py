"""Bounded host-level dependency check, independent of the public readiness endpoint."""

import argparse
from concurrent.futures import ThreadPoolExecutor
import subprocess
import sys

VOLUMES = {"db": "/var/lib/postgresql/data", "objects": "/data", "edge": "/data"}
SERVICES = (*VOLUMES, "worker", "api")


def run(*args):
    return subprocess.check_output(
        ["docker", *args], text=True, timeout=12, stderr=subprocess.DEVNULL
    ).strip()


def space_warning(container, service, path, reserve):
    free = (
        int(run("exec", container, "df", "-Pk", path).splitlines()[-1].split()[-3])
        // 1024
    )
    if free < reserve:
        return f"{service} has {free} MiB free, below {reserve} MiB. Pause new jobs and review retention."


def check(project, reserve):
    try:
        # Project service status in two bounded calls, even if a worker is stopped.
        ids = run(
            "ps",
            "-q",
            "--filter",
            f"label=com.docker.compose.project={project}",
            "--filter",
            "label=com.docker.compose.oneoff=False",
        ).split()
        if not ids:
            return ["No running services. Check project and Compose ps."]
        fields = (
            '{{index .Config.Labels "com.docker.compose.service"}} {{.Id}} '
            '{{if .State.Paused}}paused{{else if index .State "Health"}}{{.State.Health.Status}}{{else}}unknown{{end}}'
        )
        rows = [
            line.split() for line in run("inspect", "-f", fields, *ids).splitlines()
        ]
    except subprocess.SubprocessError:
        return ["Project probe failed. Check Docker access."]

    def inspect(service):
        matches = [
            (container, status) for name, container, status in rows if name == service
        ]
        if len(matches) != 1:
            return f"{service} missing or duplicated. Check project and Compose ps."
        container, status = matches[0]
        if status != "healthy":
            return f"{service} {status}. Inspect last 30 log lines and Docker health output."
        if service in VOLUMES:
            try:
                return space_warning(container, service, VOLUMES[service], reserve)
            except (subprocess.SubprocessError, IndexError, ValueError):
                return f"{service} space probe failed. Check Docker access and volume mount."

    with ThreadPoolExecutor(max_workers=3) as executor:
        return list(filter(None, executor.map(inspect, SERVICES)))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--project", required=True)
    parser.add_argument("--reserve-mib", type=int, default=2048)
    args = parser.parse_args()
    faults = check(args.project, args.reserve_mib)
    if faults:
        print("\n".join(faults), file=sys.stderr)
        sys.exit(1)
    print(
        "PostGIS, S3, media worker, simulator and API healthy. Volume reserve available."
    )
