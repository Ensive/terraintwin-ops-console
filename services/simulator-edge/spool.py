"""One small durable outbox and checkpoint per run; each tick is one transaction."""

import json
import sqlite3
import uuid
from datetime import datetime, timezone
from simulation import initial, step, Track


class Spool:
    def __init__(self, path, limit=4096, identity="riverside-edge"):
        self.db = sqlite3.connect(path, timeout=10, isolation_level=None)
        self.db.row_factory = sqlite3.Row
        self.limit = limit
        self.identity = identity
        self.tracks = {}
        self.db.executescript("""
        PRAGMA page_size=4096;
        PRAGMA max_page_count=65536;
        PRAGMA journal_mode=WAL;
        PRAGMA wal_autocheckpoint=512;
        PRAGMA synchronous=FULL;
        PRAGMA busy_timeout=10000;
        PRAGMA journal_size_limit=8388608;
        CREATE TABLE IF NOT EXISTS heartbeat(singleton INTEGER PRIMARY KEY CHECK(singleton=1), tick REAL NOT NULL);
        CREATE TABLE IF NOT EXISTS runs(id TEXT PRIMARY KEY, checkpoint TEXT NOT NULL, epoch TEXT NOT NULL, seq INTEGER NOT NULL);
        CREATE TABLE IF NOT EXISTS queue(id TEXT PRIMARY KEY,run_id TEXT NOT NULL,sim_time_ms INTEGER NOT NULL,kind TEXT NOT NULL,body TEXT NOT NULL);
        CREATE INDEX IF NOT EXISTS queue_run ON queue(run_id);
        CREATE TABLE IF NOT EXISTS inflight(id TEXT PRIMARY KEY,run_id TEXT NOT NULL);
        CREATE TABLE IF NOT EXISTS loss(run_id TEXT PRIMARY KEY,start_ms INTEGER,end_ms INTEGER,n INTEGER);
        """)

    def close(self):
        self.db.close()

    def atomic(self, action):
        self.db.execute("BEGIN IMMEDIATE")
        try:
            result = action()
            self.db.execute("COMMIT")
            return result
        except BaseException:
            if self.db.in_transaction:
                self.db.rollback()
            raise

    def new_process_epoch(self):
        self.atomic(lambda: self.db.execute("UPDATE runs SET epoch=?,seq=0", (str(uuid.uuid4()),)))

    def discover(self, run, apply_control=False, scheduled_phase=None):
        def update():
            row = self.db.execute("SELECT checkpoint FROM runs WHERE id=?", (run["id"],)).fetchone()
            if row:
                state = json.loads(row[0])
                # Scenario switches are local lab controls. A remote command requires control polling.
                before = state["run"]
                if scheduled_phase is not None:
                    state["scheduled_phase"] = scheduled_phase
                before["scenario_flags"] = run["scenario_flags"]
                if apply_control and run["control_version"] >= before["control_version"]:
                    before["state"] = run["state"]
                    before["control_version"] = run["control_version"]
                encoded = json.dumps(state)
                if encoded != row[0]:
                    self.db.execute("UPDATE runs SET checkpoint=? WHERE id=?", (encoded, run["id"]))
            else:
                self.db.execute(
                    "INSERT INTO runs VALUES (?,?,?,0)",
                    (run["id"], json.dumps(initial(run)), str(uuid.uuid4())),
                )

        self.atomic(update)

    def apply_offer(self, offer):
        """Execution and its pending receipt are one SQLite transaction."""
        rid = offer["id"]
        cid = offer["delivery_command_id"]

        def apply():
            row = self.db.execute("SELECT checkpoint FROM runs WHERE id=?", (rid,)).fetchone()
            state = json.loads(row[0])
            local = state["run"]
            if state.get("receipt"):
                return state["receipt"]
            expiry = datetime.fromisoformat(offer["delivery_expires_at"])
            if offer["control_version"] != local["control_version"] + 1:
                return None
            receipt = {
                "command_id": cid,
                "control_version": offer["control_version"],
                "applied_sim_time_ms": state["time"],
            }
            action = offer.get("delivery_action")
            checkpoint_at = datetime.now(timezone.utc)
            target = offer["state"]
            current = local["state"]
            allowed = {
                "start": {"ready": "running"},
                "hold": {"running": "holding", "returning": "holding"},
                "resume": {"holding": "running"},
                "return_home": {"holding": "returning", "running": "returning"},
                "abort": {key: "aborted" for key in ("ready", "running", "returning", "holding")},
                "repeat_capture": {"holding": "holding", "running": "running"},
            }
            if action is None:  # pre-upgrade offer
                if expiry <= checkpoint_at:
                    return None
                action = next(
                    (
                        name
                        for name, states in allowed.items()
                        if name != "repeat_capture" and states.get(current) == target
                    ),
                    None,
                )
            if expiry <= checkpoint_at:
                receipt.update(status="expired", reason="Command expired before simulator checkpoint")
            elif allowed.get(action, {}).get(current) != target or state["complete"] and action != "abort":
                receipt.update(status="rejected", reason="Simulator state changed before execution")
            elif local["scenario_flags"]["link_down"]:
                receipt.update(status="rejected", reason="Simulator link unavailable at execution")
            elif action in ("return_home", "repeat_capture") and (
                local["scenario_flags"].get("gnss_degraded")
                or state["last_quality"] != "nominal"
                or any(
                    asset not in state["last_fix"]
                    or not 0 <= state["time"] - state["last_fix"][asset]["time"] < 3000
                    for asset in ("uav-01", "ugv-01")
                )
            ):
                receipt.update(
                    status="rejected", reason="Fresh GNSS measurements required for both assets at execution"
                )
            elif action == "repeat_capture" and "debris" not in state["found"]:
                receipt.update(status="rejected", reason="No blocked checkpoint in simulator record")
            else:
                local["state"] = target
                local["control_version"] = offer["control_version"]
                if action == "repeat_capture":
                    # The fixed camera has a deterministic synthetic frame. Its durable
                    # receipt materializes one observation in the authority transaction.
                    receipt["capture_id"] = str(uuid.uuid5(uuid.NAMESPACE_URL, f"terrain/{rid}/{cid}"))
                    receipt["captured_at"] = checkpoint_at.isoformat()
            state["receipt"] = receipt
            self.db.execute("UPDATE runs SET checkpoint=? WHERE id=?", (json.dumps(state), rid))
            return receipt

        return self.atomic(apply)

    def confirm_receipt(self, rid, receipt):
        def confirm():
            row = self.db.execute("SELECT checkpoint FROM runs WHERE id=?", (rid,)).fetchone()
            state = json.loads(row[0])
            if state.get("receipt") == receipt:
                del state["receipt"]
                self.db.execute("UPDATE runs SET checkpoint=? WHERE id=?", (json.dumps(state), rid))

        self.atomic(confirm)

    def runs(self):
        # Finished outboxes must still drain after an abort, completion or a process crash.
        return [
            json.loads(row[0])
            for row in self.db.execute("""SELECT checkpoint FROM runs
            WHERE json_extract(checkpoint,'$.run.state') NOT IN ('completed','aborted')
            OR json_extract(checkpoint,'$.receipt') IS NOT NULL
            OR EXISTS (SELECT 1 FROM queue q WHERE q.run_id=runs.id)
            OR EXISTS (SELECT 1 FROM loss l WHERE l.run_id=runs.id)""")
        ]

    def retire(self, rid):
        """Forget an expired visitor recording only after authoritative retention confirmation."""

        def remove():
            row = self.db.execute("SELECT checkpoint FROM runs WHERE id=?", (rid,)).fetchone()
            state = json.loads(row[0])
            expiry = state["run"]["config"].get("guest_expires_at")
            if not expiry or datetime.fromisoformat(expiry) > datetime.now(timezone.utc):
                raise ValueError("Only expired visitor recordings can be retired")
            summary = {
                "unacknowledged_events": self.count(rid),
                "pending_receipt": state.get("receipt"),
                "pending_loss": self.db.execute("SELECT n FROM loss WHERE run_id=?", (rid,)).fetchone(),
            }
            if summary["pending_loss"]:
                summary["pending_loss"] = summary["pending_loss"][0]
            for table in ("queue", "inflight", "loss"):
                self.db.execute(f"DELETE FROM {table} WHERE run_id=?", (rid,))
            self.db.execute("DELETE FROM runs WHERE id=?", (rid,))
            return summary

        return self.atomic(remove)

    def prune(self):
        """Retain the last 16 terminal checkpoints for local diagnostics."""
        self.atomic(
            lambda: self.db.execute("""DELETE FROM runs WHERE id IN (SELECT id FROM runs
            WHERE json_extract(checkpoint,'$.run.state') IN ('completed','aborted')
            AND json_extract(checkpoint,'$.receipt') IS NULL
            AND NOT EXISTS(SELECT 1 FROM queue WHERE run_id=runs.id)
            AND NOT EXISTS(SELECT 1 FROM loss WHERE run_id=runs.id)
            ORDER BY rowid DESC LIMIT -1 OFFSET 16)""")
        )

    def count(self, rid):
        return self.db.execute("SELECT COUNT(*) FROM queue WHERE run_id=?", (rid,)).fetchone()[0]

    def tick(self, rid, site):
        def generate(state):
            run = state["run"]
            expiry = run["config"].get("guest_expires_at")
            if expiry and datetime.fromisoformat(expiry) <= datetime.now(timezone.utc):
                return []
            if rid not in self.tracks:
                self.tracks[rid] = Track(run["config"]["route"], site.origin)
            return step(state, site, self.tracks[rid])

        self.record(rid, generate)

    def record(self, rid, generate):
        """Atomically normalize a source sample, advance its checkpoint and append canonical inputs."""

        def update():
            row = self.db.execute("SELECT * FROM runs WHERE id=?", (rid,)).fetchone()
            if row is None:
                return
            state = json.loads(row["checkpoint"])
            run = state["run"]
            events = generate(state)
            epoch = state.get("source_epoch", row["epoch"])
            seq = row["seq"] if epoch == row["epoch"] else 0
            event_time = state.get("event_time_ms", state["time"])
            limit = min(self.limit, 40) if run["config"]["scenario"] == "overflow" else self.limit
            count = self.count(rid)
            if events and state["samples"] % 20 == 1:
                events.append(
                    (
                        "diagnostic",
                        None,
                        {
                            "message": "Edge outbox checkpoint",
                            "buffered": count,
                            "generated": state["generated"],
                            "lost": state["lost"],
                        },
                    )
                )
            # Spill facts to a compact durable summary; emit the gap once space is available.
            pending = self.db.execute("SELECT * FROM loss WHERE run_id=?", (rid,)).fetchone()
            if pending and count + len(events) < limit and not run["scenario_flags"]["link_down"]:
                events.append(
                    (
                        "gap",
                        None,
                        {
                            "start_ms": pending["start_ms"],
                            "end_ms": pending["end_ms"],
                            "lost_count": pending["n"],
                        },
                    )
                )
                self.db.execute("DELETE FROM loss WHERE run_id=?", (rid,))
            captured = datetime.now(timezone.utc).isoformat()
            for kind, asset, payload in events:
                seq += 1
                event_id = str(
                    uuid.uuid5(
                        uuid.NAMESPACE_URL,
                        f"terrain/{rid}/{self.identity}/{epoch}/{seq}",
                    )
                )
                event = {
                    "schema_version": 1,
                    "event_id": event_id,
                    "mission_id": run["mission_id"],
                    "run_id": rid,
                    "asset_id": asset,
                    "source_id": self.identity,
                    "source_epoch": epoch,
                    "source_sequence": seq,
                    "sim_time_ms": event_time,
                    "captured_at": captured,
                    "type": kind,
                    "payload": payload,
                }
                self.db.execute(
                    "INSERT INTO queue VALUES(?,?,?,?,?)",
                    (
                        event_id,
                        rid,
                        event_time,
                        kind,
                        json.dumps(event, separators=(",", ":")),
                    ),
                )
            state["generated"] += len(events)
            excess = count + len(events) - limit
            if excess > 0:
                rows = self.db.execute(
                    """SELECT id,sim_time_ms,kind,body FROM queue WHERE run_id=? AND id NOT IN (SELECT id FROM inflight WHERE run_id=?)
                    ORDER BY CASE kind WHEN 'pose' THEN 0 WHEN 'diagnostic' THEN 1 WHEN 'gap' THEN 3 ELSE 2 END,rowid
                    LIMIT ?""",
                    (rid, rid, excess),
                ).fetchall()
                start = min(r["sim_time_ms"] for r in rows)
                end = max(r["sim_time_ms"] for r in rows)
                lost = len(rows)
                for r in rows:
                    if r["kind"] == "gap":
                        payload = json.loads(r["body"])["payload"]
                        start = min(start, payload["start_ms"])
                        end = max(end, payload["end_ms"])
                        lost += payload["lost_count"]
                self.db.execute(
                    """INSERT INTO loss VALUES(?,?,?,?) ON CONFLICT(run_id) DO UPDATE SET
                    start_ms=min(start_ms,excluded.start_ms),end_ms=max(end_ms,excluded.end_ms),n=n+excluded.n""",
                    (rid, start, end, lost),
                )
                self.db.executemany("DELETE FROM queue WHERE id=?", [(r["id"],) for r in rows])
                state["lost"] += len(rows)
            self.db.execute(
                "UPDATE runs SET checkpoint=?,seq=?,epoch=? WHERE id=?",
                (json.dumps(state), seq, epoch, rid),
            )

        self.atomic(update)

    def batch(self, rid, limit=100, reorder=False):
        def reserve():
            rows = self.db.execute(
                "SELECT body FROM queue JOIN inflight USING(id,run_id) WHERE run_id=? ORDER BY queue.rowid",
                (rid,),
            ).fetchall()
            if not rows:
                # Reserve at most three quarters of capacity so recording can continue during a slow request.
                row = self.db.execute("SELECT checkpoint FROM runs WHERE id=?", (rid,)).fetchone()
                if row is None:
                    return []
                scenario = json.loads(row[0])["run"]["config"]["scenario"]
                capacity = min(40, self.limit) if scenario == "overflow" else self.limit
                rows = self.db.execute(
                    "SELECT id,body FROM queue WHERE run_id=? ORDER BY rowid LIMIT ?",
                    (rid, min(limit, max(1, 3 * capacity // 4))),
                ).fetchall()
                self.db.executemany("INSERT INTO inflight VALUES(?,?)", [(r["id"], rid) for r in rows])
            events = [json.loads(r["body"]) for r in rows]
            return list(reversed(events)) if reorder else events

        return self.atomic(reserve)

    def ack(self, rid, sent, acknowledged, duplicates):
        # A partial response acknowledges only named IDs in the submitted batch.
        ids = set(acknowledged) & {e["event_id"] for e in sent}

        def update():
            deleted = self.db.executemany(
                "DELETE FROM queue WHERE run_id=? AND id=?", [(rid, eid) for eid in ids]
            ).rowcount
            self.db.executemany(
                "DELETE FROM inflight WHERE run_id=? AND id=?",
                [(rid, eid) for eid in ids],
            )
            row = self.db.execute("SELECT checkpoint FROM runs WHERE id=?", (rid,)).fetchone()
            if row is None:
                return
            state = json.loads(row[0])
            state["committed"] += deleted
            state["duplicates"] += duplicates
            self.db.execute("UPDATE runs SET checkpoint=? WHERE id=?", (json.dumps(state), rid))

        self.atomic(update)
