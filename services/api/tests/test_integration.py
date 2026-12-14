"""Runs against PostgreSQL/PostGIS and S3. Isolates every invocation in a temporary DB schema."""

import io
import os
from datetime import datetime, timedelta
from pathlib import Path
from uuid import uuid4

import pytest
from alembic import command
from alembic.config import Config
from fastapi.testclient import TestClient
from PIL import Image
from sqlalchemy import event as sqlevent
from starlette.websockets import WebSocketDisconnect

from app import media, security
from app.db import engine, query, now, site, SITE_DIR
from app.main import app
from app.worker import process_job

pytestmark = pytest.mark.skipif(
    os.getenv("RUN_INTEGRATION") != "1", reason="Requires the real PostGIS/S3 stack; set RUN_INTEGRATION=1"
)
HEAD = {"Authorization": "Bearer " + security.TOKEN}


@pytest.fixture(scope="module", autouse=True)
def isolated():
    namespace = "tt_test_" + uuid4().hex
    with engine.begin() as db:
        query(db, "CREATE EXTENSION IF NOT EXISTS postgis")
        query(db, f"CREATE SCHEMA {namespace}")
    engine.dispose()

    def configure(connection, record):
        connection.execute(f"SET search_path TO {namespace},public")
        connection.commit()

    sqlevent.listen(engine, "connect", configure)
    try:
        # Keep the version table inside the disposable schema even if public already has one.
        with engine.begin() as db:
            query(db, "CREATE TABLE alembic_version(version_num varchar(32) PRIMARY KEY)")
        command.upgrade(Config(str(Path(__file__).parents[1] / "alembic.ini")), "head")
        media.ensure_bucket()
        yield
    finally:
        with engine.connect() as db:
            for key in query(db, "SELECT input_key FROM media").scalars():
                for variant in (key, key + ".thumb.jpg"):
                    media.storage().delete_object(Bucket=media.BUCKET, Key=variant)
        sqlevent.remove(engine, "connect", configure)
        engine.dispose()
        with engine.begin() as db:
            query(db, f"DROP SCHEMA {namespace} CASCADE")


@pytest.fixture
def run():
    with TestClient(app) as c:
        assert c.post("/api/session", json={"role": "operator"}).status_code == 200
        m = c.post("/api/missions", json={"name": "Test mission"})
        assert m.status_code == 201, m.text
        r = c.post("/api/missions/" + m.json()["id"] + "/runs", json={})
        assert r.status_code == 201, r.text
        yield c, m.json(), r.json()


def envelope(m, r, seq, tm, kind="pose", payload=None, epoch="source-A"):
    payload = payload or dict(
        position=site()["route"][0],
        agl_m=3,
        origin_height_m=6,
        heading_deg=90,
        battery_pct=75,
        uncertainty_m=2,
        position_source="gnss",
        measurement_time_ms=tm,
        speed_mps=5,
    )
    return dict(
        schema_version=1,
        event_id=str(uuid4()),
        mission_id=m["id"],
        run_id=r["id"],
        asset_id="uav-01",
        source_id="edge",
        source_epoch=epoch,
        source_sequence=seq,
        sim_time_ms=tm,
        captured_at=now().isoformat(),
        type=kind,
        payload=payload,
    )


def ingest(c, r, *ev):
    return c.post(f"/api/edge/{r['id']}/events", headers=HEAD, json={"events": ev})


def intent(action, version, ttl=15):
    return dict(
        action=action,
        mode="live",
        expected_version=version,
        idempotency_key=str(uuid4()),
        expires_at=(now() + timedelta(seconds=ttl)).isoformat(),
    )


def test_postgis_boundary_and_frozen_run(run):
    c, m, r = run
    path = f"/api/missions/{m['id']}/plan"
    plan = dict(expected_revision=1, route=[site()["geofence"][0], site()["route"][0]], scenario="link_loss")
    assert c.put(path, json={**plan, "route": [[0, 0], [1, 1]]}).status_code == 422
    assert c.put(path, json={**plan, "route": [site()["route"][0]] * 2}).status_code == 422
    updated = c.put(path, json=plan)
    assert updated.status_code == 200, updated.text
    assert updated.json()["revision"] == 2
    assert updated.json()["length_m"] > 0
    assert c.put(path, json=plan).status_code == 409
    assert c.get(f"/api/runs/{r['id']}").json()["config"]["revision"] == 1
    assert c.post(f"/api/missions/{m['id']}/runs").json()["config"]["revision"] == 2


def test_lost_ack_and_link_lifecycle(run):
    c, m, r = run
    base = f"/api/runs/{r['id']}"
    url = base + "/commands"
    control = f"/api/edge/{r['id']}/control"
    assert c.post(url, json=intent("resume", 0)).json()["status"] == "rejected"
    assert c.post(url, json=intent("start", 0, -1)).json()["status"] == "expired"
    body = intent("start", 0)
    accepted = c.post(url, json=body).json()
    assert accepted["status"] == "accepted"
    assert c.post(url, json={**body, "action": "abort"}).status_code == 409
    offer = c.post(control, headers=HEAD, json={"local_control_version": 0}).json()
    assert offer["state"] == "running"
    assert c.get(base).json()["state"] == "ready"
    assert c.post(url, json=body).json()["status"] == "accepted"
    retry = c.post(control, headers=HEAD, json={"local_control_version": 0}).json()
    assert retry["delivery_command_id"] == offer["delivery_command_id"]
    ack = control.replace("/control", "/ack")
    receipt = dict(
        command_id=offer["delivery_command_id"],
        control_version=offer["control_version"],
        applied_sim_time_ms=1300,
    )
    assert c.post(ack, headers=HEAD, json=receipt).json()["state"] == "running"
    assert c.post(ack, headers=HEAD, json=receipt).json()["control_version"] == 1
    assert c.post(url, json=body).json()["id"] == accepted["id"]
    assert c.post(url, json=body).json()["status"] == "applied"
    transition = next(
        ev for ev in c.get(base + "/events").json()["events"] if ev["type"] == "mission_transition"
    )
    assert transition["sim_time_ms"] == 1300
    assert c.post(url, json=intent("return_home", 1)).json()["status"] == "rejected"
    assert c.post(url, json=intent("hold", 1)).json()["status"] == "accepted"
    assert c.post(base + "/scenario", json={"link_down": True}).status_code == 200
    assert c.post(control, headers=HEAD).status_code == 503
    assert c.post(url, json=intent("abort", 1)).json()["status"] == "rejected"
    assert ingest(c, r, envelope(m, r, 0, 500)).status_code == 503
    c.post(base + "/scenario", json={"link_down": False})
    assert c.post(control, headers=HEAD).json()["state"] == "running"
    c.post(url, json=intent("abort", 1))
    offer = c.post(control, headers=HEAD, json={"local_control_version": 1}).json()
    assert offer["state"] == "aborted"
    assert (
        c.post(
            ack, headers=HEAD, json=dict(command_id=offer["delivery_command_id"], control_version=2)
        ).json()["state"]
        == "aborted"
    )
    assert c.post(url, json=intent("resume", 1)).json()["status"] == "rejected"
    assert c.post(url, json={**intent("resume", 2), "mode": "replay"}).status_code == 422
    assert c.get(base + "/diagnostics").json()["command_counts"]["applied"] == 2


