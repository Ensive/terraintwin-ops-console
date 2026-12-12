import copy
from pathlib import Path
import pytest

from geo import to_geo, to_local, heading, to_scene
from simulation import Site, Track, initial, step
from spool import Spool

EDGE = Path(__file__).resolve().parents[1]


@pytest.fixture
def site():
    return Site(EDGE.parents[1] / "apps/operator-ui/public/site")


def config(site, scenario="nominal", state="running"):
    return {
        "id": "run-1",
        "mission_id": "riverside",
        "control_version": 1,
        "state": state,
        "sim_time_ms": 0,
        "config": {"route": site.spec["route"], "scenario": scenario},
        "scenario_flags": {"link_down": False, "gnss_degraded": False},
    }


def test_shared_frame_altitudes_and_heading(site):
    assert site.surface(0, 0) == 0
    for east, north in [(100, 0), (0, 100), (-599, 419)]:
        geo = to_geo(east, north, site.origin)
        assert to_local(geo, site.origin) == pytest.approx([east, north], abs=1e-6)
        assert to_scene(east, north, 3) == [east, 3, -north]
    assert [heading(*vec) for vec in [(0, 1), (1, 0), (0, -1), (-1, 0)]] == [
        0,
        90,
        180,
        270,
    ]
    assert site.surface(-600, -420) == site.heights[0][0]
    assert site.surface(-595, -415) == pytest.approx((site.heights[0][1] + site.heights[1][0]) / 2)
    state = initial(config(site))
    events = step(state, site, Track(site.spec["route"], site.origin))
    for kind, asset, payload in events:
        if kind != "pose":
            continue
        ground = site.surface(*to_local(payload["position"], site.origin))
        assert payload["agl_m"] == (26 if asset == "uav-01" else 0)
        assert payload["origin_height_m"] == pytest.approx(ground + payload["agl_m"], abs=0.001)


def test_deterministic_route_finds_all_inspections_and_stops(site):
    run = config(site)
    track = Track(site.spec["route"], site.origin)

    def traverse():
        state = initial(copy.deepcopy(run))
        findings = []
        for _ in range(5000):
            events = step(state, site, track)
            findings.extend(
                (state["time"], obj["fixture"]) for kind, _, obj in events if kind == "observation"
            )
            if state["complete"]:
                break
        assert state["complete"]
        assert sorted(key for _, key in findings) == ["crack", "debris", "sensor"]
        return state["time"], findings

    assert traverse() == traverse()


def test_hold_degraded_and_outage_are_independent(site):
    run = config(site)
    state = initial(run)
    track = Track(site.spec["route"], site.origin)
    step(state, site, track)
    run["state"] = "holding"
    was = state["truth"].copy()
    step(state, site, track)
    assert state["truth"] == was and state["time"] == 100
    run["state"] = "running"
    run["scenario_flags"]["gnss_degraded"] = True
    previous = copy.deepcopy(state["last_fix"])
    for _ in range(80):
        events = step(state, site, track)
    poses = [payload for kind, _, payload in events if kind == "pose"]
    assert len(poses) == 2 and all(p["position_source"] == "last_known" for p in poses)
    assert all(p["measurement_time_ms"] == 100 and p["uncertainty_m"] > 10 for p in poses)
    assert state["last_fix"] == previous and state["truth"] != was
    run["scenario_flags"] = {"gnss_degraded": False, "link_down": True}
    events = step(state, site, track)
    assert ("link_state", None, {"connected": False}) in events
    assert all(p["position_source"] == "gnss" for kind, _, p in events if kind == "pose")
    run["state"] = "returning"
    for _ in range(100):
        step(state, site, track)
    assert state["complete"] and all(dist == 0 for dist in state["distance"].values())


def test_no_fix_during_initial_gnss_outage(site):
    run = config(site)
    run["scenario_flags"]["gnss_degraded"] = True
    events = step(initial(run), site, Track(run["config"]["route"], site.origin))
    assert not any(e[0] == "pose" for e in events)
    assert any(e[0] == "sensor_quality" for e in events)


