"""Run an end-to-end overflow and restart drill on this project's local Compose stack."""

import argparse
import http.cookiejar
import json
import subprocess
import time
import urllib.request
import uuid
from datetime import datetime, timezone, timedelta
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def utc():
    return datetime.now(timezone.utc)


def wait(label, probe, seconds=25):
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        result = probe()
        if result:
            return result
        time.sleep(0.15)
    raise RuntimeError(f"Timed out waiting for {label}")


class Drill:
    def __init__(self, url):
        self.base = url.rstrip("/") + "/api"
        self.client = urllib.request.build_opener(
            urllib.request.HTTPCookieProcessor(http.cookiejar.CookieJar())
        )
        self.compose = [
            "docker",
            "compose",
            "-p",
            "terraintwin",
            "-f",
            str(ROOT / "compose.yaml"),
        ]
        self.rid = ""
        self.report = {
            "started_at": utc().isoformat(),
            "source": "actual Compose edge, FastAPI, PostgreSQL/PostGIS and S3 worker",
            "checks": {},
        }

    def call(self, path, data=None):
        body = json.dumps(data).encode() if data is not None else None
        req = urllib.request.Request(
            self.base + path, body, headers={"Content-Type": "application/json"}
        )
        with self.client.open(req, timeout=5) as reply:
            return json.load(reply)

    def run_api(self, path, data=None):
        return self.call("/runs/" + self.rid + path, data)

    def debug(self):
        raw = subprocess.check_output(
            [*self.compose, "exec", "-T", "edge", "python", "main.py", "debug"],
            text=True,
        )
        while raw.strip():
            obj, offset = json.JSONDecoder().raw_decode(raw.lstrip())
            if obj["run_id"] == self.rid:
                return obj
            raw = raw.lstrip()[offset:]
        raise RuntimeError("Test run missing from local SQLite checkpoint")

    def send(self, action, version):
        command = dict(
            action=action,
            expected_version=version,
            idempotency_key=str(uuid.uuid4()),
            expires_at=(utc() + timedelta(seconds=15)).isoformat(),
            mode="live",
        )
        outcome = self.run_api("/commands", command)
        retry = self.run_api("/commands", command)
        assert outcome["id"] == retry["id"]
        return outcome

    def state(self, name):
        return wait(name, lambda: self.run_api("")["state"] == name)

    def execute(self, restart):
        checks = self.report["checks"]
        self.call("/session", {"role": "operator"})
        mission = self.call(
            "/missions",
            {
                "name": "Durability drill · " + utc().strftime("%H%M%S"),
                "scenario": "overflow",
            },
        )
        run = self.call("/missions/" + mission["id"] + "/runs", {})
        self.rid = run["id"]
        self.report.update(run_id=self.rid, mission_id=mission["id"])
        assert self.send("start", 0)["status"] == "accepted"
        self.state("running")

        def observed():
            assets = self.run_api("/snapshot")["assets"]
            return (
                assets
                if len(assets) == 2 and min(e["sim_time_ms"] for e in assets) >= 1000
                else None
            )

        old = wait("nonzero timebase", observed)[0]
        if restart:
            subprocess.run([*self.compose, "restart", "edge"], check=True)

            def changed_epoch():
                return next(
                    (
                        e
                        for e in self.run_api("/snapshot")["assets"]
                        if e["source_epoch"] != old["source_epoch"]
                    ),
                    None,
                )

            new = wait("new source epoch", changed_epoch)
            assert new["sim_time_ms"] > old["sim_time_ms"]
            checks["process_restart"] = {
                "before_ms": old["sim_time_ms"],
                "after_ms": new["sim_time_ms"],
                "before_epoch": old["source_epoch"],
                "after_epoch": new["source_epoch"],
            }
        self.run_api("/scenario", {"gnss_degraded": True})

        def stale_fix():
            assets = self.run_api("/snapshot")["assets"]
            return (
                assets
                if len(assets) == 2
                and all(
                    e["payload"]["position_source"] == "last_known"
                    and e["sim_time_ms"] - e["payload"]["measurement_time_ms"] >= 350
                    for e in assets
                )
                else None
            )

        stale = wait("GNSS loss independent of link", stale_fix)
        assert not self.run_api("")["scenario_flags"]["link_down"]
        assert self.send("return_home", 1)["status"] == "rejected"
        checks["gnss"] = {
            "measurement_age_ms": stale[0]["sim_time_ms"]
            - stale[0]["payload"]["measurement_time_ms"],
            "uncertainty_m": stale[0]["payload"]["uncertainty_m"],
            "connected": True,
            "return_home": "rejected",
        }
        self.run_api("/scenario", {"gnss_degraded": False})
        wait(
            "scheduled edge outage",
            lambda: self.run_api("")["scenario_flags"]["link_down"],
        )
        snapshot = self.run_api("/snapshot")
        last_remote = self.run_api("/diagnostics")
        rejected = self.send("hold", 1)
        assert rejected["status"] == "rejected" and "link" in rejected["reason"].lower()

        def overflow():
            info = self.debug()
            return info if info["lost"] > 10 and info["buffered"] == 40 else None

        local = wait("durable outbox overflow", overflow)
        still = self.run_api("/snapshot")
        assert [e["event_id"] for e in snapshot["assets"]] == [
            e["event_id"] for e in still["assets"]
        ]
        assert (
            self.run_api("/diagnostics")["edge_reported_at"]
            == last_remote["edge_reported_at"]
        )
        checks["link_outage"] = {
            "last_remote_pose_ms": snapshot["assets"][0]["sim_time_ms"],
            "local_only_queue": local["buffered"],
            "local_only_lost": local["lost"],
            "local_only_time_ms": local["sim_time_ms"],
            "hold": "rejected",
            "remote_queue_report_frozen": True,
        }
        wait(
            "scheduled recovery",
            lambda: not self.run_api("")["scenario_flags"]["link_down"],
        )

        def reconciled():
            diag = self.run_api("/diagnostics")
            return diag if diag["permanent_loss"] and diag["duplicates"] else None

        diag = wait("gap commit and duplicate recovery", reconciled)
        wait(
            "fresh GNSS and cleared backlog",
            lambda: all(
                e["sim_time_ms"] > 18000 and e["payload"]["position_source"] == "gnss"
                for e in self.run_api("/snapshot")["assets"]
            ),
        )

        def media_ready():
            return next(
                (
                    m
                    for f in self.run_api("/findings")
                    for m in f["media"]
                    if m["status"] == "ready"
                ),
                None,
            )

        media = wait("stored inspection thumbnail", media_ready)
        path = media["thumbnail_url"]
        with self.client.open(self.base.removesuffix("/api") + path) as media_resp:
            image = media_resp.read()
            assert image.startswith(b"\xff\xd8")
        checks["thumbnail"] = {
            "bytes": len(image),
            "media_id": media["id"],
            "type": "jpeg",
        }
        assert self.send("abort", 1)["status"] == "accepted"
        self.state("aborted")
        assert self.send("resume", 1)["status"] == "rejected"
        wait("terminal outbox drain", lambda: self.debug()["buffered"] == 0)
        final = self.run_api("/snapshot")
        hi = final["cursor"]
        all_events = []
        after = 0
        while after < hi:
            page = self.run_api(f"/events?after={after}&revision={hi}&limit=200")
            all_events += page["events"]
            after = page["cursor"]
        assert [e["cursor"] for e in all_events] == list(range(1, hi + 1))
        assert len(set(e["event_id"] for e in all_events)) == hi
        edge = [e for e in all_events if e["source_id"] == "riverside-edge"]
        epochs = {}
        for e in edge:
            epochs.setdefault(e["source_epoch"], []).append(e["sim_time_ms"])
        if restart:
            assert len(epochs) == 2
            assert max(epochs[old["source_epoch"]]) < min(epochs[new["source_epoch"]])
        for asset in final["assets"]:
            poses = [
                e
                for e in edge
                if e["type"] == "pose" and e["asset_id"] == asset["asset_id"]
            ]
            assert (
                asset["event_id"]
                == max(poses, key=lambda e: (e["sim_time_ms"], e["cursor"]))["event_id"]
            )
        assert any(b["sim_time_ms"] < a["sim_time_ms"] for a, b in zip(edge, edge[1:]))
        diag = self.run_api("/diagnostics")
        local = self.debug()
        assert local["lost"] == diag["permanent_loss"] and local["committed"] == len(
            edge
        )
        assert local["generated"] == len(edge) + local["lost"]
        checks["reconciliation"] = {
            "canonical_cursor": hi,
            "unique_edge_events": len(edge),
            "committed_duplicates": diag["duplicates"],
            "permanent_loss": diag["permanent_loss"],
            "generated": local["generated"],
            "buffered": local["buffered"],
            "explicit_gaps": [e["payload"] for e in edge if e["type"] == "gap"],
            "backfilled_records": sum(bool(e["backfilled"]) for e in edge),
            "latest_pose_matches_event_time_replay": True,
            "epochs": {k: [min(v), max(v)] for k, v in epochs.items()},
        }
        checks["terminal"] = {
            "state": final["run"]["state"],
            "delayed_resume": "rejected",
        }
        return self.report | {"finished_at": utc().isoformat()}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--url", default="http://127.0.0.1:4180")
    parser.add_argument(
        "--restart-edge",
        action="store_true",
        help="restart the simulator container for all local runs",
    )
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()
    report = Drill(args.url).execute(args.restart_edge)
    body = json.dumps(report, indent=2) + "\n"
    if args.output:
        args.output.write_text(body)
    print(body, end="")
