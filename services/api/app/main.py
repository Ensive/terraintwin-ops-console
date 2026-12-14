import asyncio
from datetime import datetime, timedelta, timezone
import time
from collections import Counter, deque
from threading import Lock
from fastapi import (
    Depends,
    FastAPI,
    File,
    Header,
    HTTPException,
    Query,
    Request,
    Response,
    UploadFile,
    WebSocket,
    WebSocketDisconnect,
)
from fastapi.responses import JSONResponse, PlainTextResponse
from starlette.concurrency import run_in_threadpool
from starlette.requests import ClientDisconnect

from . import commands, decisions, contracts, events, guests, media, packs, plans, security, team
from .db import engine, query, one, rows, uid, log, correlation, audit, encode
from .security import read, operate, edge
from .telemetry import sink, tracer, span

app = FastAPI(title="TerrainTwin simulator API", version="1.0")
app.include_router(team.router)
stats_lock = Lock()
durations = deque(maxlen=1024)
counts = Counter()
ready_lock = Lock()
ready_cache = {"until": 0.0, "ok": False}
CURRENT_SCHEMA = "0008"
READY_TTL = 5


@app.middleware("http")
async def instrument(request: Request, call_next):
    cid = uid()
    token = correlation.set(cid)
    start = time.monotonic()
    admitted = False
    try:
        path = request.url.path
        if security.PUBLIC and path != "/api/health":
            address = guests.client_address(request.headers.get("x-real-ip"))
            if path.startswith("/api/edge/"):
                allowed = guests.start_edge(address)
            else:
                allowed = guests.start_request(address)
                admitted = allowed
            if not allowed:
                return JSONResponse(
                    {"detail": "Public demo request capacity reached"},
                    status_code=429,
                    headers={"Retry-After": "1"},
                )
        origin = request.headers.get("origin")
        write = request.method not in ("GET", "HEAD", "OPTIONS")
        browser_write = write and not request.url.path.startswith("/api/edge/")
        if (origin and (write or security.PUBLIC or security.TEAM) and origin not in security.ORIGINS) or (
            (security.PUBLIC or security.TEAM) and browser_write and origin not in security.ORIGINS
        ):
            response = JSONResponse({"detail": "Untrusted request origin"}, status_code=403)
        elif int(request.headers.get("content-length", "0")) > media.MAX_BYTES + 65536:
            response = JSONResponse({"detail": "Request exceeds maximum size"}, status_code=413)
        else:
            with tracer.start_as_current_span("http.request") as request_span:
                response = await call_next(request)
                request_span.set_attribute(
                    "http.route", getattr(request.scope.get("route"), "path", "unmatched")
                )
                request_span.set_attribute("http.response.status_code", response.status_code)
                request_span.set_attribute("correlation.id", cid)
                if rid := request.path_params.get("rid"):
                    request_span.set_attribute("run.id", rid)
        elapsed = round((time.monotonic() - start) * 1000, 2)
        route = getattr(request.scope.get("route"), "path", "unmatched")
        with stats_lock:
            durations.append(elapsed)
            counts[str(response.status_code)] += 1
        response.headers["X-Correlation-ID"] = cid
        if security.TEAM:
            response.headers["X-Terrain-Mode"] = "team"
        if security.PUBLIC or security.TEAM:
            response.headers["Cache-Control"] = "private, no-store"
        if request.method not in ("GET", "HEAD") or response.status_code >= 400:
            log("http", route=route, status=response.status_code, duration_ms=elapsed)
        return response
    finally:
        if admitted:
            guests.finish_request()
        correlation.reset(token)


@app.get("/api/health")
def health():
    return {"ok": True}


def dependencies_ready():
    try:
        with engine.connect() as db:
            if query(db, "SELECT version_num FROM alembic_version").scalar() != CURRENT_SCHEMA:
                raise ValueError("schema")
            one(db, "SELECT PostGIS_Version() v FROM mission WHERE id='riverside-bridge'")
        media.storage().head_bucket(Bucket=media.BUCKET)
        return True
    except Exception as error:
        log("readiness.failed", cause=type(error).__name__)
        return False


