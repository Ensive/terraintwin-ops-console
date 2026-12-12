from datetime import datetime
from fastapi import HTTPException
from .db import encode, query, one, rows, uid, now, correlation
from .contracts import event_adapter
from . import packs


def get_run(db, rid, workspace=None, lock=False):
    return one(
        db,
        """SELECT r.* FROM run r JOIN mission m ON m.id=r.mission_id
        WHERE r.id=:rid """
        + (" AND m.workspace=:ws" if workspace is not None else "")
        + (" FOR UPDATE OF r" if lock else ""),
        rid=rid,
        ws=workspace,
    )


SOURCE_PROVENANCE = {
    "deterministic": "Deterministic simulator, fictional Riverside Bridge terrain, synthetic observations.",
    "ros2": "ROS 2 message capture on the fictional Riverside Bridge fixture; recorded simulated asset observations.",
    "gazebo": "Gazebo world state received through ROS 2 on the fictional Riverside Bridge fixture.",
}


def source_mode(run):
    return run["config"].get("source_mode", "deterministic")


def simulator_only(run):
    if source_mode(run) != "deterministic":
        raise HTTPException(409, "Vehicle control is unavailable for observer-only recordings")


def new_run(db, config, rid=None, source="deterministic"):
    if config["terrain_version"] != packs.LEGACY and source != "deterministic":
        raise HTTPException(409, "External capture requires the Riverside fixture")
    config = packs.freeze(config)
    rid = rid or uid()
    inserted = query(
        db,
        "INSERT INTO run(id,mission_id,config) VALUES(:rid,:mid,CAST(:config AS jsonb)) ON CONFLICT DO NOTHING RETURNING id",
        rid=rid,
        mid=config["id"],
        config=encode(
            {
                **config,
                "parameters_version": "kinematics-v1" if source == "deterministic" else "odometry-capture-v1",
                "source_mode": source,
            }
        ),
    ).scalar()
    if inserted is None:
        raise HTTPException(409, f"An active {source} capture already exists or this run ID is in use")
    return get_run(db, rid)


def append(db, run, event):
    """Callers hold the run row lock through transaction commit, including cursor allocation."""
    if (event["run_id"], event["mission_id"]) != (run["id"], run["mission_id"]):
        raise HTTPException(422, "Event scope mismatch")
    next_cursor = run["cursor"] + 1
    inserted = query(
        db,
        """INSERT INTO event(run_id,cursor,event_id,source_id,source_epoch,source_sequence,
        sim_time_ms,type,asset_id,backfilled,body) VALUES (:run_id,:cursor,:event_id,:source_id,:source_epoch,:source_sequence,
        :sim_time_ms,:type,:asset_id,:backfilled,CAST(:body AS jsonb)) ON CONFLICT DO NOTHING RETURNING cursor""",
        **event,
        cursor=next_cursor,
        body=encode(event),
        backfilled=event["sim_time_ms"] < run["sim_time_ms"]
        or (now() - datetime.fromisoformat(event["captured_at"])).total_seconds() > 2,
    ).scalar()
    if inserted is None:
        previous = query(
            db,
            "SELECT body FROM event WHERE run_id=:rid AND event_id=:eid",
            rid=run["id"],
            eid=event["event_id"],
        ).scalar()
        if previous != event:
            raise HTTPException(409, "Event identity reused with conflicting content")
        run["duplicates"] += 1
        return False
    run["cursor"] = next_cursor
    run["sim_time_ms"] = max(run["sim_time_ms"], event["sim_time_ms"])
    if event["type"] == "observation":
        obs = event["payload"]
        query(
            db,
            """INSERT INTO finding(id,run_id,title,description,asset_id,sim_time_ms,location) VALUES
          (:id,:rid,:title,:description,:asset,:clock,ST_SetSRID(ST_Point(:lon,:lat),4326))""",
            id=event["event_id"],
            rid=run["id"],
            title=obs["title"],
            description=obs["description"],
            asset=event["asset_id"],
            clock=event["sim_time_ms"],
            lon=obs["position"][0],
            lat=obs["position"][1],
        )
        if obs.get("fixture"):
            media = uid()
            query(
                db,
                "INSERT INTO media(id,finding_id,input_key,fixture,idem,trace_id) VALUES(:id,:fid,:key,:fixture,'seed',:trace)",
                id=media,
                fid=event["event_id"],
                key=f"{run['id']}/{media}/source",
                fixture=obs["fixture"],
                trace=correlation.get(),
            )
    return True


