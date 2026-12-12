"""Entrypoint for independently interruptible Riverside inspection edge."""

import argparse
from datetime import datetime, timezone
import json
import logging
import os
import signal
import threading
import time
import http.client
from urllib.parse import urlsplit
from pathlib import Path

from simulation import run_site, STEP_MS
from spool import Spool

log = logging.getLogger("edge")
BASE = Path(__file__).resolve().parents[2] if len(Path(__file__).resolve().parents) > 2 else Path("/app")
SITE_DIR = Path(os.environ.get("SITE_DIR", BASE / "apps/operator-ui/public/site"))
DB = Path(os.getenv("EDGE_DB", "/data/edge.sqlite"))
LIMIT = int(os.getenv("EDGE_CAPACITY", "4096"))
API = os.getenv("API_URL", "http://api:8000").rstrip("/")
TOKEN = os.getenv("EDGE_TOKEN", "")
closing = threading.Event()


class Transport:
    """One HTTP/1.1 connection owned by the network thread; retries come from the outbox."""

    def __init__(self, url):
        parsed = urlsplit(url)
        connection = http.client.HTTPSConnection if parsed.scheme == "https" else http.client.HTTPConnection
        self.client = connection(parsed.hostname, parsed.port, timeout=4)
        self.prefix = parsed.path.rstrip("/") + "/api"

    def request(self, path, body=None):
        data = json.dumps(body).encode() if body is not None else None
        try:
            self.client.request(
                "POST" if body is not None else "GET",
                self.prefix + path,
                data,
                {
                    "Content-Type": "application/json",
                    "Authorization": "Bearer " + TOKEN,
                },
            )
            response = self.client.getresponse()
            raw = response.read(2 * 1024 * 1024)
            if response.status >= 400:
                raise OSError(f"{path} returned {response.status}")
            return json.loads(raw)
        except (OSError, http.client.HTTPException, ValueError):
            self.client.close()
            raise


def log_event(action, **fields):
    log.info(
        json.dumps(
            {"service": "simulator-edge", "event": action, **fields},
            separators=(",", ":"),
        )
    )


def schedule_link(state):
    """Apply one-time local lab changes through the same authoritative outage gate."""
    if state["run"]["config"]["scenario"] not in ("link_loss", "recovery", "overflow"):
        return None
    if state["run"]["state"] in ("ready", "completed", "aborted"):
        return None
    phase = state.get("scheduled_phase", 0)
    if phase == 0 and state["time"] >= 12000:
        return (1, True)
    if phase == 1 and state["time"] >= 18000:
        return (2, False)
    return None


NETWORK_ERRORS = (OSError, http.client.HTTPException, ValueError, KeyError)


def control_run(spool, request, state, known):
    run = state["run"]
    rid = run["id"]
    expiry = run["config"].get("guest_expires_at")
    if known is None and expiry and datetime.fromisoformat(expiry) <= datetime.now(timezone.utc):
        # A disconnected executor keeps its outbox until the API confirms the workspace is gone.
        retained = request(f"/edge/{rid}/retention")
        if retained.get("retained") is False:
            discarded = spool.retire(rid)
            log_event("expired_guest_recording_removed", run_id=rid, **discarded)
            return
    trigger = schedule_link(state)
    if trigger:
        phase, link_down = trigger
        run = request(f"/edge/{rid}/scenario", {"link_down": link_down})
        spool.discover(run, scheduled_phase=phase)
        log_event("local_scenario", run_id=rid, sim_time_ms=state["time"], link_down=link_down)
    if run["scenario_flags"]["link_down"]:
        return
    receipt = state.get("receipt")
    if receipt:
        request(f"/edge/{rid}/ack", receipt)
        spool.confirm_receipt(rid, receipt)
        return
    if run["state"] in ("completed", "aborted"):
        return
    if (
        known is None
        or known.get("pending_control", True)
        or known["control_version"] != run["control_version"]
    ):
        offer = request(f"/edge/{rid}/control", {"local_control_version": run["control_version"]})
        if offer.get("delivery_command_id"):
            receipt = spool.apply_offer(offer)
            if receipt:
                request(f"/edge/{rid}/ack", receipt)
                spool.confirm_receipt(rid, receipt)
            return
        spool.discover(offer, apply_control=True)
        if offer["control_version"] != run["control_version"]:
            return
    if state["complete"]:
        confirmed = request(
            f"/edge/{rid}/complete",
            {
                "expected_version": run["control_version"],
                "applied_sim_time_ms": state["time"],
            },
        )
        spool.discover(confirmed, apply_control=True)