@app.get("/api/ready")
def ready():
    if security.PUBLIC:
        # This lock is private to readiness. Concurrent checks share one dependency probe.
        with ready_lock:
            if time.monotonic() >= ready_cache["until"]:
                ready_cache["ok"] = dependencies_ready()
                ready_cache["until"] = time.monotonic() + (READY_TTL if ready_cache["ok"] else 1)
            ok = ready_cache["ok"]
    else:
        ok = dependencies_ready()
    if not ok:
        raise HTTPException(503, "Waiting for schema, seed, or object storage")
    return {"ok": True, "schema": CURRENT_SCHEMA}


@app.post("/api/session")
def login(req: contracts.Login, response: Response, request: Request):
    if security.TEAM:
        raise HTTPException(403, "Use team credentials")
    previous = None
    try:
        previous = security.session(request.cookies.get("terrain_session")).session_id
    except HTTPException:
        pass
    with engine.begin() as db:
        if security.PUBLIC:
            if req.role != "operator":
                raise HTTPException(403, "Public visitors operate their own private simulator workspace")
            if (
                previous
                and query(
                    db,
                    """SELECT 1 FROM browser_session s JOIN guest_quota q ON q.session_id=s.id
                    WHERE s.id=:sid AND s.expires_at>now()""",
                    sid=previous,
                ).scalar()
            ):
                return dict(
                    role="operator", actor="operator", workspace="guest-" + previous, deployment="public"
                )
            sid, workspace = guests.provision(db, guests.client_address(request.headers.get("x-real-ip")))
        else:
            sid, workspace = uid(), "riverside"
            query(
                db,
                """DELETE FROM browser_session s WHERE (s.expires_at<now() OR s.id=:previous)
                AND NOT EXISTS (SELECT 1 FROM guest_quota q WHERE q.session_id=s.id)""",
                previous=previous,
            )
            query(db, "INSERT INTO browser_session(id) VALUES(:sid)", sid=sid)
    response.set_cookie(
        "terrain_session",
        security.signer.dumps([req.role, workspace, sid]),
        httponly=True,
        secure=security.PUBLIC,
        samesite="strict",
        max_age=60 * guests.SESSION_MINUTES if security.PUBLIC else 28800,
    )
    return dict(role=req.role, actor=req.role, workspace=workspace, deployment=security.MODE)


@app.get("/api/session")
def who(identity=Depends(read)):
    return {
        "role": identity.role,
        "actor": identity.actor,
        "workspace": identity.workspace,
        "deployment": security.MODE,
    }


@app.post("/api/session/mode")
def session_mode(req: contracts.SessionMode, identity=Depends(read)):
    with engine.begin() as db:
        return one(
            db,
            """UPDATE browser_session SET epoch=epoch+CASE WHEN mode<>:mode THEN 1 ELSE 0 END,
            mode=:mode WHERE id=:sid AND expires_at>now() RETURNING mode,epoch""",
            mode=req.mode,
            sid=identity.session_id,
        )


@app.get("/api/missions")
def list_missions(
    q: str = Query("", max_length=100),
    site: str = "",
    status: str = "",
    after: str = "",
    limit: int = Query(100, ge=1, le=100),
    identity=Depends(read),
):
    with engine.begin() as db:
        return plans.missions(db, identity.workspace, q=q, site=site, status=status, after=after, limit=limit)


@app.get("/api/missions/{mid}")
def get_mission(mid: str, identity=Depends(read)):
    with engine.begin() as db:
        return plans.mission(db, identity.workspace, mid)


@app.post("/api/missions", status_code=201)
def create(req: contracts.NewMission, identity=Depends(operate)):
    with security.mutation(identity) as db:
        m = plans.create_mission(
            db,
            identity.workspace,
            req.name,
            req.route,
            req.scenario,
            site_id=req.site_id,
            terrain_version=req.terrain_version,
        )
        audit(db, identity.actor, m["id"], "mission.create", "created")
        return m


