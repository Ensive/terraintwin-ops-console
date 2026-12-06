import math
from pathlib import Path
import pytest
from geo import to_local
from normalization import Clock, Sample, normalize
from simulation import Site, initial
from spool import Spool


@pytest.fixture
def site():
    return Site(Path(__file__).resolve().parents[3] / "apps/operator-ui/public/site")


def config(site):
    return {
        "id": "capture",
        "mission_id": "riverside",
        "state": "running",
        "control_version": 0,
        "sim_time_ms": 0,
        "config": {
            "source_mode": "ros2",
            "scenario": "nominal",
            "route": site.spec["route"],
        },
        "scenario_flags": {"link_down": False, "gnss_degraded": False},
    }


def sample(site, stamp, east=100, yaw=math.pi / 2):
    return Sample(
        stamp,
        (east, 50, site.surface(east, 50) + 26),
        (0, 0, math.sin(yaw / 2), math.cos(yaw / 2)),
        (2, 0, 0),
    )


def test_odom_axis_heading_clock_and_optional_sensor(site):
    state = initial(config(site))
    clock = Clock()
    assert normalize(state, site, "uav-01", sample(site, 8300), clock) == []
    clock.observe(8300)
    events = normalize(state, site, "uav-01", sample(site, 8300), clock, 91.25)
    pose = events[-1][2]
    assert (
        pose["measurement_time_ms"] == 0
        and pose["agl_m"] == 26
        and pose["battery_pct"] == 91.25
    )
    assert pose["heading_deg"] == pytest.approx(0, abs=1e-6)
    assert to_local(pose["position"], site.origin) == pytest.approx([100, 50], abs=1e-6)
    clock.observe(8400)
    exposed = normalize(state, site, "uav-01", sample(site, 8400, 110, 0), clock)[-1][2]
    assert (
        exposed["position_source"] == "estimated"
        and exposed["heading_deg"] == 90
        and exposed["battery_pct"] is None
    )
    assert not normalize(state, site, "uav-01", sample(site, 8350), clock)


def test_fix_and_link_are_independent(site):
    run = config(site)
    state = initial(run)
    clock = Clock()
    clock.observe(100)
    before = normalize(state, site, "uav-01", sample(site, 100), clock)[-1][2]
    run["scenario_flags"]["gnss_degraded"] = True
    clock.observe(700)
    stale = normalize(state, site, "uav-01", sample(site, 700, 140), clock)[-1][2]
    assert stale["position"] == before["position"] and stale["measurement_time_ms"] == 0
    assert (
        stale["position_source"] == "last_known"
        and stale["uncertainty_m"] > 4
        and state["last_link"]
    )
    run["scenario_flags"] = {"link_down": True, "gnss_degraded": False}
    clock.observe(900)
    events = normalize(state, site, "uav-01", sample(site, 900, 144), clock)
    assert ("link_state", None, {"connected": False}) in events
    assert events[-1][2]["position"] != before["position"]


def test_invalid_quaternion_and_location_do_not_create_pose(site):
    state = initial(config(site))
    clock = Clock()
    clock.observe(0)
    for invalid in [
        Sample(0, (0, 0, 0), (0, 0, 0, 0), (0, 0, 0)),
        sample(site, 0, 1000),
        sample(site, 5000),
    ]:
        with pytest.raises(ValueError):
            normalize(state, site, "uav-01", invalid, clock)
    assert state["samples"] == 0


def test_restarted_clock_and_bridge_recover_exact_outbox(tmp_path, site):
    run = config(site)
    path = tmp_path / "ros.sqlite"
    spool = Spool(path, identity="ros2")
    spool.discover(run)
    clock = Clock()
    rid = run["id"]

    def receive(stamp):
        clock.observe(stamp)
        spool.record(
            rid, lambda s: normalize(s, site, "uav-01", sample(site, stamp), clock)
        )

    receive(10000)
    receive(10400)
    original = spool.batch(rid)
    assert original[-1]["sim_time_ms"] == 400
    spool.close()
    spool = Spool(path, identity="ros2")
    clock = Clock()
    receive(10600)
    assert spool.batch(rid) == original
    spool.ack(rid, original, [e["event_id"] for e in original], 0)
    resumed = spool.batch(rid)
    first = resumed[0]
    assert (
        first["sim_time_ms"] == 600
        and first["source_epoch"] != original[-1]["source_epoch"]
        and first["source_sequence"] == 1
    )
    spool.ack(rid, resumed, [e["event_id"] for e in resumed], 0)
    # A clock reset inside the same subscriber process creates a distinct epoch.
    receive(0)
    receive(100)
    restarted = spool.batch(rid)
    assert restarted[0]["sim_time_ms"] == 601 and restarted[-1]["sim_time_ms"] == 701
    assert (
        restarted[0]["source_epoch"] != first["source_epoch"]
        and restarted[0]["source_sequence"] == 1
    )
    assert all(e["source_id"] == "ros2" for e in original + resumed + restarted)
    spool.close()


def test_authoritative_cutoff_releases_reservations_and_bounds_old_runs(tmp_path, site):
    from retention import retire_closed

    spool = Spool(tmp_path / "captures.sqlite", identity="ros2")
    clock = Clock()
    clock.observe(10)
    total = 0
    for i in range(24):
        run = config(site)
        rid = run["id"] = f"recording-{i}"
        spool.discover(run)
        spool.record(
            rid, lambda s: normalize(s, site, "ugv-01", sample(site, 10), clock)
        )
        batch = spool.batch(rid)
        total += len(batch)
        # Healthy discovery during a simulated link outage still advertises this run.
        assert retire_closed(spool, {rid}) == [] and spool.batch(rid) == batch
        retired = retire_closed(spool, set())
        assert len(retired) == 1 and retired[0]["unacknowledged_at_cutoff"] == len(
            batch
        )
        assert not spool.count(rid)
    assert spool.db.execute("SELECT count(*) FROM runs").fetchone()[0] == 16
    assert spool.db.execute("SELECT count(*) FROM inflight").fetchone()[0] == 0
    stats = spool.db.execute("SELECT * FROM recording_totals").fetchone()
    assert stats["finished"] == 24 and stats["unacknowledged_at_cutoff"] == total
    spool.close()