def append_batch(db, run, batch):
    """Common telemetry batches need one identity lookup and one set-based insertion.

    Small batches and observations share the individual writer, which also creates findings/jobs.
    All writes remain inside the caller's run lock and transaction.
    """
    if len(batch) < 4 or any(e["type"] == "observation" for e in batch):
        for event in batch:
            append(db, run, event)
        return
    seen = {
        r["event_id"]: r["body"]
        for r in rows(
            db,
            "SELECT event_id,body FROM event WHERE run_id=:rid AND event_id=ANY(:ids)",
            rid=run["id"],
            ids=[e["event_id"] for e in batch],
        )
    }
    items = []
    clock = now()
    for event in batch:
        if (event["run_id"], event["mission_id"]) != (run["id"], run["mission_id"]):
            raise HTTPException(422, "Event scope mismatch")
        if event["event_id"] in seen:
            if event != seen[event["event_id"]]:
                raise HTTPException(409, "Event identity reused with conflicting content")
            run["duplicates"] += 1
            continue
        seen[event["event_id"]] = event
        run["cursor"] += 1
        backfilled = (
            event["sim_time_ms"] < run["sim_time_ms"]
            or (clock - datetime.fromisoformat(event["captured_at"])).total_seconds() > 2
        )
        items.append({"body": event, "cursor": run["cursor"], "backfilled": backfilled})
        run["sim_time_ms"] = max(run["sim_time_ms"], event["sim_time_ms"])
    if items:
        count = query(
            db,
            """WITH written AS (
            INSERT INTO event(run_id,cursor,event_id,source_id,source_epoch,source_sequence,
                sim_time_ms,type,asset_id,backfilled,body)
            SELECT body->>'run_id',cursor,body->>'event_id',body->>'source_id',body->>'source_epoch',
                (body->>'source_sequence')::bigint,(body->>'sim_time_ms')::bigint,body->>'type',
                body->>'asset_id',backfilled,body FROM jsonb_to_recordset(CAST(:items AS jsonb))
                AS b(body jsonb,cursor bigint,backfilled boolean)
            ON CONFLICT DO NOTHING RETURNING 1)
            SELECT count(*) FROM written""",
            items=encode(items),
        ).scalar()
        if count != len(items):
            raise HTTPException(409, "Event ID or source sequence conflicts with a committed record")


def flush(db, run):
    query(
        db,
        "UPDATE run SET cursor=:cursor,sim_time_ms=:sim_time_ms,duplicates=:duplicates WHERE id=:id",
        **run,
    )


def emit(db, run, event_type, payload, sim_time_ms=None, *, asset_id=None, event_id=None, captured_at=None):
    clock = run["sim_time_ms"] if sim_time_ms is None else sim_time_ms
    event = dict(
        schema_version=1,
        event_id=event_id or uid(),
        mission_id=run["mission_id"],
        run_id=run["id"],
        asset_id=asset_id,
        source_id="authority",
        source_epoch=run["id"],
        source_sequence=run["cursor"] + 1,
        sim_time_ms=clock,
        captured_at=captured_at if captured_at is not None else now(),
        type=event_type,
        payload=payload,
    )
    append(db, run, event_adapter.validate_python(event).model_dump(mode="json"))
    flush(db, run)


EVENT_SQL = "body || jsonb_build_object('received_at',received_at,'cursor',cursor,'backfilled',backfilled)"


def event_page(db, rid, after, revision, limit):
    page = rows(
        db,
        f"SELECT {EVENT_SQL} e FROM event WHERE run_id=:rid AND cursor>:after AND cursor<=:rev ORDER BY cursor LIMIT :lim",
        rid=rid,
        after=after,
        rev=revision,
        lim=limit,
    )
    return [r["e"] for r in page]


def snapshot(db, run):
    args = dict(rid=run["id"], high=run["cursor"])
    assets = rows(
        db,
        f"""SELECT DISTINCT ON(asset_id) {EVENT_SQL} e FROM event
          WHERE run_id=:rid AND type='pose' AND cursor<=:high ORDER BY asset_id,sim_time_ms DESC,cursor DESC""",
        **args,
    )
    # Reserve room for commands, findings and quality transitions when frequent outbox reports arrive.
    recent = rows(
        db,
        f"""SELECT e FROM (
        (SELECT {EVENT_SQL} e,sim_time_ms,cursor FROM event WHERE run_id=:rid AND cursor<=:high AND type='diagnostic'
            ORDER BY sim_time_ms DESC,cursor DESC LIMIT 40)
        UNION ALL
        (SELECT {EVENT_SQL} e,sim_time_ms,cursor FROM event WHERE run_id=:rid AND cursor<=:high
            AND type NOT IN ('pose','diagnostic') ORDER BY sim_time_ms DESC,cursor DESC LIMIT 40)
        ) recent ORDER BY sim_time_ms,cursor""",
        **args,
    )
    return dict(
        run=run,
        assets=[r["e"] for r in assets],
        events=[r["e"] for r in recent],
        cursor=run["cursor"],
        revision=run["cursor"],
    )
