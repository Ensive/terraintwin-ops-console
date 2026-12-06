"""Retire local capture data only after successful, scoped authoritative discovery."""

import json


def retire_closed(spool, active):
    """External recording finish fixes its DB cursor. Count and release every outstanding reservation."""
    db = spool.db

    def reconcile():
        db.execute("""CREATE TABLE IF NOT EXISTS recording_totals(singleton INTEGER PRIMARY KEY,
          finished INTEGER NOT NULL,unacknowledged_at_cutoff INTEGER NOT NULL,unsent_gap_loss INTEGER NOT NULL)""")
        db.execute("INSERT OR IGNORE INTO recording_totals VALUES(1,0,0,0)")
        retired = []
        # API discovery returns all active captures for the token's source mode (bounded by workspace).
        for row in db.execute(
            "SELECT id,checkpoint FROM runs WHERE json_extract(checkpoint,'$.capture_closed') IS NULL"
        ).fetchall():
            rid = row["id"]
            if rid in active:
                continue
            state = json.loads(row["checkpoint"])
            count, first, last = db.execute(
                "SELECT count(*),min(sim_time_ms),max(sim_time_ms) FROM queue WHERE run_id=?",
                (rid,),
            ).fetchone()
            gap = db.execute("SELECT n FROM loss WHERE run_id=?", (rid,)).fetchone()
            lost = gap[0] if gap else 0
            summary = {
                "run_id": rid,
                "unacknowledged_at_cutoff": count,
                "first_ms": first,
                "last_ms": last,
                "unsent_gap_loss": lost,
            }
            state["capture_closed"] = True
            state["cutoff_summary"] = summary
            for table in ("inflight", "queue", "loss"):
                db.execute(f"DELETE FROM {table} WHERE run_id=?", (rid,))
            db.execute(
                "UPDATE runs SET checkpoint=? WHERE id=?", (json.dumps(state), rid)
            )
            db.execute(
                """UPDATE recording_totals SET finished=finished+1,
                unacknowledged_at_cutoff=unacknowledged_at_cutoff+?,unsent_gap_loss=unsent_gap_loss+? WHERE singleton=1""",
                (count, lost),
            )
            retired.append(summary)
        db.execute("""DELETE FROM runs WHERE id IN (SELECT id FROM runs WHERE json_extract(checkpoint,'$.capture_closed')=1
           ORDER BY rowid DESC LIMIT -1 OFFSET 16)""")
        return retired

    return spool.atomic(reconcile)