def test_restart_preserves_run_time_pose_and_inflight_exactly(tmp_path, site):
    path = tmp_path / "edge.sqlite"
    spool = Spool(path)
    run = config(site)
    rid = run["id"]
    spool.discover(run)
    for _ in range(23):
        spool.tick(rid, site)
    inflight = spool.batch(rid, 16)
    old = spool.runs()[0]
    assert old["time"] == 1150
    spool.close()
    spool = Spool(path)
    spool.new_process_epoch()
    assert spool.batch(rid) == inflight
    spool.tick(rid, site)
    state = spool.runs()[0]
    assert state["time"] == old["time"] + 50 and state["distance"]["uav-01"] > old["distance"]["uav-01"]
    before = spool.count(rid)
    spool.ack(rid, inflight, [inflight[-1]["event_id"], "spurious-id"], 0)
    assert spool.count(rid) == before - 1
    assert spool.batch(rid) == inflight[:-1]
    spool.ack(rid, inflight, [e["event_id"] for e in inflight], len(inflight) - 1)
    remaining = spool.batch(rid)
    new = [e for e in remaining if e["sim_time_ms"] > old["time"]]
    assert new and all(e["source_epoch"] != inflight[0]["source_epoch"] for e in new)
    assert min(e["source_sequence"] for e in new) == 1
    assert len({e["event_id"] for e in inflight + remaining}) == len(inflight + remaining)
    spool.close()


def test_outage_overflow_reserved_retry_and_terminal_gap_recovery(tmp_path, site):
    path = tmp_path / "edge.sqlite"
    spool = Spool(path, limit=32)
    run = config(site)
    rid = run["id"]
    spool.discover(run)
    spool.tick(rid, site)
    protected = spool.batch(rid)
    run["scenario_flags"]["link_down"] = True
    spool.discover(run)
    for _ in range(150):
        spool.tick(rid, site)
    state = spool.runs()[0]
    assert state["lost"] > 200 and spool.count(rid) == 32
    assert spool.batch(rid) == protected
    spool.close()
    spool = Spool(path, limit=32)
    spool.new_process_epoch()
    run["scenario_flags"]["link_down"] = False
    run["state"] = "aborted"
    run["control_version"] = 2
    spool.discover(run, apply_control=True)
    parsed = []
    while spool.count(rid):
        batch = spool.batch(rid, reorder=True)
        parsed.extend(batch)
        spool.ack(rid, batch, [e["event_id"] for e in batch], 0)
        spool.tick(rid, site)
    gap = [e for e in parsed if e["type"] == "gap"]
    assert len(gap) == 1 and gap[0]["payload"]["lost_count"] == state["lost"]
    assert gap[0]["payload"]["end_ms"] >= gap[0]["payload"]["start_ms"]
    assert len(parsed) + state["lost"] == state["generated"] + 1
    spool.close()


def test_outbox_transaction_rolls_back_checkpoint_and_pose(tmp_path, site):
    spool = Spool(tmp_path / "edge.sqlite")
    run = config(site)
    rid = run["id"]
    spool.discover(run)
    spool.tick(rid, site)
    before = spool.runs()[0]
    count = spool.count(rid)
    spool.db.execute(
        "CREATE TRIGGER full_disk BEFORE INSERT ON queue BEGIN SELECT RAISE(FAIL,'disk exhausted'); END"
    )
    with pytest.raises(Exception, match="disk exhausted"):
        spool.tick(rid, site)
    assert spool.runs()[0] == before and spool.count(rid) == count
    spool.close()


def test_timed_link_schedule_is_one_shot_across_restart(tmp_path, site):
    from main import schedule_link

    spool = Spool(tmp_path / "schedule.sqlite")
    run = config(site, "link_loss")
    spool.discover(run)
    state = spool.runs()[0]
    state["time"] = 11999
    assert schedule_link(state) is None
    state["time"] = 12000
    assert schedule_link(state) == (1, True)
    run["scenario_flags"]["link_down"] = True
    spool.discover(run, scheduled_phase=1)
    spool.new_process_epoch()
    state = spool.runs()[0]
    state["time"] = 17999
    assert schedule_link(state) is None
    state["time"] = 18000
    assert schedule_link(state) == (2, False)
    run["scenario_flags"]["link_down"] = False
    spool.discover(run, scheduled_phase=2)
    state = spool.runs()[0]
    state["time"] = 25000
    assert schedule_link(state) is None
    spool.close()


