from datetime import timedelta
from fastapi import HTTPException
from .db import now, uid, query, rows, audit, encode, correlation, log
from .events import emit, get_run, source_mode
from .security import live_session, valid_for_delivery
from . import decisions

TRANSITIONS = {
    "repeat_capture": {"running": "running", "holding": "holding"},
    "start": {"ready": "running"},
    "hold": {"running": "holding", "returning": "holding"},
    "resume": {"holding": "running"},
    "return_home": {"holding": "returning", "running": "returning"},
    "abort": {"ready": "aborted", "running": "aborted", "holding": "aborted", "returning": "aborted"},
}


def outcome(db, run, command, status, reason, sim_time_ms=None):
    query(
        db,
        "UPDATE command SET status=:status,reason=:reason WHERE id=:id",
        id=command["id"],
        status=status,
        reason=reason,
    )
    payload = dict(command_id=command["id"], action=command["action"], status=status, reason=reason)
    emit(db, run, "command_lifecycle", payload, sim_time_ms)
    audit(db, command["actor"], run["id"], command["action"], f"{status} · {reason} · {command['id']}")
    if command["action"] == "repeat_capture":
        decisions.command_outcome(db, run, command, status, reason, sim_time_ms)
    log(
        "command." + status,
        run_id=run["id"],
        command_id=command["id"],
        original_trace=command["correlation_id"],
    )
    return {**command, "status": status, "reason": reason}


def decision(db, run, action, version, expiry):
    if source_mode(run) != "deterministic":
        return "rejected", "Observer-only recording; vehicle commands are unavailable"
    if expiry <= now():
        return "expired", "Command expired"
    if expiry > now() + timedelta(seconds=30):
        return "rejected", "Command lifetime exceeds 30 seconds"
    if run["scenario_flags"]["link_down"]:
        return "rejected", "Simulated command link unavailable"
    if version != run["control_version"]:
        return "rejected", "Stale control version"
    if run["state"] not in TRANSITIONS[action]:
        return "rejected", f"Cannot {action} from {run['state']}"
    if action == "repeat_capture":
        last = run["last_report_at"]
        if not last or now() - last >= timedelta(seconds=5):
            return "rejected", "Device report stale or unavailable"
    if action == "return_home":
        fresh = query(
            db,
            """SELECT count(*) FROM (SELECT DISTINCT ON(asset_id) body,received_at,backfilled FROM event
             WHERE run_id=:rid AND type='pose' AND asset_id IN ('uav-01','ugv-01') ORDER BY asset_id,sim_time_ms DESC,cursor DESC) p
             WHERE NOT backfilled AND body->'payload'->>'position_source'='gnss' AND received_at>now()-interval '3 seconds'
             AND :tm-(body->'payload'->>'measurement_time_ms')::bigint < 3000""",
            rid=run["id"],
            tm=run["sim_time_ms"],
        ).scalar()
        if run["scenario_flags"]["gnss_degraded"] or fresh != 2:
            return "rejected", "Return home requires recent GNSS observations for both assets"
    return "accepted", "Waiting for simulator control poll"


def submit(db, run, identity, req):
    session = live_session(db, identity)
    if req.actor != identity.actor:
        raise HTTPException(403, "Command actor does not match the authenticated session")
    context = dict(rid=run["id"], actor=identity.actor, key=req.idempotency_key)
    old = rows(
        db, "SELECT * FROM command WHERE run_id=:rid AND actor=:actor AND idempotency_key=:key", **context
    )
    body = req.model_dump(mode="json")
    if old and "actor" not in old[0]["request"]:
        body.pop("actor")  # Prior local commands bound actor through their unique key.
    if old:
        if old[0]["request"] != body:
            raise HTTPException(409, "Idempotency key already used with different command data")
        return old[0]
    if req.session_epoch != session["epoch"]:
        raise HTTPException(409, "Command belongs to a previous session mode")
    cid = uid()
    cmd = rows(
        db,
        """INSERT INTO command(id,run_id,actor,action,idempotency_key,request,expected_version,expires_at,status,reason,correlation_id,session_id,session_epoch)
        VALUES(:id,:rid,:actor,:action,:key,CAST(:request AS jsonb),:version,:expires,'requested','Request received',:trace,:sid,:epoch) RETURNING *""",
        **context,
        id=cid,
        action=req.action,
        request=encode(body),
        version=req.expected_version,
        expires=req.expires_at,
        trace=correlation.get(),
        sid=identity.session_id,
        epoch=session["epoch"],
    )[0]
    outcome(db, run, cmd, "requested", "Request received")
    return outcome(db, run, cmd, *decision(db, run, req.action, req.expected_version, req.expires_at))