def test_restart_duplicate_gap_and_stream(run):
    c, m, r = run
    base = f"/api/runs/{r['id']}"
    first = envelope(m, r, 8, 4000)
    newer = envelope(m, r, 0, 4050, epoch="source-B")
    late = envelope(m, r, 7, 3950)
    gap = envelope(m, r, 1, 4050, "gap", dict(start_ms=200, end_ms=230, lost_count=4), epoch="source-B")
    assert ingest(c, r, first).json()["acknowledged"] == [first["event_id"]]
    result = ingest(c, r, newer, first, late, gap)
    assert result.status_code == 200, result.text
    assert result.json()["duplicates"] == 1 and result.json()["cursor"] == 4
    before = c.get(base + "/snapshot").json()
    assert before["assets"][0]["event_id"] == newer["event_id"]
    assert c.get(base + "/diagnostics").json()["permanent_loss"] == 4
    assert c.get(base + "/events?revision=1").json()["events"][0]["event_id"] == first["event_id"]
    assert c.get(base + "/events?after=2").json()["events"][0]["backfilled"] is True
    assert ingest(c, r, envelope(m, r, 7, 3960)).status_code == 409
    assert c.get(base + "/snapshot").json()["cursor"] == 4
    with c.websocket_connect(
        base + "/stream?after=2", headers={"origin": next(iter(security.ORIGINS))}
    ) as ws:
        frame = ws.receive_json()
        assert [e["cursor"] for e in frame["events"]] == [3, 4]
    with c.websocket_connect(
        base + "/stream?after=500", headers={"origin": next(iter(security.ORIGINS))}
    ) as ws:
        assert ws.receive_json()["kind"] == "resync"


def test_storage_job_review_and_scope_boundaries(run):
    c, m, r = run
    obs = envelope(
        m,
        r,
        1,
        700,
        "observation",
        dict(
            title="Inspection sensor",
            description="Synthetic fixture",
            position=site()["route"][0],
            fixture="sensor",
        ),
    )
    assert ingest(c, r, obs).status_code == 200
    assert process_job()
    base = f"/api/runs/{r['id']}"
    finding = c.get(base + "/findings").json()[0]
    assert finding["media"][0]["status"] == "ready"
    assert Image.open(io.BytesIO(c.get(finding["media"][0]["thumbnail_url"]).content)).width <= 480
    url = f"/api/findings/{finding['id']}/media"
    fixture = ("crack.jpg", (SITE_DIR / "crack.jpg").read_bytes(), "image/jpeg")
    headers = {"Idempotency-Key": "sample"}
    record = c.post(url, files={"file": fixture}, headers=headers)
    assert record.status_code == 202, record.text
    assert c.post(url, files={"file": fixture}, headers=headers).json()["id"] == record.json()["id"]
    assert c.post(url, files={"file": ("x.png", b"garbage", "image/png")}, headers=headers).status_code == 415
    assert process_job()
    # Each media row is the durable worker job. A lost acknowledgement and
    # retry must leave one attachment with exactly one processing attempt.
    with engine.begin() as db:
        jobs = query(
            db, "SELECT id, attempts, status FROM media WHERE finding_id=:fid AND fixture IS NULL", fid=finding["id"]
        ).all()
        assert jobs == [(record.json()["id"], 1, "ready")]
    assert c.get(record.json()["url"]).content == fixture[1]
    bad = c.post(
        url,
        files={"file": ("break.jpg", b"\xff\xd8\xffbroken", "image/jpeg")},
        headers={"Idempotency-Key": "broken"},
    )
    assert bad.status_code == 202 and process_job()
    assert c.get(bad.json()["url"]).status_code == 409
    assert c.patch(f"/api/findings/{finding['id']}", json={"status": "reviewed"}).status_code == 200
    assert c.get(base + "/export?format=geojson").json()["features"][1]["properties"]["status"] == "reviewed"
    c.post("/api/session", json={"role": "viewer"})
    assert c.post(url, files={"file": fixture}, headers=headers).status_code == 403
    assert c.post(base + "/commands", json=intent("start", 0)).status_code == 403
    assert c.get(record.json()["url"]).status_code == 200
    c.cookies.clear()
    with engine.begin() as db:
        query(db, "INSERT INTO browser_session(id) VALUES('secondary-session')")
    c.cookies.set(
        "terrain_session", security.signer.dumps(["operator", "other-workspace", "secondary-session"])
    )
    for path in (base, base + "/events", base + "/export", record.json()["url"]):
        assert c.get(path).status_code == 404
    assert c.post(base + "/commands", json=intent("start", 0)).status_code == 404
    with pytest.raises(WebSocketDisconnect):
        with c.websocket_connect(base + "/stream", headers={"origin": next(iter(security.ORIGINS))}):
            pass
    assert (
        c.post(
            "/api/session", json={"role": "operator"}, headers={"Origin": "http://other.invalid"}
        ).status_code
        == 403
    )


def test_mode_switch_invalidates_queued_control(run):
    c, m, r = run
    path = f"/api/runs/{r['id']}/commands"
    ctl = f"/api/edge/{r['id']}/control"
    assert c.post(path, json=intent("start", 0)).json()["status"] == "accepted"
    assert c.post("/api/session/mode", json={"mode": "replay"}).json()["epoch"] == 1
    assert c.post(path, json=intent("start", 0)).status_code == 409
    # Even returning to live before the edge polls cannot reactivate the old request.
    assert c.post("/api/session/mode", json={"mode": "live"}).json()["epoch"] == 2
    assert c.post(ctl, headers=HEAD).json()["state"] == "ready"
    assert c.get(path).json()[0]["status"] == "rejected"
    assert c.post(path, json=intent("start", 0)).status_code == 409
    assert c.post(path, json={**intent("start", 0), "session_epoch": 2}).json()["status"] == "accepted"


def test_concurrent_ingestion_commits_contiguous_cursors(run):
    from concurrent.futures import ThreadPoolExecutor

    c, m, r = run
    samples = [envelope(m, r, n, n * 50) for n in range(24)]
    with ThreadPoolExecutor(4) as pool:
        results = list(pool.map(lambda sample: ingest(c, r, sample), samples))
    assert all(result.status_code == 200 for result in results)
    data = c.get(f"/api/runs/{r['id']}/events").json()["events"]
    assert [entry["cursor"] for entry in data] == list(range(1, 25))
    assert {e["event_id"] for e in data} == {s["event_id"] for s in samples}
    traces = c.get(f"/api/runs/{r['id']}/diagnostics").json()["traces"]
    txn = next(t for t in traces if t["name"] == "ingest.commit")
    assert txn["duration_ms"] > 0
    assert any(t["span_id"] == txn["parent_id"] and t["trace_id"] == txn["trace_id"] for t in traces)