def test_command_confirmation_after_terminal_restart(tmp_path, site):
    from datetime import datetime, timezone, timedelta

    spool = Spool(tmp_path / "receipt.sqlite")
    run = config(site)
    rid = run["id"]
    spool.discover(run)
    offer = {
        **run,
        "state": "aborted",
        "control_version": 2,
        "delivery_command_id": "abort-cmd",
        "delivery_expires_at": (datetime.now(timezone.utc) + timedelta(seconds=5)).isoformat(),
    }
    receipt = spool.apply_offer(offer)
    assert receipt == {
        "command_id": "abort-cmd",
        "control_version": 2,
        "applied_sim_time_ms": 0,
    }
    assert spool.runs()[0]["run"]["state"] == "aborted"
    spool.close()
    spool = Spool(tmp_path / "receipt.sqlite")
    spool.new_process_epoch()
    assert spool.runs()[0]["receipt"] == receipt
    assert spool.apply_offer(offer) == receipt
    spool.confirm_receipt(rid, {"command_id": "unrelated", "control_version": 2})
    assert spool.runs()[0]["receipt"] == receipt
    spool.confirm_receipt(rid, receipt)
    assert spool.runs() == []
    spool.close()


def test_expired_or_conflicting_offer_never_changes_local_motion(tmp_path, site):
    from datetime import datetime, timezone, timedelta

    spool = Spool(tmp_path / "invalid.sqlite")
    run = config(site)
    spool.discover(run)
    offer = {
        **run,
        "state": "holding",
        "control_version": 2,
        "delivery_command_id": "hold-cmd",
        "delivery_expires_at": (datetime.now(timezone.utc) - timedelta(seconds=1)).isoformat(),
    }
    assert spool.apply_offer(offer) is None
    offer.update(
        delivery_expires_at=(datetime.now(timezone.utc) + timedelta(seconds=2)).isoformat(),
        control_version=5,
    )
    assert spool.apply_offer(offer) is None
    assert spool.runs()[0]["run"]["state"] == "running"
    spool.close()


def test_real_sqlite_page_limit_preserves_last_committed_tick(tmp_path, site):
    import sqlite3

    spool = Spool(tmp_path / "limited.sqlite")
    run = config(site)
    spool.discover(run)
    rid = run["id"]
    page_count = spool.db.execute("PRAGMA page_count").fetchone()[0]
    spool.db.execute(f"PRAGMA max_page_count={page_count + 2}")
    for _ in range(1000):
        before = spool.runs()[0]
        queued = spool.count(rid)
        try:
            spool.tick(rid, site)
        except sqlite3.OperationalError as error:
            assert error.sqlite_errorcode == sqlite3.SQLITE_FULL
            break
    else:
        pytest.fail("Bounded SQLite database did not reach its page limit")
    assert spool.runs()[0] == before and spool.count(rid) == queued
    spool.close()