def transition(db, run, state, reason, sim_time_ms=None):
    run["state"] = state
    run["control_version"] += 1
    query(db, "UPDATE run SET state=:state,control_version=:control_version WHERE id=:id", **run)
    emit(db, run, "mission_transition", dict(state=state, reason=reason), sim_time_ms)


def settle(db, run, poll=None):
    pending = rows(
        db,
        """SELECT * FROM command WHERE run_id=:rid AND status='accepted'
        ORDER BY delivery_version DESC NULLS LAST, created_at,id""",
        rid=run["id"],
    )
    for cmd in pending:
        issued = cmd["delivery_version"] is not None
        if issued and (poll is None or poll.local_control_version != run["control_version"]):
            # Only the single durable edge executor can establish that a previous offer never ran.
            break
        status, reason = decision(db, run, cmd["action"], cmd["expected_version"], cmd["expires_at"])
        if status == "accepted" and (
            not valid_for_delivery(db, cmd["session_id"])
            or not query(
                db,
                """SELECT 1 FROM browser_session WHERE id=:sid AND mode='live'
             AND epoch=:epoch AND expires_at>now() FOR SHARE""",
                sid=cmd["session_id"],
                epoch=cmd["session_epoch"],
            ).scalar()
        ):
            status, reason = "rejected", "Operator changed session mode or session expired"
        if status != "accepted":
            outcome(db, run, cmd, status, reason)
            continue
        if poll is not None:
            version = run["control_version"] + 1
            query(
                db,
                """UPDATE command SET delivery_version=:version,reason='Issued; awaiting durable simulator receipt'
                WHERE id=:cid""",
                version=version,
                cid=cmd["id"],
            )
            return {
                **run,
                "state": TRANSITIONS[cmd["action"]][run["state"]],
                "control_version": version,
                "delivery_command_id": cmd["id"],
                "delivery_action": cmd["action"],
                "delivery_expires_at": cmd["expires_at"],
            }
    return {**get_run(db, run["id"]), "delivery_command_id": None}


def expire_undelivered(db):
    """Expire outstanding requests even while the simulator is offline or the UI closed."""
    decisions.expire(db)
    runs = rows(
        db,
        """SELECT r.id FROM run r WHERE EXISTS
        (SELECT 1 FROM command c WHERE c.run_id=r.id AND c.status='accepted' AND c.delivery_version IS NULL
            AND c.expires_at<=clock_timestamp())
        LIMIT 32 FOR UPDATE OF r SKIP LOCKED""",
    )
    for record in runs:
        run = get_run(db, record["id"])
        expired = rows(
            db,
            """SELECT * FROM command WHERE run_id=:rid AND status='accepted' AND delivery_version IS NULL
            AND expires_at<=clock_timestamp() ORDER BY created_at,id""",
            rid=run["id"],
        )
        for cmd in expired:
            outcome(db, run, cmd, "expired", "Command expired before simulator delivery")


def acknowledge(db, run, receipt):
    cmd = rows(
        db, "SELECT * FROM command WHERE run_id=:rid AND id=:cid", rid=run["id"], cid=receipt.command_id
    )
    if not cmd or cmd[0]["delivery_version"] != receipt.control_version:
        raise HTTPException(409, "Unknown simulator delivery")
    cmd = cmd[0]
    if cmd["status"] in ("applied", "rejected", "expired"):
        return run
    if cmd["status"] != "accepted" or receipt.control_version != run["control_version"] + 1:
        raise HTTPException(409, "Receipt does not match outstanding delivery")
    if receipt.status != "applied":
        outcome(
            db,
            run,
            cmd,
            receipt.status,
            receipt.reason or "Simulator declined execution",
            receipt.applied_sim_time_ms,
        )
        return run
    if cmd["action"] == "repeat_capture":
        decisions.capture(db, run, cmd, receipt)
    state = TRANSITIONS[cmd["action"]][run["state"]]
    transition(db, run, state, f"Simulator checkpointed {cmd['action']}", receipt.applied_sim_time_ms)
    outcome(db, run, cmd, "applied", "Confirmed by durable simulator checkpoint", receipt.applied_sim_time_ms)
    return run