def test_issued_outcome_unknown_during_partition(run):
    c, m, r = run
    path = f"/api/runs/{r['id']}"
    ctl = f"/api/edge/{r['id']}/control"
    request = intent("start", 0)
    command = c.post(path + "/commands", json=request).json()
    offer = c.post(ctl, headers=HEAD, json={"local_control_version": 0}).json()
    c.post(path + "/scenario", json={"link_down": True})
    assert c.get(path + "/commands").json()[0]["status"] == "accepted"
    receipt = {"command_id": offer["delivery_command_id"], "control_version": offer["control_version"]}
    assert c.post(ctl.replace("/control", "/ack"), headers=HEAD, json=receipt).status_code == 503
    c.post(path + "/scenario", json={"link_down": False})
    # Deliberately expire the offer while the edge has no receipt. Recovery reports its unchanged durable version.
    with engine.begin() as db:
        query(db, "UPDATE command SET expires_at=now()-interval '1 second' WHERE id=:cid", cid=command["id"])
    assert c.post(ctl, headers=HEAD, json={"local_control_version": 0}).json()["delivery_command_id"] is None
    assert c.get(path).json()["state"] == "ready"
    assert c.get(path + "/commands").json()[0]["status"] == "expired"


def test_set_based_ingest_duplicate_and_atomic_conflict(run):
    c, m, r = run
    batch = [envelope(m, r, n, n * 50) for n in range(10)]
    assert ingest(c, r, *batch).json()["cursor"] == 10
    newer = envelope(m, r, 10, 500)
    response = ingest(c, r, batch[-1], newer, newer, batch[0])
    assert response.json()["duplicates"] == 3 and response.json()["cursor"] == 11
    clashes = envelope(m, r, 0, 800)
    assert ingest(c, r, envelope(m, r, 11, 550), clashes, *batch[:4]).status_code == 409
    assert c.get(f"/api/runs/{r['id']}/snapshot").json()["cursor"] == 11


def test_media_worker_sigkill_after_object_put_before_database_commit(run):
    """Stop the real worker at its status UPDATE and redeliver the pending PostgreSQL job."""
    import subprocess
    import sys
    import time

    c, m, r = run
    obs = envelope(
        m,
        r,
        1,
        700,
        "observation",
        dict(title="Restart fixture", description="Synthetic", position=site()["route"][0], fixture="crack"),
    )
    assert ingest(c, r, obs).status_code == 200
    fid = obs["event_id"]
    key = int(uuid4().hex[:7], 16)
    with engine.begin() as db:
        namespace = query(db, "SELECT current_schema()").scalar()
        query(
            db,
            f"""CREATE FUNCTION hold_status_update() RETURNS trigger LANGUAGE plpgsql AS $$
            BEGIN PERFORM pg_advisory_xact_lock({key}); RETURN NEW; END $$""",
        )
        query(
            db,
            "CREATE TRIGGER pause_media BEFORE UPDATE ON media FOR EACH ROW EXECUTE FUNCTION hold_status_update()",
        )
    env = {**os.environ, "PGOPTIONS": f"-c search_path={namespace},public"}
    argv = [sys.executable, "-c", "from app.worker import process_job; assert process_job()"]
    with engine.begin() as barrier:
        query(barrier, "SELECT pg_advisory_xact_lock(:k)", k=key)
        worker = subprocess.Popen(argv, env=env)
        try:
            until = time.monotonic() + 25
            while not query(
                barrier,
                "SELECT 1 FROM pg_locks WHERE locktype='advisory' AND objid=:k AND NOT granted",
                k=key,
            ).scalar():
                assert worker.poll() is None and time.monotonic() < until, (
                    "Worker failed to reach commit barrier"
                )
                time.sleep(0.05)
            worker.kill()
            worker.wait(timeout=5)
        finally:
            if worker.poll() is None:
                worker.kill()
                worker.wait(timeout=5)
    with engine.begin() as db:
        assert query(db, "SELECT status FROM media WHERE finding_id=:fid", fid=fid).scalar() == "pending"
        query(db, "DROP TRIGGER pause_media ON media")
    subprocess.run(argv, env=env, check=True, timeout=25)
    result = c.get(f"/api/runs/{r['id']}/findings").json()[0]["media"]
    assert len(result) == 1 and result[0]["status"] == "ready"
    assert c.get(result[0]["thumbnail_url"]).status_code == 200


def test_noisy_diagnostics_preserve_findings_and_order_in_snapshot(run):
    c, m, r = run
    obs = envelope(
        m,
        r,
        0,
        50,
        "observation",
        dict(title="Storm debris", description="Fixture", position=site()["route"][0]),
    )
    assert ingest(c, r, obs).status_code == 200
    reports = [
        envelope(m, r, n, 100 + n * 50, "diagnostic", {"message": "Queue report", "buffered": 0})
        for n in range(1, 91)
    ]
    assert ingest(c, r, *reports).status_code == 200
    # Late arrival has the highest cursor and the earliest time in the diagnostic window.
    assert ingest(c, r, envelope(m, r, 91, 1, "diagnostic", {"message": "Old checkpoint"})).status_code == 200
    panel = c.get(f"/api/runs/{r['id']}/snapshot").json()["events"]
    assert len(panel) == 41 and panel[0]["event_id"] == obs["event_id"]
    assert [row["event_id"] for row in panel[1:]] == [row["event_id"] for row in reports[-40:]]


def test_read_only_replay_blocks_all_operator_writes(run):
    c, m, r = run
    obs = envelope(
        m,
        r,
        0,
        50,
        "observation",
        dict(title="Inspection sensor", description="Fixture", position=site()["route"][0]),
    )
    assert ingest(c, r, obs).status_code == 200
    fid = obs["event_id"]
    assert c.post("/api/session/mode", json={"mode": "replay"}).status_code == 200
    calls = [
        ("POST", "/api/missions", {"json": {"name": "Historical edit"}}),
        (
            "PUT",
            f"/api/missions/{m['id']}/plan",
            {"json": {"expected_revision": 1, "route": site()["route"], "scenario": "nominal"}},
        ),
        ("POST", f"/api/missions/{m['id']}/runs", {}),
        ("POST", f"/api/runs/{r['id']}/scenario", {"json": {"link_down": True}}),
        ("POST", f"/api/runs/{r['id']}/commands", {"json": intent("start", 0)}),
        ("PATCH", f"/api/findings/{fid}", {"json": {"status": "reviewed"}}),
        (
            "POST",
            f"/api/findings/{fid}/media",
            {
                "files": {"file": ("test.jpg", (SITE_DIR / "sensor.jpg").read_bytes(), "image/jpeg")},
                "headers": {"Idempotency-Key": "history"},
            },
        ),
    ]
    for method, path, args in calls:
        response = c.request(method, path, **args)
        assert response.status_code == 409, (path, response.text)
    assert c.get(f"/api/runs/{r['id']}/snapshot").json()["cursor"] == 1
    assert c.get(f"/api/runs/{r['id']}/export").json()["findings"][0]["status"] == "open"
    assert c.post("/api/session", json={"role": "viewer"}).status_code == 200
    for method, path, args in calls:
        assert c.request(method, path, **args).status_code == 403, path


