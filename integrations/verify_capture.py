"""Exercise the actual local recording profile, its source clock, durable store and quality switches."""
import argparse
import json
import math
import subprocess
import sys
import time
from pathlib import Path

from capture import Client

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "services/simulator-edge"))
from geo import to_local


def until(read, predicate, timeout=40):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        value = read()
        if predicate(value):
            return value
        time.sleep(0.25)
    raise TimeoutError(f"Timed out waiting for {predicate.__name__}")


def main(mode):
    client = Client(mode)
    run = client.locate()
    if run["state"] != "running":
        raise RuntimeError("Start a fresh capture before running this drill.")
    base = "/runs/" + run["id"]
    service = "ros-recording" if mode == "ros2" else "gazebo-recording"
    compose = ["docker", "compose", "-p", "terraintwin", "-f", "compose.yaml", "-f", "integrations/compose.yaml",
               "--profile", "ros" if mode == "ros2" else "gazebo"]
    site = json.loads((ROOT / "apps/operator-ui/public/site/site.json").read_text())

    def latest():
        return {e["asset_id"]: e for e in client.api(base + "/snapshot")["assets"]}

    def pages(after=0):
        high = client.api(base)["cursor"]
        records = []
        while after < high:
            chunk = client.api(f"{base}/events?after={after}&revision={high}&limit=500")["events"]
            if not chunk:
                raise ValueError("Noncontiguous recording page")
            records.extend(chunk)
            after = chunk[-1]["cursor"]
        return records

    normal = until(latest, lambda a: len(a) == 2 and all(e["payload"]["position_source"] == "estimated" for e in a.values()))
    first_cursor = min(e["cursor"] for e in normal.values())
    raw = subprocess.check_output(compose + ["exec", "-T", service, "/ros_entrypoint.sh", "python3", "/integration/sample_topics.py"],
                                  text=True, timeout=35)
    sample = json.loads(raw.strip().splitlines()[-1])
    time.sleep(1.5)
    poses = [e for e in pages(first_cursor - 1) if e["type"] == "pose"]
    errors = {}
    for asset in normal:
        enu = sample[asset]["enu"]
        values = [e["payload"] for e in poses if e["asset_id"] == asset]
        offset = min(math.dist((*to_local(v["position"], site["origin"]), v["origin_height_m"]), enu) for v in values)
        if offset > 2.0:
            raise ValueError(f"{asset} raw ROS sample differs from recorded geographic track by {offset:.2f} m")
        errors[asset] = offset

    try:
        client.api(base + "/scenario", {"gnss_degraded": True})
        degraded = until(latest, lambda a: len(a) == 2 and all(
            e["payload"]["position_source"] == "last_known" and e["sim_time_ms"] > e["payload"]["measurement_time_ms"]
            for e in a.values()))
        client.api(base + "/scenario", {"gnss_degraded": False})
        until(latest, lambda a: len(a) == 2 and all(e["payload"]["position_source"] == "estimated" for e in a.values()))
        client.api(base + "/scenario", {"link_down": True})
        blocked = latest()
        time.sleep(2.5)
        assert latest() == blocked, "Asset snapshot advanced during a total simulated uplink interruption"
    finally:
        client.api(base + "/scenario", {"gnss_degraded": False, "link_down": False})
    restored = until(latest, lambda a: all(a[k]["sim_time_ms"] > e["sim_time_ms"] for k, e in blocked.items()))
    old_epochs = {e["source_epoch"] for e in restored.values()}
    old_ms = max(e["sim_time_ms"] for e in restored.values())
    subprocess.run(compose + ["restart", service], check=True)
    restarted = until(latest, lambda a: len(a) == 2 and all(
        e["source_epoch"] not in old_epochs and e["sim_time_ms"] > old_ms for e in a.values()), timeout=90)
    client.api(base + "/finish-capture", {})
    history = pages()
    poses = [e for e in history if e["type"] == "pose"]
    assert {e["source_id"] for e in poses} == {mode}
    assert [e["cursor"] for e in history] == list(range(1, len(history) + 1))
    by_epoch = {}
    for e in poses:
        limits = by_epoch.setdefault(e["source_epoch"], [e["sim_time_ms"], e["sim_time_ms"]])
        limits[0] = min(limits[0], e["sim_time_ms"])
        limits[1] = max(limits[1], e["sim_time_ms"])
    ranges = sorted(by_epoch.values())
    assert all(prev[1] < nxt[0] for prev, nxt in zip(ranges, ranges[1:])), ranges
    summary = client.api(base + "/export")
    assert summary["source_mode"] == mode and summary["state"] == "completed"
    report = dict(source_mode=mode, mission=run["mission_id"], run=run["id"], url=client.link(run),
                  execution="Actual local ROS messages, subscriber, authenticated ingestion and PostgreSQL recording",
                  observed_topics=sample, nearest_recorded_enu_error_m=errors,
                  degraded_pose={a: e["payload"] for a, e in degraded.items()},
                  outage_snapshot_frozen=True, restart_from_ms=old_ms,
                  restart_to_ms=min(e["sim_time_ms"] for e in restarted.values()),
                  epoch_ranges_ms=by_epoch, canonical_records=len(history), pose_records=len(poses),
                  latest_cursor=history[-1]["cursor"], finished_state=summary["state"])
    dest = ROOT / "docs/evidence" / (mode + "-capture.json")
    dest.write_text(json.dumps(report, indent=2) + "\n")
    print(dest, client.link(run))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("mode", choices=["ros2", "gazebo"])
    main(parser.parse_args().mode)
