"""A decision is an append-only history. All writers first lock its run."""

from datetime import timedelta
from fastapi import HTTPException
from . import events, contracts
from .db import audit, encode, now, one, query, rows
from .security import live_session

OPTIONS = {
    "repeat": "Request another synthetic frame from the fixed checkpoint camera. Coverage still needs review.",
    "defer": "Leave this checkpoint unverified for the next operator.",
    "close": "Close with incomplete coverage. No additional image will be requested.",
}


def history(db, run, revision=None):
    high = run["cursor"] if revision is None else revision
    if not 0 <= high <= run["cursor"]:
        raise HTTPException(409, "Decision revision unavailable")
    return rows(
        db,
        """SELECT * FROM inspection_decision
        WHERE run_id=:rid AND cursor<=:rev ORDER BY cursor""",
        rid=run["id"],
        rev=high,
    )


def latest(db, run, fid):
    return one(
        db,
        """SELECT * FROM inspection_decision WHERE run_id=:rid AND finding_id=:fid
               ORDER BY version DESC LIMIT 1""",
        rid=run["id"],
        fid=fid,
    )


def record(db, run, previous, state, detail, clock=None):
    fid = previous["finding_id"]
    message = f"Checkpoint {fid} · {state} · {detail.get('reason') or detail['trigger']}"
    events.emit(db, run, "diagnostic", {"message": message}, clock)
    item = one(
        db,
        """INSERT INTO inspection_decision
              (run_id,finding_id,version,cursor,sim_time_ms,expires_at,state,detail)
              VALUES (:rid,:fid,:v,:cursor,:tm,:expires,:state,CAST(:detail AS jsonb)) RETURNING *""",
        rid=run["id"],
        fid=fid,
        v=previous["version"] + 1,
        cursor=run["cursor"],
        tm=run["sim_time_ms"] if clock is None else clock,
        expires=previous["expires_at"],
        state=state,
        detail=encode(detail),
    )
    audit(db, detail.get("actor", "simulator"), run["id"], "inspection.decision", message)
    return item


def trigger(db, run, event):
    fid = event.event_id
    if query(
        db, "SELECT 1 FROM inspection_decision WHERE run_id=:rid AND finding_id=:fid", rid=run["id"], fid=fid
    ).scalar():
        return
    pose = query(
        db,
        """SELECT body->'payload' FROM event WHERE run_id=:rid AND asset_id=:asset
                  AND type='pose' AND sim_time_ms<=:tm ORDER BY sim_time_ms DESC,cursor DESC LIMIT 1""",
        rid=run["id"],
        asset=event.asset_id,
        tm=event.sim_time_ms,
    ).scalar()
    evidence = one(db, "SELECT id FROM media WHERE finding_id=:fid AND idem='seed'", fid=fid)
    detail = dict(
        trigger=event.payload.title + " · debris obscures inspection coverage",
        options=OPTIONS,
        evidence_id=evidence["id"],
        captured_at=event.captured_at.isoformat(),
        position=event.payload.position,
        asset=event.asset_id,
        coverage="unverified",
        capture_age_ms=event.sim_time_ms - pose["measurement_time_ms"] if pose else None,
        uncertainty_m=pose["uncertainty_m"] if pose else None,
    )
    record(
        db,
        run,
        dict(finding_id=fid, version=0, expires_at=now() + timedelta(seconds=120)),
        "open",
        detail,
        event.sim_time_ms,
    )


def choose(db, run, identity, fid, req):
    from .commands import submit, decision

    session = live_session(db, identity)
    if req.actor != identity.actor:
        raise HTTPException(403, "Decision actor does not match session")
    item = latest(db, run, fid)
    request = req.model_dump(mode="json")
    if item["detail"].get("request") == request:
        return item
    if item["state"] != "open" or item["version"] != req.version:
        raise HTTPException(409, "Decision already addressed. Refresh the queue.")
    if not req.rationale.strip():
        raise HTTPException(422, "Enter a rationale")
    if session["epoch"] != req.session_epoch or run["control_version"] != req.expected_version:
        raise HTTPException(409, "Session or run changed. Review before deciding.")
    if not now() < req.expires_at <= now() + timedelta(seconds=30) or item["expires_at"] <= now():
        raise HTTPException(409, "Decision or intent expired")
    detail = dict(
        item["detail"],
        actor=identity.actor,
        rationale=req.rationale,
        choice=req.choice,
        request=request,
        reason=OPTIONS[req.choice],
    )
    if req.choice != "repeat":
        return record(db, run, item, "deferred" if req.choice == "defer" else "closed_incomplete", detail)
    deadline = min(req.expires_at, item["expires_at"])
    status, reason = decision(db, run, "repeat_capture", req.expected_version, deadline)
    if status != "accepted":
        raise HTTPException(409, reason)
    record(db, run, item, "approved", detail)
    submit(
        db,
        run,
        identity,
        contracts.RepeatRequest(
            actor=identity.actor,
            mode="live",
            session_epoch=req.session_epoch,
            expected_version=req.expected_version,
            finding_id=fid,
            expires_at=deadline,
            idempotency_key=req.idempotency_key,
        ),
    )
    return latest(db, run, fid)


def command_outcome(db, run, command, status, reason, clock):
    item = latest(db, run, command["request"]["finding_id"])
    detail = dict(item["detail"], command_id=command["id"], reason=reason)
    if status == "applied":
        detail["repeat_finding_id"] = command["capture_id"]
    record(db, run, item, status, detail, clock)


def capture(db, run, cmd, receipt):
    if not receipt.capture_id or receipt.applied_sim_time_ms is None or receipt.captured_at is None:
        raise HTTPException(409, "Missing simulator capture receipt")
    item = latest(db, run, cmd["request"]["finding_id"])
    detail = item["detail"]
    cmd["capture_id"] = receipt.capture_id
    events.emit(
        db,
        run,
        "observation",
        dict(
            title="Repeat capture · simulated checkpoint camera",
            description="Deterministic replay of the generated debris fixture. The obstruction remains unverified.",
            position=detail["position"],
            fixture="debris",
        ),
        receipt.applied_sim_time_ms,
        asset_id=detail["asset"],
        event_id=receipt.capture_id,
        captured_at=receipt.captured_at,
    )


def expire(db):
    due = rows(
        db,
        """SELECT r.id,d.finding_id FROM inspection_decision d JOIN run r ON r.id=d.run_id
        WHERE d.state='open' AND d.expires_at<=clock_timestamp()
        AND NOT EXISTS (SELECT 1 FROM inspection_decision n WHERE n.run_id=d.run_id
          AND n.finding_id=d.finding_id AND n.version>d.version)
        LIMIT 32 FOR UPDATE OF r SKIP LOCKED""",
    )
    for entry in due:
        run = events.get_run(db, entry["id"])
        item = latest(db, run, entry["finding_id"])
        if item["state"] == "open":
            record(db, run, item, "expired", dict(item["detail"], reason="No decision before deadline"))