def test_session_replacement_revokes_reads_pending_commands_and_socket(run):
    c, m, r = run
    base = f"/api/runs/{r['id']}"
    old_cookie = c.cookies.get("terrain_session")
    pending = c.post(base + "/commands", json=intent("start", 0)).json()
    assert pending["status"] == "accepted"
    with c.websocket_connect(base + "/stream", headers={"origin": next(iter(security.ORIGINS))}) as ws:
        assert ws.receive_json()["kind"] == "events"
        c.post("/api/session", json={"role": "viewer"})
        with pytest.raises(WebSocketDisconnect) as stopped:
            # One already authorized frame may be in flight when the DB session rotates.
            while True:
                ws.receive_json()
        assert stopped.value.code == 1008
    assert (
        c.post(f"/api/edge/{r['id']}/control", headers=HEAD, json={"local_control_version": 0}).json()[
            "delivery_command_id"
        ]
        is None
    )
    assert c.get(base + "/commands").json()[0]["status"] == "rejected"
    c.cookies.clear()
    c.cookies.set("terrain_session", old_cookie)
    for path in ("/api/session", base + "/snapshot", base + "/events"):
        assert c.get(path).status_code == 401
    assert c.post(base + "/commands", json=intent("start", 0)).status_code == 401
    with pytest.raises(WebSocketDisconnect):
        with c.websocket_connect(base + "/stream", headers={"origin": next(iter(security.ORIGINS))}):
            pass


def test_history_reads_are_side_effect_free_during_expiry(run):
    from app.commands import expire_undelivered

    c, m, r = run
    path = f"/api/runs/{r['id']}"
    pending = c.post(path + "/commands", json=intent("start", 0)).json()
    with engine.begin() as db:
        query(db, "UPDATE command SET expires_at=now()-interval '1 second' WHERE id=:cid", cid=pending["id"])
    cursor = c.get(path + "/snapshot").json()["cursor"]
    assert c.get(path + "/commands").json()[0]["status"] == "accepted"
    assert c.get(path + "/snapshot").json()["cursor"] == cursor
    with engine.begin() as db:
        expire_undelivered(db)
    assert c.get(path + "/commands").json()[0]["status"] == "expired"
    assert c.get(path + "/snapshot").json()["cursor"] == cursor + 1


def test_browser_and_edge_credentials_have_separate_scope(run):
    c, m, r = run
    path = f"/api/runs/{r['id']}"
    for origin in ("http://untrusted.invalid", ""):
        with pytest.raises(WebSocketDisconnect) as stopped:
            with c.websocket_connect(path + "/stream", headers={"origin": origin}):
                pass
        assert stopped.value.code == 1008
    for route, body in (
        ("scenario", {"link_down": True}),
        ("control", {"local_control_version": 0}),
        ("events", {"events": [envelope(m, r, 0, 0)]}),
        ("complete", {"expected_version": 0}),
    ):
        assert c.post(f"/api/edge/{r['id']}/{route}", json=body).status_code == 403
    assert c.get("/api/edge/runs").status_code == 403
    c.cookies.clear()
    assert c.get(path, headers=HEAD).status_code == 401
    assert c.post(path + "/commands", json=intent("start", 0), headers=HEAD).status_code == 401


@pytest.mark.parametrize("mode", ["ros2", "gazebo"])
def test_external_capture_is_recording_only(run, mode):
    c, m, sim = run
    create = f"/api/missions/{m['id']}/runs"
    result = c.post(create, json={"source_mode": mode})
    assert result.status_code == 201, result.text
    r = result.json()
    base = f"/api/runs/{r['id']}"
    edge_path = f"/api/edge/{r['id']}"
    source_headers = {"Authorization": "Bearer " + security.SOURCE_TOKENS[mode]}

    def publish(evt):
        return c.post(edge_path + "/events", headers=source_headers, json={"events": [evt]})

    assert c.get("/api/edge/runs", params={"source_mode": mode}, headers=HEAD).status_code == 403
    assert c.get("/api/edge/runs", headers=source_headers).status_code == 403
    assert r["config"]["source_mode"] == mode and r["state"] == "running"
    assert c.post(create, json={"source_mode": mode}).status_code == 409
    assert r["id"] not in [row["id"] for row in c.get("/api/edge/runs", headers=HEAD).json()]
    assert [
        row["id"]
        for row in c.get("/api/edge/runs", params={"source_mode": mode}, headers=source_headers).json()
    ] == [r["id"]]
    report = {**envelope(m, r, 0, 500), "source_id": mode}
    report["payload"]["battery_pct"] = None
    assert ingest(c, r, report).status_code == 403
    assert publish({**report, "source_id": "deterministic"}).status_code == 422
    assert ingest(c, sim, {**report, "run_id": sim["id"]}).status_code == 422
    assert c.post(base + "/scenario", json={"link_down": True, "gnss_degraded": True}).status_code == 200
    assert publish(report).status_code == 503
    c.post(base + "/scenario", json={"link_down": False})
    assert publish(report).json()["acknowledged"] == [report["event_id"]]
    assert c.get(base + "/snapshot").json()["assets"][0]["payload"]["battery_pct"] is None
    ctrl = c.post(base + "/commands", json=intent("abort", r["control_version"])).json()
    assert ctrl["status"] == "rejected"
    for suffix, data in (
        ("control", {}),
        ("ack", {"command_id": ctrl["id"], "control_version": 2}),
        ("complete", {"expected_version": r["control_version"]}),
        ("scenario", {"gnss_degraded": False}),
    ):
        assert c.post(edge_path + "/" + suffix, json=data, headers=HEAD).status_code == 409
        assert c.post(edge_path + "/" + suffix, json=data, headers=source_headers).status_code == 403
    events = c.get(base + "/events").json()["events"]
    assert events[0]["type"] == "mission_transition" and events[0]["payload"]["state"] == "running"
    assert c.get(base + "/export").json()["source_mode"] == mode
    assert ("ROS 2" if mode == "ros2" else "Gazebo") in c.get(base + "/export?format=text").text
    c.post("/api/session/mode", json={"mode": "replay"})
    assert c.post(base + "/finish-capture").status_code == 409
    c.post("/api/session", json={"role": "viewer"})
    assert c.post(base + "/finish-capture").status_code == 403
    c.post("/api/session", json={"role": "operator"})
    done = c.post(base + "/finish-capture").json()
    assert done["state"] == "completed"
    assert c.post(base + "/finish-capture").json()["cursor"] == done["cursor"]
    assert publish(report).json()["duplicates"] == 1
    assert publish({**report, "event_id": str(uuid4()), "source_sequence": 1}).status_code == 409
    assert c.get(base).json()["cursor"] == done["cursor"]
    assert c.get("/api/edge/runs", params={"source_mode": mode}, headers=source_headers).json() == []
    assert c.post(f"/api/runs/{sim['id']}/finish-capture").status_code == 409
    assert c.get(base + "/events").json()["events"][-1]["payload"]["state"] == "completed"
    assert {"capture.start", "capture.finish"} <= {
        record["action"] for record in c.get(base + "/diagnostics").json()["audit"]
    }


def test_external_mode_uniqueness_across_missions_and_concurrent_creators(run):
    from concurrent.futures import ThreadPoolExecutor

    c, m, _ = run
    other = c.post("/api/missions", json={"name": "Concurrent capture"}).json()

    def create(mid):
        return c.post(f"/api/missions/{mid}/runs", json={"source_mode": "ros2"})

    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(create, [m["id"], other["id"]]))
    assert sorted(result.status_code for result in results) == [201, 409]
    capture = next(result.json() for result in results if result.status_code == 201)
    second = c.post(f"/api/missions/{other['id']}/runs", json={"source_mode": "gazebo"})
    assert second.status_code == 201
    c.post(f"/api/runs/{capture['id']}/finish-capture")
    c.post(f"/api/runs/{second.json()['id']}/finish-capture")
    assert create(other["id"]).status_code == 201


