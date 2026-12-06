"""Measure normal 40 pose events/second through the real edge, API and PostgreSQL."""

import argparse
import json
import time
from pathlib import Path
from edge_drill import Drill, utc, wait


def measure(url):
    d = Drill(url)
    d.call("/session", {"role": "operator"})
    mission = d.call(
        "/missions",
        {
            "name": "Nominal queue measurement · " + utc().strftime("%H%M%S"),
            "scenario": "nominal",
        },
    )
    run = d.call("/missions/" + mission["id"] + "/runs", {})
    d.rid = run["id"]
    d.send("start", 0)
    d.state("running")
    wait("initial poses", lambda: len(d.run_api("/snapshot")["assets"]) == 2)
    samples = []
    phase = "nominal"
    started = time.monotonic()
    while True:
        local = d.debug()
        snap = d.run_api("/snapshot")
        clock = local["sim_time_ms"]
        samples.append(
            {
                "local_sim_ms": clock,
                "latest_committed_pose_ms": min(
                    e["sim_time_ms"] for e in snap["assets"]
                ),
                "local_queue": local["buffered"],
                "generated": local["generated"],
                "committed": local["committed"],
                "phase": phase,
            }
        )
        if phase == "nominal" and clock >= 12000:
            d.run_api("/scenario", {"link_down": True})
            phase = "outage"
        elif phase == "outage" and clock >= 15500:
            d.run_api("/scenario", {"link_down": False})
            phase = "recovery"
        if clock >= 32000:
            break
        time.sleep(1)
    if phase != "recovery":
        raise RuntimeError("Did not execute complete recovery sequence")
    assert d.send("abort", 1)["status"] == "accepted"
    d.state("aborted")
    drain_at = time.monotonic()
    wait("terminal outbox drain", lambda: d.debug()["buffered"] == 0, seconds=120)
    drain_seconds = round(time.monotonic() - drain_at, 2)
    local = d.debug()
    summary = d.run_api("/diagnostics")
    assert local["lost"] == summary["permanent_loss"] == 0
    assert local["generated"] == local["committed"]
    return {
        "measured_at": utc().isoformat(),
        "run_id": d.rid,
        "source": "local simulator + PostgreSQL + same-origin HTTP proxy",
        "pose_rate_hz_per_asset": 20,
        "asset_count": 2,
        "sample_clock": "edge simulation time; HTTP and SQLite debug samples taken successively",
        "terminal_drain_seconds": drain_seconds,
        "measurement_wall_seconds": round(time.monotonic() - started, 2),
        "generated": local["generated"],
        "unique_committed": local["committed"],
        "recovery_duplicates": summary["duplicates"],
        "permanent_loss": summary["permanent_loss"],
        "final_queue": local["buffered"],
        "max_nominal_queue": max(
            x["local_queue"] for x in samples if x["phase"] == "nominal"
        ),
        "max_outage_queue": max(
            x["local_queue"] for x in samples if x["phase"] == "outage"
        ),
        "samples": samples,
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--url", default="http://127.0.0.1:4180")
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()
    body = json.dumps(measure(args.url), indent=2) + "\n"
    if args.output:
        args.output.write_text(body)
    print(body, end="")
