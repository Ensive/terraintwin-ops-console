"""Installed terrain is immutable. New versions install alongside existing recordings."""

import math
import hashlib
import json
from fastapi import HTTPException

from .db import SITE_DIR, rows

LEGACY = "riverside-v1"


def inventory():
    return json.loads((SITE_DIR / "packs.json").read_text())


def resolve(version, site_id, hashes=None):
    """Only trusted manifest entries contribute filesystem path components."""
    try:
        entry = inventory()[version]
        if entry["id"] != site_id or (hashes is not None and hashes != entry["files"]):
            raise ValueError
        directory = SITE_DIR if version == LEGACY else SITE_DIR / site_id / version
        for filename, digest in entry["files"].items():
            if hashlib.sha256((directory / filename).read_bytes()).hexdigest() != digest:
                raise ValueError
        spec = json.loads((directory / "site.json").read_text())
        if (spec["id"], spec["version"]) != (site_id, version):
            raise ValueError
        return directory, spec, entry["files"]
    except (OSError, ValueError, KeyError) as exc:
        raise HTTPException(409, f"Restore site pack {site_id} / {version} and retry.") from exc


def freeze(plan):
    _, spec, hashes = resolve(plan["terrain_version"], plan["site_id"])
    config = dict(plan, site_hashes=hashes)
    if "seed" in spec:
        config.update(
            seed=spec["seed"],
            attribution=spec["attribution"],
            briefing=spec["briefing"],
            criteria=spec["criteria"],
            checkpoints=spec["findings"],
            roles=spec["assets"],
        )
    return config


def fixture(db, record):
    config = rows(
        db,
        """SELECT config FROM run r JOIN finding f ON f.run_id=r.id
                         WHERE f.id=:fid""",
        fid=record["finding_id"],
    )[0]["config"]
    try:
        directory, _, hashes = resolve(
            config.get("terrain_version", LEGACY),
            config.get("site_id", "riverside-bridge"),
            config.get("site_hashes"),
        )
    except HTTPException as exc:
        raise ValueError(exc.detail) from exc
    filename = record["fixture"] + ".jpg"
    if filename not in hashes:
        raise ValueError("Missing inspection fixture")
    return (directory / filename).read_bytes()


def coverage(db, run, choices):
    """A processed image with a co-timed fix does not resolve an obscured view."""
    targets = run["config"].get("checkpoints", [])
    if not targets:
        return []
    evidence = rows(
        db,
        """
        SELECT f.id, o.body->'payload'->>'fixture' AS fixture, f.asset_id,
            jsonb_build_array(ST_X(f.location), ST_Y(f.location)) position,
            (p.event_id IS NOT NULL AND m.id IS NOT NULL) AS image_and_fix_present
        FROM finding f JOIN event o ON o.run_id=f.run_id AND o.event_id=f.id
        LEFT JOIN event p ON p.run_id=f.run_id AND p.sim_time_ms=f.sim_time_ms
          AND p.asset_id=f.asset_id AND p.type='pose' AND p.cursor<=:high
          AND p.body->'payload'->>'position_source'='gnss'
          AND (p.body->'payload'->>'measurement_time_ms')::bigint=f.sim_time_ms
          AND ST_DWithin(f.location::geography, ST_SetSRID(ST_Point(
           (p.body->'payload'->'position'->>0)::float,
           (p.body->'payload'->'position'->>1)::float), 4326)::geography, 13)
        LEFT JOIN media m ON m.finding_id=f.id AND m.fixture IS NOT NULL AND m.status='ready'
        WHERE f.run_id=:rid AND o.cursor<=:high
        ORDER BY image_and_fix_present DESC, o.cursor
        """,
        rid=run["id"],
        high=run["cursor"],
    )
    latest = {item["finding_id"]: item["state"] for item in choices}
    results = []
    for target in targets:
        obscured = target["key"] == "debris"
        observed = next(
            (
                row
                for row in evidence
                if row["fixture"] == target["key"]
                and math.dist(row["position"], target["position"]) < 1e-8
                and row["asset_id"] == target["asset_id"]
                and (not obscured or row["id"] in latest)
            ),
            None,
        )
        present = observed is not None and observed["image_and_fix_present"]
        results.append(
            dict(
                checkpoint=target["title"],
                image_and_fix_present=present,
                evidence_complete=present and not obscured,
                assessment="missing image or fix"
                if not present
                else "obscured · unverified"
                if obscured
                else "available for review",
                decision=latest.get(observed["id"]) if observed else None,
            )
        )
    return results