@pytest.fixture
def public_browser(monkeypatch):
    from app import guests

    origin = "https://terrain.example.test"
    monkeypatch.setattr(security, "PUBLIC", True)
    monkeypatch.setattr(security, "MODE", "public")
    monkeypatch.setattr(security, "ORIGINS", {origin})
    guests.reset_admission()
    try:
        with TestClient(app, base_url=origin, headers={"Origin": origin}) as client:
            yield client
    finally:
        with engine.begin() as db:
            query(
                db,
                """UPDATE browser_session AS s SET expires_at=now()-interval '3 minutes'
                  WHERE EXISTS (SELECT 1 FROM guest_quota q WHERE q.session_id=s.id)""",
            )
            count = query(db, "SELECT count(*) FROM guest_quota").scalar_one()
            for _ in range(count):
                guests.retire_expired(db)
        guests.reset_admission()


def open_visitor(client, address):
    client.cookies.clear()
    return client.post("/api/session", headers={"X-Real-IP": address}, json={})


def test_public_address_caps_survive_api_restart(monkeypatch, public_browser):
    from app import guests

    monkeypatch.setattr(guests, "MAX_ACTIVE", 3)
    a, b = "203.0.113.10", "203.0.113.20"
    assert open_visitor(public_browser, a).status_code == 200
    second = open_visitor(public_browser, a)
    assert second.status_code == 200
    guests.reset_admission()  # a fresh API process retains database state and signing settings
    assert public_browser.post("/api/session", headers={"X-Real-IP": b}, json={}).json() == second.json()
    assert open_visitor(public_browser, a).status_code == 429
    assert open_visitor(public_browser, b).status_code == 200
    assert open_visitor(public_browser, "203.0.113.30").status_code == 429


def test_shared_office_can_use_spare_capacity_and_gets_a_rolling_limit(public_browser):
    from app import guests

    for _ in range(4):
        assert open_visitor(public_browser, "203.0.113.40").status_code == 200
    # Active and issued are separate: a recently expired session no longer uses a seat.
    with engine.begin() as db:
        query(
            db,
            """UPDATE browser_session SET expires_at=now()-interval '1 minute'
              WHERE id=(SELECT session_id FROM guest_quota LIMIT 1)""",
        )
    guests.reset_admission()
    assert open_visitor(public_browser, "203.0.113.40").status_code == 429
    assert open_visitor(public_browser, "203.0.113.41").status_code == 200


def test_shared_network_leaves_two_seats_under_contention(public_browser):
    for i in range(4):
        assert open_visitor(public_browser, f"192.0.2.{i}").status_code == 200
    for _ in range(2):
        assert open_visitor(public_browser, "198.51.100.1").status_code == 200
    assert open_visitor(public_browser, "198.51.100.1").status_code == 429
    for i in range(2):
        assert open_visitor(public_browser, f"203.0.113.{i}").status_code == 200


def test_concurrent_shared_network_admission_is_atomic(public_browser):
    from concurrent.futures import ThreadPoolExecutor

    origin = str(public_browser.base_url)

    def visit(_):
        with TestClient(app, base_url=origin, headers={"Origin": origin}) as client:
            return open_visitor(client, "192.0.2.15").status_code

    with ThreadPoolExecutor(max_workers=5) as pool:
        assert sorted(pool.map(visit, range(5))) == [200, 200, 200, 200, 429]


def test_upgrade_preserves_legacy_workspace_and_rollback_preserves_new_one(public_browser):
    config = Config(str(Path(__file__).parents[1] / "alembic.ini"))
    first = open_visitor(public_browser, "203.0.113.1").json()
    sid = security.session(public_browser.cookies.get("terrain_session")).session_id
    mission = public_browser.get("/api/missions").json()[0]["id"]
    rid = public_browser.get(f"/api/missions/{mission}/runs").json()[0]["id"]
    with engine.begin() as db:
        digest = query(db, "SELECT network_digest FROM guest_quota WHERE session_id=:id", id=sid).scalar_one()
        assert len(digest) == 32
    command.downgrade(config, "0005")
    try:
        # The earlier image still has its expected schema and original visitor data.
        with engine.begin() as db:
            assert query(db, "SELECT version_num FROM alembic_version").scalar_one() == "0005"
            assert (
                query(db, "SELECT count(*) FROM guest_quota WHERE session_id=:id", id=sid).scalar_one() == 1
            )
            assert query(db, "SELECT id FROM run WHERE id=:rid", rid=rid).scalar_one() == rid
    finally:
        command.upgrade(config, "head")
    assert public_browser.post("/api/session", json={}).json() == first
    assert public_browser.get(f"/api/runs/{rid}").status_code == 200
    with engine.begin() as db:
        assert (
            query(db, "SELECT network_digest FROM guest_quota WHERE session_id=:id", id=sid).scalar_one()
            is None
        )


@pytest.mark.parametrize("available", [True, False])
def test_public_readiness_coalesces_probes_and_caches_dependency_failure(monkeypatch, available):
    import time
    from concurrent.futures import ThreadPoolExecutor
    from threading import Barrier, Lock

    from fastapi import HTTPException
    from app import main, seed

    seed.seed()
    monkeypatch.setattr(security, "PUBLIC", True)
    monkeypatch.setitem(main.ready_cache, "until", 0)
    calls = 0
    lock = Lock()
    barrier = Barrier(4)

    class Store:
        def head_bucket(self, **kwargs):
            nonlocal calls
            with lock:
                calls += 1
            time.sleep(0.1)
            if not available:
                raise RuntimeError("object store is temporarily unavailable")

    monkeypatch.setattr(media, "storage", Store)

    def request_ready():
        try:
            return main.ready()["ok"]
        except HTTPException as error:
            assert error.status_code == 503
            return False

    def concurrent_request(_):
        barrier.wait(timeout=5)
        return request_ready()

    with ThreadPoolExecutor(max_workers=4) as pool:
        assert list(pool.map(concurrent_request, range(4))) == [available] * 4
    assert request_ready() == available
    assert calls == 1
    monkeypatch.setitem(main.ready_cache, "until", 0)
    assert request_ready() == available
    assert calls == 2


