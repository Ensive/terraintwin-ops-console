from pathlib import Path
import shutil

import pytest
from geo import to_local, to_scene
from simulation import Track, initial, run_site, step

ROOT = Path(__file__).resolve().parents[3] / "apps/operator-ui/public/site"


def test_v2_install_keeps_v1_and_missing_assets_never_fall_back(tmp_path):
    shutil.copy(ROOT / "packs.json", tmp_path)
    config = dict(site_id="trail", terrain_version="trail-v1")
    shutil.copytree(ROOT / "trail/trail-v1", tmp_path / "trail/trail-v1")
    old = run_site(tmp_path, config)
    with pytest.raises(OSError):
        run_site(tmp_path, {**config, "terrain_version": "trail-v2"})
    shutil.copytree(ROOT / "trail/trail-v2", tmp_path / "trail/trail-v2")
    current = run_site(tmp_path, {**config, "terrain_version": "trail-v2"})
    assert old.origin != current.origin and old.heights != current.heights
    from simulation import installed_site

    installed_site.cache_clear()
    assert run_site(tmp_path, config).heights == old.heights
    with pytest.raises(ValueError):
        run_site(tmp_path, {**config, "site_id": "culvert"})
    with pytest.raises(ValueError):
        run_site(tmp_path, {**config, "terrain_version": "trail-v3"})


def test_control_points_and_deck():
    site = run_site(ROOT, dict(site_id="trail", terrain_version="trail-v1"))
    for ll, east, north, navd in [
        ([-75.45017428891288, 40.093840673886355], -100, -40, 69.15344),
        ([-75.44782571108712, 40.09455932611365], 100, 40, 55.18522),
    ]:
        pos = to_local(ll, site.origin)
        assert pos == pytest.approx((east, north), abs=0.001)
        height = site.surface(*pos)
        assert to_scene(*pos, height) == pytest.approx(
            (east, height, -north), abs=0.001
        )
        assert height + site.spec["origin_navd88_m"] == pytest.approx(navd, abs=0.2)
    bridge = run_site(ROOT, dict(site_id="culvert", terrain_version="culvert-v1"))
    assert bridge.surface(0, 0) + bridge.spec["origin_navd88_m"] == pytest.approx(
        64.524, abs=0.001
    )


@pytest.mark.parametrize("version", ["trail-v1", "trail-v2", "culvert-v1"])
def test_restart_repeats_generated_checkpoints_and_missing_fixes_skip_them(version):
    config = dict(
        site_id=version.split("-")[0], terrain_version=version, scenario="nominal"
    )
    site = run_site(ROOT, config)
    track = Track(site.spec["route"], site.origin)

    def execute(degraded):
        state = initial(
            dict(
                config=config,
                state="running",
                scenario_flags={"gnss_degraded": degraded},
            )
        )
        frames = []
        for _ in range(1600):
            events = step(state, site, track)
            frames.extend(
                (state["time"], asset, data["fixture"])
                for kind, asset, data in events
                if kind == "observation"
            )
            if state["complete"]:
                return frames, state["time"]
        pytest.fail("No route completion")

    frames, duration = execute(False)
    assert (frames, duration) == execute(False)
    assert [f[2] for f in frames] == ["crack", "debris"]
    assert 5950 <= frames[1][0] <= 6050
    assert duration > 40000
    assert execute(True) == ([], duration)