@app.put("/api/missions/{mid}/plan")
def save(mid: str, req: contracts.Plan, identity=Depends(operate)):
    with security.mutation(identity) as db:
        return plans.revise(db, identity, mid, req)


@app.post("/api/missions/{mid}/runs", status_code=201)
def start_run(mid: str, req: contracts.NewRun = contracts.NewRun(), identity=Depends(operate)):
    with security.mutation(identity) as db:
        query(db, "SELECT pg_advisory_xact_lock(hashtext(:ws))", ws=identity.workspace)
        active = query(
            db,
            """SELECT count(*) FROM run r JOIN mission m ON m.id=r.mission_id
            WHERE m.workspace=:ws AND r.state NOT IN ('completed','aborted')""",
            ws=identity.workspace,
        ).scalar()
        if active >= 32:
            raise HTTPException(
                409, "This workspace has 32 active runs; finish or abort a run before creating another"
            )
        one(
            db,
            "SELECT id FROM mission WHERE id=:mid AND workspace=:ws FOR SHARE",
            mid=mid,
            ws=identity.workspace,
        )
        config = plans.mission(db, identity.workspace, mid)
        if req.expected_revision is not None and req.expected_revision != config["revision"]:
            raise HTTPException(409, "Plan changed; reload before launch")
        if security.TEAM and req.source_mode != "deterministic":
            raise HTTPException(403, "Team mode supports deterministic simulation only")
        if security.PUBLIC:
            if req.source_mode != "deterministic":
                raise HTTPException(403, "Public visitors can start deterministic simulations only")
            total = query(
                db,
                """SELECT count(*) FROM run r JOIN mission m ON m.id=r.mission_id
                WHERE m.workspace=:ws""",
                ws=identity.workspace,
            ).scalar()
            if active >= 2 or total >= guests.MAX_RUNS:
                raise HTTPException(429, "Private workspace allows two active runs and four runs in total")
            expires = query(
                db, "SELECT expires_at FROM browser_session WHERE id=:sid", sid=identity.session_id
            ).scalar_one()
            config["guest_expires_at"] = expires.isoformat()
        run = events.new_run(db, config, source=req.source_mode)
        audit(db, identity.actor, run["id"], "run.create", "ready")
        if req.source_mode != "deterministic":
            commands.transition(db, run, "running", f"{req.source_mode} recording opened")
            audit(db, identity.actor, run["id"], "capture.start", req.source_mode)
        return run


@app.get("/api/missions/{mid}/runs")
def run_list(
    mid: str, status: str = "", after: str = "", limit: int = Query(100, ge=1, le=100), identity=Depends(read)
):
    with engine.begin() as db:
        plans.mission(db, identity.workspace, mid)
        return rows(
            db,
            """SELECT * FROM run WHERE mission_id=:mid AND (:status='' OR state=:status)
            AND (:after='' OR (created_at,id)<(SELECT created_at,id FROM run WHERE id=:after AND mission_id=:mid))
            ORDER BY created_at DESC,id DESC LIMIT :lim""",
            mid=mid,
            status=status,
            after=after,
            lim=limit,
        )


@app.get("/api/runs/{rid}")
def get_run(rid: str, identity=Depends(read)):
    with engine.begin() as db:
        return events.get_run(db, rid, identity.workspace)


@app.post("/api/runs/{rid}/finish-capture")
def finish_capture(rid: str, identity=Depends(operate)):
    with engine.begin() as db:
        run = events.get_run(db, rid, identity.workspace, lock=True)
        security.live_session(db, identity)
        if events.source_mode(run) == "deterministic":
            raise HTTPException(409, "This run uses simulator commands")
        if run["state"] != "completed":
            commands.transition(db, run, "completed", "Operator closed recording")
            audit(db, identity.actor, rid, "capture.finish", "completed")
        return run


