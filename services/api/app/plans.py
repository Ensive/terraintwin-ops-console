from fastapi import HTTPException
from .db import query, one, rows, audit, site, uid, encode


def geo(kind, coordinates):
    return encode(dict(type=kind, coordinates=coordinates))


def plan_row(db, mission_id, revision, route, scenario, boundary):
    route_geo = geo("LineString", route)
    boundary_geo = geo("Polygon", [boundary])
    result = one(
        db,
        """WITH g AS (SELECT ST_GeomFromGeoJSON(:route) r,ST_GeomFromGeoJSON(:boundary) b)
        SELECT ST_Covers(b,r) inside,ST_IsValid(r) valid,ST_Length(r::geography) meters FROM g""",
        route=route_geo,
        boundary=boundary_geo,
    )
    if (
        not result["inside"]
        or not result["valid"]
        or result["meters"] < 1
        or any(a == b for a, b in zip(route, route[1:]))
    ):
        raise HTTPException(
            422, "Keep each distinct waypoint inside or on the site boundary; minimum route length is 1 m."
        )
    warnings = []
    for zone in site()["zones"]:
        intersects = one(
            db,
            "SELECT ST_Intersects(ST_GeomFromGeoJSON(:route),ST_GeomFromGeoJSON(:zone)) hit",
            route=route_geo,
            zone=geo("Polygon", [zone["polygon"]]),
        )["hit"]
        if intersects:
            warnings.append(f"Route crosses synthetic low-link zone: {zone['name']}")
    query(
        db,
        """INSERT INTO plan VALUES(:mid,:rev,:scenario,ST_GeomFromGeoJSON(:route),:terrain,CAST(:warnings AS jsonb))""",
        mid=mission_id,
        rev=revision,
        scenario=scenario,
        route=route_geo,
        terrain=site().get("version", "riverside-v1"),
        warnings=encode(warnings),
    )


def create_mission(db, workspace, name, route, scenario, mid=None):
    if not name.strip():
        raise HTTPException(422, "Mission name is required")
    mid = mid or uid()
    boundary = site()["geofence"]
    query(
        db,
        "INSERT INTO mission(id,workspace,name,boundary) VALUES(:mid,:ws,:name,ST_GeomFromGeoJSON(:geom))",
        mid=mid,
        ws=workspace,
        name=name.strip(),
        geom=geo("Polygon", [boundary]),
    )
    plan_row(db, mid, 1, route or site()["route"], scenario, boundary)
    return mission(db, workspace, mid)


def missions(db, workspace, mid=None):
    return rows(
        db,
        """SELECT m.id,m.name,m.revision,p.terrain_version,p.scenario,p.warnings,
        (ST_AsGeoJSON(p.route,12)::jsonb)->'coordinates' route,
        (ST_AsGeoJSON(m.boundary,12)::jsonb)->'coordinates'->0 boundary,ST_Length(p.route::geography) length_m,
        (SELECT id FROM run WHERE mission_id=m.id ORDER BY created_at DESC LIMIT 1) latest_run_id
        FROM mission m JOIN plan p ON m.id=p.mission_id AND m.revision=p.revision
        WHERE m.workspace=:ws """
        + ("AND m.id=:mid " if mid else "")
        + "ORDER BY m.created_at",
        ws=workspace,
        mid=mid,
    )


def mission(db, ws, mid):
    found = missions(db, ws, mid)
    if not found:
        raise HTTPException(404, "Mission unavailable")
    return found[0]


def revise(db, ident, mid, plan):
    r = one(
        db,
        "SELECT revision FROM mission WHERE id=:mid AND workspace=:ws FOR UPDATE",
        mid=mid,
        ws=ident.workspace,
    )
    if r["revision"] != plan.expected_revision:
        raise HTTPException(409, "Plan changed; reload before saving")
    rev = r["revision"] + 1
    plan_row(db, mid, rev, plan.route, plan.scenario, site()["geofence"])
    query(db, "UPDATE mission SET revision=:rev WHERE id=:mid", rev=rev, mid=mid)
    audit(db, ident.role, mid, "plan.save", f"revision {rev}")
    return mission(db, ident.workspace, mid)