def test_public_guest_isolation_capacity_and_cleanup(monkeypatch):
    from app import guests

    guests.reset_admission()
    origin = "https://terrain.example.test"
    monkeypatch.setattr(security, "PUBLIC", True)
    monkeypatch.setattr(security, "MODE", "public")
    monkeypatch.setattr(security, "ORIGINS", {origin})
    monkeypatch.setattr(guests, "MAX_ACTIVE", 2)
    with (
        TestClient(app, base_url=origin, headers={"Origin": origin}) as a,
        TestClient(app, base_url=origin, headers={"Origin": origin}) as b,
        TestClient(app, base_url=origin) as outsider,
    ):
        assert outsider.post("/api/session", json={}).status_code == 403
        assert (
            outsider.post("/api/session", headers={"Origin": origin + ".other"}, json={}).status_code == 403
        )
        first = a.post("/api/session", json={})
        assert first.status_code == 200 and first.json()["deployment"] == "public"
        cookie = first.headers["set-cookie"].lower()
        assert "secure" in cookie and "httponly" in cookie and "samesite=strict" in cookie
        assert a.post("/api/session", json={"role": "operator"}).json() == first.json()
        assert a.post("/api/session", json={"role": "viewer"}).status_code == 403
        assert a.get("/api/session").json() == first.json()
        assert b.post("/api/session", json={}).json()["workspace"] != first.json()["workspace"]
        assert outsider.post("/api/session", headers={"Origin": origin}, json={}).status_code == 429
        m = a.get("/api/missions").json()[0]
        r = a.get(f"/api/missions/{m['id']}/runs").json()[0]
        base = f"/api/runs/{r['id']}"
        owned = a.get(base + "/diagnostics").json()
        assert "http_counts" not in owned
        assert "http_sample_count" not in owned
        assert "http_p95_ms" not in owned
        assert b.get("/api/missions/" + m["id"]).status_code == 404
        for path in ("", "/snapshot", "/findings", "/commands", "/events", "/export", "/diagnostics"):
            assert b.get(base + path).status_code == 404
        with pytest.raises(WebSocketDisconnect):
            with b.websocket_connect(base + "/stream"):
                pass
        assert b.post(base + "/commands", json=intent("start", 0)).status_code == 404
        assert a.post(f"/api/missions/{m['id']}/runs", json={"source_mode": "ros2"}).status_code == 403
        assert a.post(f"/api/missions/{m['id']}/runs", json={}).status_code == 201
        assert a.post(f"/api/missions/{m['id']}/runs", json={}).status_code == 429
        assert a.get("/api/edge/runs").status_code == 403
        assert r["id"] in [v["id"] for v in outsider.get("/api/edge/runs", headers=HEAD).json()]
        observation = envelope(
            m,
            r,
            1,
            2000,
            "observation",
            {"position": site()["route"][0], "title": "Synthetic crack", "description": "Fixture"},
        )
        ingested = outsider.post(f"/api/edge/{r['id']}/events", headers=HEAD, json={"events": [observation]})
        assert ingested.status_code == 200, ingested.text
        fid = observation["event_id"]
        upload = f"/api/findings/{fid}/media"
        image = io.BytesIO()
        Image.new("RGB", (4, 4), "red").save(image, "PNG")
        files = {"file": ("sample.png", image.getvalue(), "image/png")}
        assert b.post(upload, files=files, headers={"Idempotency-Key": "x"}).status_code == 404
        monkeypatch.setattr(guests, "MAX_UPLOADS", 1)
        added = a.post(upload, files=files, headers={"Idempotency-Key": "x"})
        assert added.status_code == 202, added.text
        assert (
            a.post(upload, files=files, headers={"Idempotency-Key": "x"}).json()["id"] == added.json()["id"]
        )
        assert a.post(upload, files=files, headers={"Idempotency-Key": "y"}).status_code == 429
        assert b.get(added.json()["url"]).status_code == 404
        while process_job():
            pass
        assert a.get(added.json()["thumbnail_url"]).status_code == 200
        assert a.post(base + "/commands", json=intent("start", 0)).status_code == 200
        monkeypatch.setattr(guests, "MAX_WRITES", 1)
        assert a.post("/api/missions", json={"name": "Over budget"}).status_code == 429
        sid = security.session(a.cookies.get("terrain_session")).session_id
        with engine.begin() as db:
            query(
                db, "UPDATE browser_session SET expires_at=now()-interval '3 minutes' WHERE id=:sid", sid=sid
            )
            guests.retire_expired(db)
        assert a.get("/api/session").status_code == 401
        assert outsider.get(f"/api/edge/{r['id']}/retention", headers=HEAD).json() == {"retained": False}
        assert media.storage().list_objects_v2(Bucket=media.BUCKET, Prefix=r["id"] + "/")["KeyCount"] == 0
        assert len(b.get("/api/missions").json()) == 1
        assert outsider.post("/api/session", headers={"Origin": origin}, json={}).status_code == 200