@app.get("/api/runs/{rid}/snapshot")
def snapshot(rid: str, identity=Depends(read)):
    with engine.begin() as db:
        return events.snapshot(db, events.get_run(db, rid, identity.workspace))


@app.get("/api/runs/{rid}/decisions")
def decision_history(rid: str, revision: int | None = None, identity=Depends(read)):
    with engine.begin() as db:
        return decisions.history(db, events.get_run(db, rid, identity.workspace), revision)


@app.post("/api/runs/{rid}/decisions/{fid}")
def resolve_decision(rid: str, fid: str, req: contracts.DecisionChoice, identity=Depends(operate)):
    with security.mutation(identity) as db:
        run = events.get_run(db, rid, identity.workspace, True)
        return decisions.choose(db, run, identity, fid, req)


@app.get("/api/runs/{rid}/commands")
def history(rid: str, identity=Depends(read)):
    with engine.begin() as db:
        events.get_run(db, rid, identity.workspace)
        return rows(db, "SELECT * FROM command WHERE run_id=:rid ORDER BY created_at DESC LIMIT 100", rid=rid)


@app.post("/api/runs/{rid}/commands")
def command(rid: str, req: contracts.CommandRequest, identity=Depends(operate)):
    with security.mutation(identity) as db:
        return commands.submit(db, events.get_run(db, rid, identity.workspace, True), identity, req)


@app.post("/api/runs/{rid}/scenario")
def scenario(rid: str, req: contracts.Flags, identity=Depends(operate)):
    with security.mutation(identity) as db:
        return set_scenario(db, rid, req, identity)


@app.post("/api/edge/{rid}/scenario", dependencies=[Depends(edge)])
def scheduled_scenario(rid: str, req: contracts.Flags):
    with engine.begin() as db:
        run = source_run(db, rid)
        workspace = query(
            db, "SELECT workspace FROM mission WHERE id=:mid", mid=run["mission_id"]
        ).scalar_one()
        return set_scenario(db, rid, req, security.Identity("scenario-scheduler", workspace))


def set_scenario(db, rid, req, identity):
    run = events.get_run(db, rid, identity.workspace, True)
    if identity.session_id:
        security.live_session(db, identity)
    else:
        events.simulator_only(run)
    flags = {**run["scenario_flags"], **req.model_dump(exclude_none=True)}
    query(
        db,
        "UPDATE run SET scenario_flags=CAST(:data AS jsonb) WHERE id=:rid",
        rid=rid,
        data=encode(flags),
    )
    if flags != run["scenario_flags"]:
        audit(db, identity.actor, rid, "local.scenario", encode(flags))
        run["scenario_flags"] = flags
        events.emit(db, run, "diagnostic", {"message": "Local scenario set " + encode(flags)})
        commands.settle(db, run)
    return events.get_run(db, rid)


@app.get("/api/edge/runs")
def edge_runs(
    source_mode: contracts.SourceMode = "deterministic", credential=Depends(security.source_identity)
):
    if source_mode != credential or ((security.PUBLIC or security.TEAM) and source_mode != "deterministic"):
        raise HTTPException(403, "Credential does not match the requested telemetry source")
    with engine.begin() as db:
        return rows(
            db,
            """SELECT r.*,EXISTS(SELECT 1 FROM command c WHERE c.run_id=r.id AND c.status='accepted') pending_control
                FROM run r JOIN mission m ON m.id=r.mission_id WHERE
                ((:public_mode AND r.config ? 'guest_expires_at') OR
                 (:team_mode AND m.workspace LIKE 'team-%') OR
                 (NOT :public_mode AND NOT :team_mode AND m.workspace='riverside'))
                AND COALESCE(r.config->>'source_mode','deterministic')=:mode
                AND r.state NOT IN ('completed','aborted') ORDER BY r.created_at""",
            mode=source_mode,
            public_mode=security.PUBLIC,
            team_mode=security.TEAM,
        )