def controls():
    """Unblock command delivery even while a large telemetry transaction awaits its reply."""
    spool = Spool(DB, LIMIT)
    transport = Transport(API)
    prune_at = 0
    next_report = 0
    backoff = 0.25
    try:
        while not closing.is_set():
            try:
                active = transport.request("/edge/runs")
                discovered = {run["id"]: run for run in active}
                for run in active:
                    spool.discover(run)
                if time.monotonic() >= prune_at:
                    spool.prune()
                    prune_at = time.monotonic() + 60
                report_due = time.monotonic() >= next_report
                if report_due:
                    next_report = time.monotonic() + 1
                for state in spool.runs():
                    rid = state["run"]["id"]
                    try:
                        known = discovered.get(rid)
                        if report_due and known and state["samples"] and state["run"]["state"] == "ready":
                            # An idle device checks in without extending recording history.
                            known = dict(known, pending_control=True)
                        control_run(spool, transport.request, state, known)
                    except NETWORK_ERRORS as err:
                        log_event("control_retry", run_id=rid, error=str(err))
                Path("/tmp/terrain-discovery").touch()
                backoff = 0.25
            except NETWORK_ERRORS as err:
                log_event("discovery_retry", error=str(err), retry_seconds=backoff)
                backoff = min(4, backoff * 2)
            closing.wait(backoff)
    finally:
        transport.client.close()
        spool.close()


def uplink():
    """Each round offers one bounded batch per active run. Failure keeps its reservation."""
    spool = Spool(DB, LIMIT)
    transport = Transport(API)
    was_down = set()
    retry_at = {}
    try:
        while not closing.is_set():
            states = spool.runs()
            ids = {s["run"]["id"] for s in states}
            was_down.intersection_update(ids)
            for rid in retry_at.keys() - ids:
                del retry_at[rid]
            backlog = False
            for state in states:
                run = state["run"]
                rid = run["id"]
                if run["scenario_flags"]["link_down"]:
                    was_down.add(rid)
                    continue
                if time.monotonic() < retry_at.get(rid, 0) or not spool.count(rid):
                    continue
                reorder = rid in was_down or run["config"]["scenario"] == "recovery"
                batch = spool.batch(rid, reorder=reorder)
                if not batch:
                    continue
                try:
                    path = f"/edge/{rid}/events"
                    body = {"events": batch}
                    response = transport.request(path, body)
                    duplicates = response["duplicates"]
                    if rid in was_down:
                        response = transport.request(path, body)
                        duplicates += response["duplicates"]
                        was_down.remove(rid)
                        log_event(
                            "backfill_resumed",
                            run_id=rid,
                            buffered=spool.count(rid),
                            duplicates=duplicates,
                        )
                    spool.ack(rid, batch, response["acknowledged"], duplicates)
                    backlog = backlog or spool.count(rid) >= 8
                except NETWORK_ERRORS as err:
                    log_event("upload_retry", run_id=rid, error=str(err))
                    retry_at[rid] = time.monotonic() + 0.5
            progress = Path("/tmp/terrain-uplink")
            if not progress.exists() or time.time() - progress.stat().st_mtime >= 1:
                progress.touch()
            closing.wait(0.001 if backlog else 0.05)
    finally:
        transport.client.close()
        spool.close()