def test_team_sessions_scoped_roles_and_immediate_revocation(monkeypatch):
    from contextlib import ExitStack
    from app import team

    origin = "https://team.example"
    monkeypatch.setattr(security, "MODE", "team")
    monkeypatch.setattr(security, "TEAM", True)
    monkeypatch.setattr(security, "TEAM_KEY", uuid4().hex)
    monkeypatch.setattr(security, "ORIGINS", {origin})
    with engine.begin() as db:
        operator, key = team.issue(db, "north-operator")
        reviewer, review_key = team.issue(db, "reviewer")
        _, view_key = team.issue(db, "viewer")
        team.assign(db, "north-operator", "team-north", "operator")
        team.assign(db, "north-operator", "team-south", "operator")
        team.assign(db, "reviewer", "team-north", "reviewer")
        team.assign(db, "viewer", "team-north", "viewer")

    with ExitStack() as stack:

        def browser():
            return stack.enter_context(TestClient(app, base_url=origin, headers={"Origin": origin}))

        def login(client, token, workspace="team-north"):
            return client.post(
                "/api/team/session",
                headers={"Authorization": "Bearer " + token},
                json={"workspace": workspace},
            )

        a, b, read, review, other = (browser() for _ in range(5))
        assert a.get("/api/session").headers["X-Terrain-Mode"] == "team"
        assert a.post("/api/session", json={"role": "operator"}).status_code == 403
        assert login(read, view_key, "team-south").status_code == 401
        assert login(read, view_key).json()["role"] == "viewer"
        assert login(review, review_key).json()["role"] == "reviewer"
        assert login(other, key, "team-south").json()["actor"] == operator
        assert login(a, key).json()["actor"] == login(b, key).json()["actor"] == operator
        m = a.post("/api/missions", json={"name": "North rehearsal"}).json()
        plan = dict(expected_revision=1, route=m["route"], scenario="link_loss")
        path = "/api/missions/" + m["id"]
        assert a.put(path + "/plan", json=plan).status_code == 200
        r = a.post(path + "/runs", json={}).json()
        base = f"/api/runs/{r['id']}"
        assert [x["id"] for x in a.get("/api/edge/runs", headers=HEAD).json()] == [r["id"]]
        for client in (read, review):
            assert client.get(base + "/export").status_code == 200
            assert client.put(path + "/plan", json=plan).status_code == 403
            assert client.post(path + "/runs", json={}).status_code == 403
            assert client.post(base + "/commands", json=intent("start", 0)).status_code == 403
        for url in (path, path + "/runs", base, base + "/export", base + "/events", base + "/diagnostics"):
            assert other.get(url).status_code == 404
        assert other.post(base + "/commands", json=intent("start", 0)).status_code == 404
        ws = "wss://team.example" + base + "/stream"
        with pytest.raises(WebSocketDisconnect), other.websocket_connect(ws):
            pass
        observation = envelope(
            m,
            r,
            1,
            2000,
            "observation",
            {
                "position": site()["route"][0],
                "title": "Synthetic debris",
                "description": "Fixture",
                "fixture": "debris",
            },
        )
        assert ingest(a, r, observation).status_code == 200
        finding = "/api/findings/" + observation["event_id"]
        decision_path = base + "/decisions/" + observation["event_id"]
        choice = dict(
            choice="defer",
            rationale="Unverified",
            version=1,
            actor=operator,
            expected_version=0,
            session_epoch=0,
            expires_at=(now() + timedelta(seconds=20)).isoformat(),
            idempotency_key=str(uuid4()),
        )
        assert other.get(base + "/decisions").status_code == 404
        assert other.post(decision_path, json=choice).status_code == 404
        assert read.post(decision_path, json=choice).status_code == 403
        assert review.post(decision_path, json=choice).status_code == 403
        assert a.post(decision_path, json=choice).json()["state"] == "deferred"
        assert review.get(base + "/export").json()["decisions"][-1]["detail"]["actor"] == operator
        files = {"file": ("sample.jpg", next(SITE_DIR.glob("*.jpg")).read_bytes(), "image/jpeg")}
        for client, expected in ((a, 403), (read, 403), (review, 200)):
            assert client.patch(finding, json={"status": "reviewed"}).status_code == expected
        attachment = a.post(finding + "/media", files=files, headers={"Idempotency-Key": "team"}).json()
        while process_job():
            pass
        for url in (attachment["url"], attachment["thumbnail_url"]):
            assert other.get(url).status_code == 404
            assert read.get(url).status_code == 200
            assert "no-store" in review.get(url).headers["cache-control"]
        assert a.post(base + "/commands", json=intent("start", 0)).status_code == 403
        cmd = {**intent("start", 0), "actor": operator}
        assert a.post(base + "/commands", json=cmd).json()["status"] == "accepted"
        with b.websocket_connect(ws) as stream:
            assert stream.receive_json()["kind"] == "events"
            with engine.begin() as db:
                team.assign(db, "north-operator", "team-north", None)
                assert (
                    query(
                        db, "SELECT actor FROM audit WHERE target=:id AND action='plan.save'", id=m["id"]
                    ).scalar_one()
                    == operator
                )
                assert (
                    query(
                        db,
                        "SELECT actor FROM audit WHERE target=:id AND action='finding.review'",
                        id=observation["event_id"],
                    ).scalar_one()
                    == reviewer
                )
            with pytest.raises(WebSocketDisconnect):
                for _ in range(4):
                    stream.receive_json()
        for client in (a, b):
            for url in (base, base + "/export", attachment["url"], attachment["thumbnail_url"]):
                assert client.get(url).status_code == 401
            with pytest.raises(WebSocketDisconnect), client.websocket_connect(ws):
                pass
        assert other.get("/api/session").status_code == 200
        assert login(a, key).status_code == 401
        offer = a.post(f"/api/edge/{r['id']}/control", headers=HEAD, json={"local_control_version": 0})
        assert offer.json()["delivery_command_id"] is None
        assert review.get(base + "/commands").json()[0]["status"] == "rejected"
        with engine.begin() as db:
            team.assign(db, "north-operator", "team-north", "operator")
            query(db, "UPDATE browser_session SET expires_at=now() WHERE actor=:id", id=reviewer)
        assert a.get(base).status_code == 401
        assert review.get(attachment["url"]).status_code == 401
        with pytest.raises(WebSocketDisconnect), review.websocket_connect(ws):
            pass
        assert login(a, key).status_code == 200
        with engine.begin() as db:
            new_id, new_key = team.issue(db, "north-operator")
        assert operator == new_id
        assert a.get(base).status_code == 401
        assert login(a, key).status_code == 401
        assert login(a, new_key).status_code == 200
        assert a.delete("/api/team/session").status_code == 200
        assert a.get(base).status_code == 401


def test_scoped_pagination_and_stale_launch(run):
    c, m, r = run
    url = f"/api/missions/{m['id']}/runs"
    assert c.post(url, json={"expected_revision": 2}).status_code == 409
    with engine.begin() as db:
        query(
            db,
            """INSERT INTO run(id,mission_id,config,state,created_at)
          SELECT gen_random_uuid()::text,mission_id,config,'completed',created_at+i*interval '1 second'
          FROM run CROSS JOIN generate_series(1,100) i WHERE id=:rid""",
            rid=r["id"],
        )
    page = c.get(url).json()
    assert len(page) == 100 and r["id"] not in [item["id"] for item in page]
    assert c.get(url, params={"after": page[-1]["id"]}).json() == [r]
    assert c.get("/api/runs/" + r["id"]).json() == r
    assert c.get(url + "?status=ready").json() == [r]
    params = dict(q="test mission", site=m["terrain_version"], status="completed")
    assert m["id"] in [a["id"] for a in c.get("/api/missions", params=params).json()]


def test_checkpoint_rejection_is_audited_once(run):
    c, _, r = run
    base = f"/api/runs/{r['id']}"
    edge = f"/api/edge/{r['id']}"
    body = intent("start", 0)
    assert c.post(base + "/commands", json={**body, "actor": "impersonator"}).status_code == 403
    command = c.post(base + "/commands", json=body).json()
    offer = c.post(edge + "/control", headers=HEAD, json={}).json()
    assert offer["delivery_action"] == "start"
    receipt = dict(
        command_id=command["id"],
        control_version=1,
        status="rejected",
        reason="Simulator link unavailable at execution",
        applied_sim_time_ms=0,
    )
    for _ in range(2):
        ack = c.post(edge + "/ack", headers=HEAD, json=receipt).json()
        assert ack["control_version"] == 0 and ack["state"] == "ready"
    assert c.post(base + "/commands", json=body).json()["reason"] == receipt["reason"]
    history = c.get(base + "/events").json()["events"]
    assert [e["payload"]["status"] for e in history] == ["requested", "accepted", "rejected"]
    assert history[-1]["payload"]["reason"] == receipt["reason"]
    assert sum(receipt["reason"] in e["result"] for e in c.get(base + "/diagnostics").json()["audit"]) == 1