def test_guest_expiry_keeps_outbox_until_confirmed_retirement(site, tmp_path, monkeypatch):
    from main import control_run
    import main

    retirements = []
    monkeypatch.setattr(main, "log_event", lambda event, **fields: retirements.append((event, fields)))

    spool = Spool(tmp_path / "edge.sqlite")
    run = config(site)
    run["config"]["guest_expires_at"] = "2099-01-01T00:00:00+00:00"
    spool.discover(run)
    spool.tick(run["id"], site)
    count = spool.count(run["id"])
    receipt = spool.apply_offer(
        {
            **run,
            "state": "holding",
            "control_version": 2,
            "delivery_command_id": "unconfirmed-hold",
            "delivery_expires_at": "2099-01-01T00:00:00+00:00",
        }
    )
    run["scenario_flags"]["link_down"] = True
    spool.discover(run)
    with pytest.raises(ValueError):
        spool.retire(run["id"])
    spool.db.execute(
        """UPDATE runs SET checkpoint=json_set(checkpoint,'$.run.config.guest_expires_at',?)
        WHERE id=?""",
        ("2001-01-01T00:00:00+00:00", run["id"]),
    )
    control_run(spool, lambda path: {"retained": True}, spool.runs()[0], None)
    assert spool.count(run["id"]) == count
    control_run(spool, lambda path: {"retained": False}, spool.runs()[0], None)
    assert not spool.runs() and not spool.batch(run["id"])
    event, fields = retirements[-1]
    assert event == "expired_guest_recording_removed"
    assert fields["pending_receipt"] == receipt and fields["unacknowledged_events"] == count
    # A late upload acknowledgement racing deletion is harmless.
    spool.ack(run["id"], [], [], 0)
    run["config"]["guest_expires_at"] = "2001-01-01T00:00:00+00:00"
    spool.discover(run)
    spool.tick(run["id"], site)
    assert spool.count(run["id"]) == 0 and spool.runs()[0]["time"] == 0
    spool.close()


def test_execution_rejects_delayed_return_and_replays_negative_receipt(tmp_path, site):
    from datetime import datetime, timezone, timedelta

    path = tmp_path / "degraded.sqlite"
    spool = Spool(path)
    run = config(site, scenario="gnss_degradation")
    rid = run["id"]
    spool.discover(run)
    for _ in range(159):
        spool.tick(rid, site)
    assert spool.runs()[0]["last_quality"] == "nominal"
    offer = dict(
        run,
        delivery_action="return_home",
        state="returning",
        delivery_command_id="delayed",
        control_version=2,
        delivery_expires_at=(datetime.now(timezone.utc) + timedelta(seconds=30)).isoformat(),
    )
    for _ in range(62):
        spool.tick(rid, site)
    receipt = spool.apply_offer(offer)
    assert receipt["status"] == "rejected" and "GNSS" in receipt["reason"]
    assert receipt["applied_sim_time_ms"] == 11050
    spool.close()
    spool = Spool(path)
    assert spool.apply_offer(offer) == receipt
    state = spool.runs()[0]
    assert state["run"]["state"] == "running" and state["run"]["control_version"] == 1
    assert state["time"] - state["last_fix"]["ugv-01"]["time"] == 3100
    spool.confirm_receipt(rid, receipt)
    expired = spool.apply_offer(
        dict(offer, delivery_command_id="late", delivery_expires_at="2000-01-01T00:00:00Z")
    )
    assert expired["status"] == "expired"
    spool.close()


def test_repeat_capture_retains_both_clocks_across_lost_receipt_and_restart(tmp_path):
    from datetime import datetime, timezone, timedelta

    site = Site(EDGE.parents[1] / "apps/operator-ui/public/site/trail/trail-v1")
    run = config(site)
    rid = run["id"]
    path = tmp_path / "capture.sqlite"
    spool = Spool(path)
    spool.discover(run)
    for _ in range(125):
        spool.tick(rid, site)
    assert "debris" in spool.runs()[0]["found"]
    start = datetime.now(timezone.utc)
    offer = dict(
        run,
        delivery_action="repeat_capture",
        delivery_command_id="repeat",
        control_version=2,
        delivery_expires_at=(start + timedelta(seconds=10)).isoformat(),
    )
    receipt = spool.apply_offer(offer)
    assert receipt["capture_id"] and receipt["applied_sim_time_ms"] == 6250
    assert start <= datetime.fromisoformat(receipt["captured_at"]) <= datetime.now(timezone.utc)
    spool.close()

    spool = Spool(path)
    spool.new_process_epoch()
    spool.tick(rid, site)
    assert spool.apply_offer(offer) == receipt
    spool.confirm_receipt(rid, receipt)
    assert spool.apply_offer(offer) is None
    assert spool.runs()[0]["run"]["control_version"] == 2
    spool.close()
