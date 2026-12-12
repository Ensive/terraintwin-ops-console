"""Fixed-step civilian inspection simulation. Truth never enters the pose envelope."""

import bisect
import hashlib
from functools import lru_cache
import json
import math
from pathlib import Path
from geo import heading, terrain_height, to_geo, to_local

STEP_MS = 50
SPEED_MPS = {"uav-01": 15.0, "ugv-01": 3.0}
EYE_HEIGHT = {"uav-01": 26.0, "ugv-01": 0.0}


class Site:
    def __init__(self, path):
        self.spec = json.loads((Path(path) / "site.json").read_text())
        self.heights = json.loads((Path(path) / "heightmap.json").read_text())
        self.origin = self.spec["origin"]

    def surface(self, e, n):
        return terrain_height(e, n, self.spec["grid"], self.heights)


@lru_cache(maxsize=16)
def installed_site(root, site_id, version, frozen_hashes):
    manifest = json.loads((root / "packs.json").read_text())
    entry = manifest.get(version)
    if (
        not entry
        or entry["id"] != site_id
        or (frozen_hashes and dict(frozen_hashes) != entry["files"])
    ):
        raise ValueError(f"Restore site pack {site_id}/{version}")
    folder = root if version == "riverside-v1" else root / site_id / version
    for filename, digest in entry["files"].items():
        if hashlib.sha256((folder / filename).read_bytes()).hexdigest() != digest:
            raise ValueError(f"Replace corrupt pack {site_id}/{version}")
    resolved = Site(folder)
    if (resolved.spec["id"], resolved.spec["version"]) != (site_id, version):
        raise ValueError("Site manifest mismatch")
    return resolved


def run_site(root, config):
    return installed_site(
        root,
        config.get("site_id", "riverside-bridge"),
        config.get("terrain_version", "riverside-v1"),
        tuple(sorted(config.get("site_hashes", {}).items())),
    )


class Track:
    def __init__(self, route, origin):
        self.points = [to_local(p, origin) for p in route]
        self.distances = [0.0]
        for left, right in zip(self.points, self.points[1:]):
            self.distances.append(self.distances[-1] + math.dist(left, right))
        self.length = self.distances[-1]

    def at(self, distance, returning):
        i = min(
            len(self.points) - 2,
            max(0, bisect.bisect_right(self.distances, distance) - 1),
        )
        a, b = self.points[i : i + 2]
        length = self.distances[i + 1] - self.distances[i]
        fraction = (
            min(1, max(0, (distance - self.distances[i]) / length)) if length else 0
        )
        de, dn = b[0] - a[0], b[1] - a[1]
        return (
            a[0] + de * fraction,
            a[1] + dn * fraction,
            (heading(de, dn) + (180 if returning else 0)) % 360,
        )


def initial(run):
    return {
        "run": run,
        "time": run.get("sim_time_ms", 0),
        "distance": dict.fromkeys(SPEED_MPS, 0.0),
        "last_fix": {},
        "truth": {},
        "found": [],
        "started": False,
        "complete": False,
        "samples": 0,
        "last_link": None,
        "last_quality": None,
        "generated": 0,
        "committed": 0,
        "duplicates": 0,
        "lost": 0,
    }


def step(state, site, track):
    """Advance exactly one fixed step. Edge commits result and checkpoint atomically."""
    run = state["run"]
    mode = run["state"]
    if mode in ("completed", "aborted") or (mode == "ready" and state["samples"]):
        return []
    if mode != "ready":
        state["time"] += STEP_MS
        state["started"] = True
    now = state["time"]
    link = not run["scenario_flags"].get("link_down", False)
    scheduled = run["config"]["scenario"] == "gnss_degradation" and 8000 <= now < 20000
    degraded = scheduled or run["scenario_flags"].get("gnss_degraded", False)
    events = []
    if link != state["last_link"]:
        events.append(("link_state", None, {"connected": link}))
        state["last_link"] = link
    quality = "degraded" if degraded else "nominal"
    if quality != state["last_quality"]:
        events.extend(
            (
                "sensor_quality",
                asset,
                {"quality": quality, "uncertainty_m": 4.0 if degraded else 1.5},
            )
            for asset in SPEED_MPS
        )
        state["last_quality"] = quality
    returning = mode == "returning"
    at_end = []
    for asset, speed in SPEED_MPS.items():
        prev = state["distance"][asset]
        if mode in ("running", "returning"):
            delta = speed * STEP_MS / 1000 * (-1 if returning else 1)
            state["distance"][asset] = min(track.length, max(0, prev + delta))
        dist = state["distance"][asset]
        e, n, bearing = track.at(dist, returning)
        truth = to_geo(e, n, site.origin)
        state["truth"][asset] = truth
        ground = site.surface(e, n)
        speed_now = abs(dist - prev) * 1000 / STEP_MS
        at_end.append(dist <= 0 if returning else dist >= track.length)
        # Keep the last measured fix and altitude through GNSS degradation.
        # The device can report power while the last coordinate becomes stale.
        if degraded and asset not in state["last_fix"]:
            continue
        if not degraded:
            state["last_fix"][asset] = {
                "time": now,
                "position": truth,
                "height": ground + EYE_HEIGHT[asset],
                "heading": bearing,
                "speed": speed_now,
            }
        fix = state["last_fix"][asset]
        events.append(
            (
                "pose",
                asset,
                {
                    "position": fix["position"],
                    "agl_m": EYE_HEIGHT[asset],
                    "origin_height_m": round(fix["height"], 3),
                    "heading_deg": round(fix["heading"], 3),
                    "speed_mps": round(fix["speed"], 3),
                    "battery_pct": round(max(0, 100 - now / 150000), 3),
                    "measurement_time_ms": fix["time"],
                    "position_source": "last_known" if degraded else "gnss",
                    "uncertainty_m": round(
                        min(180, 4.0 + (now - fix["time"]) / 1000 * speed)
                        if degraded
                        else 1.5,
                        2,
                    ),
                },
            )
        )
        if mode != "running" or degraded:
            continue
        for obs in site.spec["findings"]:
            if obs["key"] in state["found"] or obs["asset_id"] != asset:
                continue
            if math.dist((e, n), to_local(obs["position"], site.origin)) > 12:
                continue
            events.append(
                (
                    "observation",
                    asset,
                    {
                        "title": obs["title"],
                        "description": obs["description"],
                        "position": obs["position"],
                        "fixture": obs["key"],
                    },
                )
            )
            state["found"].append(obs["key"])
    state["complete"] = all(at_end) and mode in ("running", "returning")
    state["samples"] += 1
    return events