def source_run(db, rid):
    run = events.get_run(db, rid, None if security.PUBLIC or security.TEAM else "riverside", lock=True)
    if (
        security.TEAM
        and not query(
            db, "SELECT 1 FROM mission WHERE id=:mid AND workspace LIKE 'team-%'", mid=run["mission_id"]
        ).scalar()
    ):
        raise HTTPException(404, "Team recording unavailable")
    if security.PUBLIC and "guest_expires_at" not in run["config"]:
        raise HTTPException(404, "Visitor recording unavailable")
    return run


@app.get("/api/edge/{rid}/retention", dependencies=[Depends(edge)])
def retention(rid: str):
    if not security.PUBLIC:
        raise HTTPException(404, "Public retention is disabled")
    with engine.begin() as db:
        return {
            "retained": bool(
                query(
                    db,
                    """SELECT 1 FROM run WHERE id=:rid
                        AND config ? 'guest_expires_at'""",
                    rid=rid,
                ).scalar()
            )
        }


@app.post("/api/edge/{rid}/control", dependencies=[Depends(edge)])
def control(rid: str, req: contracts.ControlPoll = contracts.ControlPoll()):
    with span("simulator.control", rid), engine.begin() as db:
        run = source_run(db, rid)
        events.simulator_only(run)
        if run["scenario_flags"]["link_down"]:
            raise HTTPException(503, "Edge command channel unavailable")
        if run["state"] == "ready" and req.local_control_version == run["control_version"]:
            query(db, "UPDATE run SET last_report_at=clock_timestamp() WHERE id=:rid", rid=rid)
        return commands.settle(db, run, poll=req)


@app.post("/api/edge/{rid}/ack", dependencies=[Depends(edge)])
def acknowledge(rid: str, receipt: contracts.Receipt):
    with span("simulator.receipt", rid), engine.begin() as db:
        run = source_run(db, rid)
        events.simulator_only(run)
        if run["scenario_flags"]["link_down"]:
            raise HTTPException(503, "Edge command channel unavailable")
        return commands.acknowledge(db, run, receipt)


@app.post("/api/edge/{rid}/complete", dependencies=[Depends(edge)])
def complete(rid: str, req: contracts.Version):
    with engine.begin() as db:
        run = source_run(db, rid)
        events.simulator_only(run)
        if run["state"] == "completed":
            return run
        if (
            run["scenario_flags"]["link_down"]
            or query(
                db,
                "SELECT 1 FROM command WHERE run_id=:rid AND status='accepted' AND delivery_version IS NOT NULL",
                rid=rid,
            ).scalar()
            or run["control_version"] != req.expected_version
            or run["state"] not in ("running", "returning")
        ):
            raise HTTPException(409, "Cannot complete from current state or link")
        commands.transition(db, run, "completed", "Simulator reached route endpoint", req.applied_sim_time_ms)
        return run


@app.post("/api/edge/{rid}/events")
def ingest(rid: str, req: contracts.Batch, credential=Depends(security.source_identity)):
    with span("ingest.commit", rid, batch_size=len(req.events)), engine.begin() as db:
        run = source_run(db, rid)
        expiry = run["config"].get("guest_expires_at")
        if security.PUBLIC and datetime.now(timezone.utc) >= datetime.fromisoformat(expiry) + timedelta(
            minutes=2
        ):
            raise HTTPException(410, "Visitor recording retention window ended")
        if credential != events.source_mode(run):
            raise HTTPException(403, "Credential does not match the frozen capture mode")
        if run["scenario_flags"]["link_down"]:
            raise HTTPException(503, "Edge telemetry uplink unavailable")
        mode = events.source_mode(run)
        old_cursor = run["cursor"]
        prev = run["duplicates"]
        for event in req.events:
            if (mode != "deterministic" and event.source_id != mode) or (
                mode == "deterministic" and event.source_id in ("ros2", "gazebo")
            ):
                raise HTTPException(422, "Event source does not match the frozen capture mode")
            if event.source_id == "authority":
                raise HTTPException(422, "Reserved source ID")
        events.append_batch(db, run, [e.model_dump(mode="json") for e in req.events])
        for event in req.events:
            if mode == "deterministic" and event.type == "observation" and event.payload.fixture == "debris":
                decisions.trigger(db, run, event)
        if mode != "deterministic" and run["state"] == "completed" and run["cursor"] != old_cursor:
            raise HTTPException(409, "Capture is closed to new observations")
        if run["cursor"] > old_cursor:
            report = max(e.captured_at for e in req.events)
            query(
                db,
                """UPDATE run SET last_report_at=greatest(last_report_at,least(:report,clock_timestamp()))
                    WHERE id=:rid""",
                report=report,
                rid=rid,
            )
        events.flush(db, run)
        result = dict(
            acknowledged=[e.event_id for e in req.events],
            duplicates=run["duplicates"] - prev,
            cursor=run["cursor"],
        )
    log(
        "ingest.committed",
        run_id=rid,
        accepted=len(req.events) - result["duplicates"],
        duplicates=result["duplicates"],
        cursor=result["cursor"],
    )
    return result