def run():
    if not TOKEN:
        raise SystemExit("EDGE_TOKEN is required")
    if not 16 <= LIMIT <= 65536:
        raise SystemExit("EDGE_CAPACITY must be 16 to 65536")
    DB.parent.mkdir(parents=True, exist_ok=True)
    unavailable = set()
    spool = Spool(DB, LIMIT)
    spool.new_process_epoch()
    workers = [
        threading.Thread(target=controls, name="edge-controls"),
        threading.Thread(target=uplink, name="edge-uplink"),
    ]
    for worker in workers:
        worker.start()
    next_tick = time.monotonic()
    next_heartbeat = next_tick
    try:
        while not closing.is_set():
            if not all(worker.is_alive() for worker in workers):
                raise RuntimeError("edge network worker exited")
            states = spool.runs()
            ids = {state["run"]["id"] for state in states}
            for old in spool.tracks.keys() - ids:
                del spool.tracks[old]
            for state in states:
                rid = state["run"]["id"]
                if state["run"]["state"] in ("completed", "aborted", "ready") and state["samples"]:
                    if not spool.db.execute("SELECT 1 FROM loss WHERE run_id=?", (rid,)).fetchone():
                        continue
                try:
                    site = run_site(SITE_DIR, state["run"]["config"])
                except (OSError, KeyError, ValueError):
                    if rid not in unavailable:
                        log_event(
                            "restore_site_pack",
                            run_id=rid,
                            version=state["run"]["config"].get("terrain_version"),
                        )
                        unavailable.add(rid)
                    continue
                unavailable.discard(rid)
                spool.tick(rid, site)
            if time.monotonic() >= next_heartbeat:
                now = time.monotonic()
                spool.db.execute(
                    "INSERT INTO heartbeat VALUES(1,?) ON CONFLICT(singleton) DO UPDATE SET tick=excluded.tick",
                    (now,),
                )
                next_heartbeat = now + 1
            next_tick += STEP_MS / 1000
            closing.wait(max(0, next_tick - time.monotonic()))
            if time.monotonic() - next_tick > 1:
                # Process suspension pauses the simulated clock. Never synthesize missing wall time.
                next_tick = time.monotonic()
    finally:
        closing.set()
        for worker in workers:
            worker.join(timeout=10)
        spool.close()


def health():
    """Probe the writable spool and the simulator's monotonic scheduling loop."""
    import sqlite3

    with sqlite3.connect(f"file:{DB}?mode=ro", uri=True) as db:
        row = db.execute("SELECT tick FROM heartbeat WHERE singleton=1").fetchone()
        if not row or not 0 <= time.monotonic() - row[0] < 8:
            raise SystemExit("Simulator heartbeat is stale")
    for loop in ("discovery", "uplink"):
        progress = Path("/tmp/terrain-" + loop)
        if not progress.exists() or not 0 <= time.time() - progress.stat().st_mtime < 45:
            raise SystemExit(f"Simulator {loop} stalled. Check edge retry logs and API connectivity.")
    print("Edge simulator running")


def debug():
    """Local-only simulator console; reports privileged truth and outbox measurements."""
    import sqlite3

    with sqlite3.connect(f"file:{DB}?mode=ro", uri=True) as db:
        for (record,) in db.execute("SELECT checkpoint FROM runs"):
            state = json.loads(record)
            rid = state["run"]["id"]
            outbox = db.execute("SELECT COUNT(*) FROM queue WHERE run_id=?", (rid,)).fetchone()[0]
            print(
                json.dumps(
                    {
                        "source": "local simulation debug",
                        "run_id": rid,
                        "sim_time_ms": state["time"],
                        "truth": state["truth"],
                        "last_reported": state["last_fix"],
                        "buffered": outbox,
                        **{k: state[k] for k in ("generated", "committed", "duplicates", "lost")},
                    },
                    indent=2,
                )
            )


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("action", nargs="?", choices=("run", "debug", "health"), default="run")
    args = parser.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(message)s")
    if args.action == "health":
        health()
    elif args.action == "debug":
        debug()
    else:
        for sig in (signal.SIGINT, signal.SIGTERM):
            signal.signal(sig, lambda *args: closing.set())
        run()