@pytest.mark.parametrize("choice", ["repeat", "defer", "close", "expire"])
def test_inspection_outcome_and_recording_revision(run, choice):
    from app import decisions
    from concurrent.futures import ThreadPoolExecutor

    c, m, r = run
    rid = r["id"]
    base = "/api/runs/" + rid
    with engine.begin() as db:
        query(db, "UPDATE run SET state='running' WHERE id=:rid", rid=rid)
    obs = envelope(
        m,
        r,
        2,
        500,
        "observation",
        dict(title="Storm debris", description="Generated fixture", fixture="debris", position=m["route"][0]),
    )
    batch = [envelope(m, r, 1, 450), obs]
    assert ingest(c, r, *batch).status_code == 200
    assert ingest(c, r, *batch).json()["duplicates"] == 2
    path = base + "/decisions"
    (item,) = c.get(path).json()
    assert item["state"] == "open" and item["detail"]["capture_age_ms"] == 50
    assert item["detail"]["uncertainty_m"] == 2
    url = path + "/" + obs["event_id"]
    body = dict(
        choice=choice if choice != "expire" else "repeat",
        actor="operator",
        session_epoch=0,
        rationale="Missing coverage",
        version=1,
        expected_version=0,
        idempotency_key=str(uuid4()),
        expires_at=(now() + timedelta(seconds=15)).isoformat(),
    )
    assert c.post(url, json={**body, "actor": "another"}).status_code == 403
    with TestClient(app) as viewer:
        viewer.post("/api/session", json={"role": "viewer"})
        assert viewer.post(url, json=body).status_code == 403
    if choice == "expire":
        with engine.begin() as db:
            query(db, "UPDATE inspection_decision SET expires_at=now() WHERE run_id=:rid", rid=rid)
            decisions.expire(db)
        assert c.post(url, json=body).status_code == 409
    else:
        with TestClient(app) as competitor, ThreadPoolExecutor(max_workers=2) as pool:
            competitor.post("/api/session", json={"role": "operator"})
            candidates = [body, {**body, "idempotency_key": str(uuid4())}]
            futures = [
                pool.submit(client.post, url, json=b) for client, b in zip([c, competitor], candidates)
            ]
            codes = [f.result().status_code for f in futures]
            assert sorted(codes) == [200, 409]
            winner = candidates[codes.index(200)]
            assert c.post(url, json=winner).status_code == 200
            assert c.post(url, json={**winner, "rationale": "changed"}).status_code == 409
    if choice == "repeat":
        edge = "/api/edge/" + rid
        offer = c.post(edge + "/control", headers=HEAD, json={}).json()
        assert offer["delivery_action"] == "repeat_capture"
        receipt = dict(
            command_id=offer["delivery_command_id"],
            control_version=1,
            applied_sim_time_ms=650,
            capture_id=str(uuid4()),
        )
        assert c.post(edge + "/ack", headers=HEAD, json=receipt).status_code == 409
        captured = now()
        receipt["captured_at"] = captured.isoformat()
        # A later sample reaches the authority before the delayed receipt.
        assert ingest(c, r, envelope(m, r, 3, 3800)).status_code == 200
        for _ in range(2):
            assert c.post(edge + "/ack", headers=HEAD, json=receipt).json()["control_version"] == 1
        (repeat,) = [
            e for e in c.get(base + "/events").json()["events"] if e["event_id"] == receipt["capture_id"]
        ]
        assert repeat["backfilled"] and repeat["sim_time_ms"] == 650
        assert datetime.fromisoformat(repeat["captured_at"]) == captured
        assert datetime.fromisoformat(repeat["received_at"]) > captured
        exported = c.get(base + "/export").json()["findings"]
        (frame,) = [f for f in exported if f["id"] == receipt["capture_id"]]
        assert datetime.fromisoformat(frame["captured_at"]) == captured
        assert len(c.get(base + "/findings").json()) == 2
        assert len(c.get(base + "/commands").json()) == 1
        assert [d["state"] for d in c.get(path).json()] == [
            "open",
            "approved",
            "requested",
            "accepted",
            "applied",
        ]
    else:
        assert c.get(base + "/commands").json() == []
    result = c.get(base + "/export").json()["decisions"][-1]
    assert (
        result["state"]
        == dict(repeat="applied", expire="expired", defer="deferred", close="closed_incomplete")[choice]
    )
    assert result["detail"]["coverage"] == "unverified"
    if choice != "expire":
        assert c.get(path, params={"revision": item["cursor"]}).json() == [item]
        assert result["detail"]["actor"] == "operator"
        frozen = c.get(base + "/export", params={"revision": item["cursor"]}).json()
        assert frozen["decisions"] == [item] and len(frozen["findings"]) == 1
        assert c.get(base + "/export?revision=999999").status_code == 409


def test_side_by_side_site_install_and_incomplete_coverage(tmp_path, monkeypatch):
    """Use a private installation so an upgrade cannot affect other active runs."""
    import json
    import shutil
    from app import packs

    root = tmp_path / "site"
    shutil.copytree(SITE_DIR, root, ignore=shutil.ignore_patterns("trail-v2"))
    inventory = packs.inventory()
    manifest = root / "packs.json"
    manifest.write_text(json.dumps({key: value for key, value in inventory.items() if key != "trail-v2"}))
    monkeypatch.setattr(packs, "SITE_DIR", root)
    with TestClient(app) as c:
        assert c.post("/api/session", json={"role": "operator"}).status_code == 200
        args = dict(name="Private trail exercise", site_id="trail", terrain_version="trail-v1")
        m = c.post("/api/missions", json=args).json()
        path = "/api/missions/" + m["id"]
        run = c.post(path + "/runs", json={}).json()
        base = "/api/runs/" + run["id"]
        assert run["config"]["seed"] == 4101
        assert run["config"]["site_hashes"] == inventory["trail-v1"]["files"]
        new = dict(args, terrain_version="trail-v2")
        assert c.post("/api/missions", json=new).status_code == 409
        assert c.post("/api/missions", json=dict(args, site_id="culvert")).status_code == 409
        shutil.copytree(SITE_DIR / "trail/trail-v2", root / "trail/trail-v2")
        manifest.write_text(json.dumps(inventory))
        assert c.post("/api/missions", json=new).json()["route"] != m["route"]
        plan = dict(expected_revision=1, route=m["route"], scenario="gnss_degradation")
        assert c.put(path + "/plan", json=plan).json()["terrain_version"] == "trail-v1"
        assert c.get(base).json()["config"] == run["config"]
        # The checkpoint has media but the corresponding pose is missing.
        point = run["config"]["checkpoints"][1]
        observation = envelope(
            m,
            run,
            1,
            2000,
            "observation",
            dict(
                title=point["title"],
                description=point["description"],
                fixture=point["key"],
                position=point["position"],
            ),
        )
        # A co-timed measured pose and processed image still leave an obstructed view unresolved.
        blocked = run["config"]["checkpoints"][0]
        fix = envelope(m, run, 2, 6000)
        fix["asset_id"] = blocked["asset_id"]
        fix["payload"]["position"] = blocked["position"]
        debris = envelope(
            m,
            run,
            3,
            6000,
            "observation",
            dict(
                title=blocked["title"],
                description=blocked["description"],
                fixture=blocked["key"],
                position=blocked["position"],
            ),
        )
        debris["asset_id"] = blocked["asset_id"]
        assert ingest(c, run, observation, fix, debris).status_code == 200
        pending = c.get(base + "/export").json()["coverage"][0]
        assert pending["decision"] == "open" and not pending["evidence_complete"]
        for _ in range(64):
            if not process_job():
                break
        finding = c.get(base + "/findings").json()[0]
        assert c.get(finding["media"][0]["url"]).content == (root / "trail/trail-v1/crack.jpg").read_bytes()
        with engine.begin() as db:
            query(db, "UPDATE run SET state='completed' WHERE id=:rid", rid=run["id"])
        report = c.get(base + "/export").json()
        assert report["state"] == "completed" and report["terrain_version"] == "trail-v1"
        assert [p["evidence_complete"] for p in report["coverage"]] == [False, False]
        assert [p["image_and_fix_present"] for p in report["coverage"]] == [True, False]
        assert report["coverage"][0]["assessment"] == "obscured · unverified"
        for fmt in ("json", "text", "geojson"):
            exported = c.get(base + "/export?format=" + fmt)
            assert all(key in exported.text for key in ("trail-v1", "USDA NAIP", "USGS 3DEP"))
        (root / "trail/trail-v1/heightmap.json").write_text("[]")
        missing = c.post(path + "/runs", json={})
        assert missing.status_code == 409 and "Restore site pack" in missing.text