@app.get("/api/runs/{rid}/events")
def page(
    rid: str,
    after: int = Query(0, ge=0),
    revision: int | None = Query(None, ge=0),
    limit: int = Query(500, ge=1, le=1000),
    identity=Depends(read),
):
    with engine.begin() as db:
        run = events.get_run(db, rid, identity.workspace)
        high = run["cursor"] if revision is None else revision
        if high > run["cursor"] or after > high:
            raise HTTPException(409, "Cursor unavailable; refresh the run snapshot")
        data = events.event_page(db, rid, after, high, limit)
        cursor = data[-1]["cursor"] if data else after
        return dict(events=data, revision=high, cursor=cursor, has_more=cursor < high)


def live_page(rid, identity, after):
    with engine.begin() as db:
        security.verify_team(db, identity)
        high = one(
            db,
            """SELECT r.cursor FROM run r JOIN mission m ON m.id=r.mission_id
            JOIN browser_session s ON s.id=:sid AND s.expires_at>now()
            WHERE r.id=:rid AND m.workspace=:ws""",
            rid=rid,
            ws=identity.workspace,
            sid=identity.session_id,
        )["cursor"]
        if after > high or high - after > 8192:
            return dict(kind="resync", reason="Cursor outside live catch-up window")
        ev = events.event_page(db, rid, after, high, 256)
        if ev:
            return dict(kind="events", events=ev, cursor=ev[-1]["cursor"])
        return dict(kind="heartbeat", cursor=after)


@app.websocket("/api/runs/{rid}/stream")
async def stream(socket: WebSocket, rid: str, after: int = 0):
    reserved = None
    try:
        if socket.headers.get("origin") not in security.ORIGINS or after < 0:
            await socket.close(code=1008)
            return
        cookie = socket.cookies.get("terrain_session")
        ident = security.session(cookie)
        if security.PUBLIC:
            if not guests.open_stream(ident.session_id):
                await socket.close(code=1013)
                return
            reserved = ident.session_id
        frame = await run_in_threadpool(live_page, rid, ident, after)
        await socket.accept()
        log("stream.open", run_id=rid, after=after)
        last = 0.0
        while True:
            if frame["kind"] != "heartbeat" or time.monotonic() - last >= 1:
                await asyncio.wait_for(socket.send_json(frame), 3)
                last = time.monotonic()
            if frame["kind"] == "resync":
                await socket.close(1013)
                return
            after = frame["cursor"]
            await asyncio.sleep(0.075)
            security.session(cookie)
            frame = await run_in_threadpool(live_page, rid, ident, after)
    except HTTPException:
        await socket.close(code=1008)
    except (TimeoutError, WebSocketDisconnect, ClientDisconnect, OSError):
        return
    finally:
        if reserved:
            guests.close_stream(reserved)


@app.get("/api/runs/{rid}/findings")
def finding_list(rid: str, identity=Depends(read)):
    with engine.begin() as db:
        events.get_run(db, rid, identity.workspace)
        return media.findings(db, rid)


@app.patch("/api/findings/{fid}")
def review(fid: str, req: contracts.Review, identity=Depends(security.review)):
    with security.mutation(identity) as db:
        media.scoped_finding(db, fid, identity.workspace)
        query(db, "UPDATE finding SET status=:status WHERE id=:fid", fid=fid, status=req.status)
        audit(db, identity.actor, fid, "finding.review", req.status)
        return {"id": fid, "status": req.status}


@app.post("/api/findings/{fid}/media", status_code=202)
def attach(
    fid: str, file: UploadFile = File(...), idempotency_key: str = Header(...), identity=Depends(operate)
):
    with security.mutation(identity) as db:
        return media.upload(db, fid, identity, file, idempotency_key)


@app.get("/api/media/{mid}/{variant}")
def download(mid: str, variant: str, identity=Depends(read)):
    if variant not in ("content", "thumbnail"):
        raise HTTPException(404, "Unknown variant")
    with engine.begin() as db:
        data, mime = media.content(db, mid, identity.workspace, variant == "thumbnail")
    return Response(
        data,
        media_type=mime,
        headers={"Cache-Control": "private,max-age=300", "X-Content-Type-Options": "nosniff"},
    )


def diagnostics(db, run):
    rid = run["id"]
    last = rows(
        db,
        """SELECT body->'payload' payload,body->>'captured_at' captured_at,received_at,sim_time_ms FROM event WHERE run_id=:rid AND type='diagnostic'
        AND body->'payload'->>'buffered' IS NOT NULL ORDER BY sim_time_ms DESC,cursor DESC LIMIT 1""",
        rid=rid,
    )
    lost = query(
        db,
        "SELECT COALESCE(sum((body->'payload'->>'lost_count')::bigint),0) FROM event WHERE run_id=:rid AND type='gap'",
        rid=rid,
    ).scalar()
    cmd = rows(db, "SELECT status,count(*) n FROM command WHERE run_id=:rid GROUP BY status", rid=rid)
    report = dict(
        committed=run["cursor"],
        duplicates=run["duplicates"],
        permanent_loss=int(lost),
        edge_buffered=last[0]["payload"]["buffered"] if last else None,
        edge_reported_at=last[0]["captured_at"] if last else None,
        edge_received_at=last[0]["received_at"] if last else None,
        link_down=run["scenario_flags"]["link_down"],
        command_counts={r["status"]: r["n"] for r in cmd},
        traces=sink.recent(rid),
        audit=rows(db, "SELECT * FROM audit WHERE target=:rid ORDER BY id DESC LIMIT 30", rid=rid),
    )
    # Process-wide timings would show every visitor's traffic to each guest.
    if not (security.PUBLIC or security.TEAM):
        with stats_lock:
            timings = sorted(durations)
            report["http_counts"] = dict(counts)
        report["http_sample_count"] = len(timings)
        report["http_p95_ms"] = timings[int((len(timings) - 1) * 0.95)] if timings else None
    return report


@app.get("/api/runs/{rid}/diagnostics")
def diag(rid: str, identity=Depends(read)):
    with engine.begin() as db:
        return diagnostics(db, events.get_run(db, rid, identity.workspace))


@app.get("/api/runs/{rid}/export")
def export(rid: str, format: str = "json", revision: int | None = Query(None, ge=0), identity=Depends(read)):
    with engine.begin() as db:
        run = events.get_run(db, rid, identity.workspace)
        if revision is not None:
            if revision > run["cursor"]:
                raise HTTPException(409, "Recording revision unavailable")
            run["cursor"] = revision
            run["state"] = (
                query(
                    db,
                    """SELECT body->'payload'->>'state' FROM event
                WHERE run_id=:rid AND cursor<=:high AND type='mission_transition'
                ORDER BY sim_time_ms DESC,cursor DESC LIMIT 1""",
                    rid=rid,
                    high=revision,
                ).scalar()
                or "ready"
            )
        findings = media.findings(db, rid, run["cursor"])
        choices = decisions.history(db, run)
        coverage = packs.coverage(db, run, choices)
        records = rows(
            db,
            """SELECT body->'payload' payload,sim_time_ms,type,source_id FROM event
            WHERE run_id=:rid AND cursor<=:high AND type IN ('link_state','gap') ORDER BY sim_time_ms,cursor""",
            rid=rid,
            high=run["cursor"],
        )
    intervals = []
    outage = None
    for rec in records:
        if rec["type"] == "gap":
            intervals.append({"type": "permanent_gap", "source_id": rec["source_id"], **rec["payload"]})
        elif not rec["payload"]["connected"] and outage is None:
            outage = rec["sim_time_ms"]
        elif rec["payload"]["connected"] and outage is not None:
            intervals.append(dict(type="link_outage", start_ms=outage, end_ms=rec["sim_time_ms"]))
            outage = None
    if outage is not None:
        intervals.append(dict(type="link_outage", start_ms=outage, end_ms=None))
    summary = dict(
        run_id=rid,
        state=run["state"],
        route_version=run["config"]["revision"],
        route=run["config"]["route"],
        findings=findings,
        decisions=choices,
        revision=run["cursor"],
        outage_intervals=intervals,
        source_mode=events.source_mode(run),
        site_id=run["config"].get("site_id", "riverside-bridge"),
        terrain_version=run["config"]["terrain_version"],
        scenario=run["config"]["scenario"],
        seed=run["config"].get("seed"),
        briefing=run["config"].get("briefing"),
        criteria=run["config"].get("criteria"),
        coverage=coverage,
        provenance=run["config"].get("attribution", events.SOURCE_PROVENANCE[events.source_mode(run)]),
        caveat="Route completion does not validate inspection coverage. Uncertainty radii are illustrative. Missing observations provide no coverage evidence.",
    )
    if format == "text":
        return PlainTextResponse(
            "\n".join(
                [
                    f"{run['config']['name']} — inspection summary",
                    f"Run {rid} • {run['state']} • route revision {summary['route_version']}",
                    f"{summary['site_id']} / {summary['terrain_version']} · {summary['scenario']}",
                    summary["provenance"],
                    *(
                        [f"Seed {summary['seed']} · {summary['briefing']}", summary["criteria"]]
                        if summary["seed"]
                        else []
                    ),
                    *[f"{i['checkpoint']} · {i['assessment']}" for i in coverage],
                    summary["caveat"],
                    f"{len(findings)} observations",
                    *[
                        f"{i['sim_time_ms']}ms · {i['recorded_at'].isoformat()} · {i['state']} · "
                        f"{i['detail']['trigger']} · {i['detail'].get('actor', 'simulator')} · "
                        f"{i['detail'].get('rationale', '')} · {i['detail'].get('reason', '')} · "
                        f"{' / '.join(i['detail']['options'].values())}"
                        for i in choices
                    ],
                    *[
                        f"{f['sim_time_ms'] / 1000:.1f}s • {f['asset_id']} • {f['title']} • {f['status']} • "
                        + ", ".join(m["url"] for m in f["media"])
                        for f in findings
                    ],
                    *[f"{i['type']} {i['start_ms']}–{i['end_ms']} ms" for i in intervals],
                ]
            )
        )
    if format == "geojson":
        return {
            **{k: v for k, v in summary.items() if k not in ("findings", "route")},
            "type": "FeatureCollection",
            "features": [
                dict(
                    type="Feature",
                    geometry=dict(type="LineString", coordinates=summary["route"]),
                    properties={"route_version": summary["route_version"]},
                ),
                *[
                    dict(type="Feature", geometry=dict(type="Point", coordinates=f["position"]), properties=f)
                    for f in findings
                ],
            ],
        }
    if format != "json":
        raise HTTPException(422, "Expected json, geojson or text")
    return summary
