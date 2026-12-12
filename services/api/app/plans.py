from fastapi import HTTPException
from .db import query, one, rows, audit, uid, encode
from . import packs


def geo(kind, coordinates):
    return encode(dict(type=kind, coordinates=coordinates))


def plan_row(db, mission_id, revision, route, scenario, pack):
    route_geo = geo("LineString", route)
    boundary_geo = geo("Polygon", [pack["geofence"]])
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
    for zone in pack["zones"]:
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
        terrain=pack["version"],
        warnings=encode(warnings),
    )


def create_mission(
    db,
    workspace,
    name,
    route,
    scenario,
    mid=None,
    *,
    site_id="riverside-bridge",
    terrain_version=packs.LEGACY,
):
    if not name.strip():
        raise HTTPException(422, "Mission name is required")
    mid = mid or uid()
    _, pack, _ = packs.resolve(terrain_version, site_id)
    boundary = pack["geofence"]
    query(
        db,
        "INSERT INTO mission(id,workspace,name,boundary) VALUES(:mid,:ws,:name,ST_GeomFromGeoJSON(:geom))",
        mid=mid,
        ws=workspace,
        name=name.strip(),
        geom=geo("Polygon", [boundary]),
    )
    plan_row(db, mid, 1, route or pack["route"], scenario, pack)
    return mission(db, workspace, mid)


def missions(db, workspace, mid=None, q="", site="", status="", after="", limit=100):
    result = rows(
        db,
        """SELECT m.id,m.name,m.revision,p.terrain_version,p.scenario,p.warnings,
        (ST_AsGeoJSON(p.route,12)::jsonb)->'coordinates' route,
        (ST_AsGeoJSON(m.boundary,12)::jsonb)->'coordinates'->0 boundary,ST_Length(p.route::geography) length_m,
        (SELECT id FROM run WHERE mission_id=m.id ORDER BY created_at DESC,id DESC LIMIT 1) latest_run_id
        FROM mission m JOIN plan p ON m.id=p.mission_id AND m.revision=p.revision
        WHERE m.workspace=:ws AND strpos(lower(m.name),lower(:q))>0
        AND (:site='' OR p.terrain_version=:site)
        AND (:status='' OR (SELECT state FROM run WHERE mission_id=m.id
          ORDER BY created_at DESC,id DESC LIMIT 1)=:status)
        AND (:after='' OR (m.created_at,m.id)>(SELECT created_at,id FROM mission
          WHERE id=:after AND workspace=:ws)) """
        + ("AND m.id=:mid " if mid else "")
        + "ORDER BY m.created_at,m.id LIMIT :lim",
        q=q,
        site=site,
        status=status,
        after=after,
        lim=limit,
        ws=workspace,
        mid=mid,
    )
    installed = packs.inventory()
    for row in result:
        row["site_id"] = installed.get(row["terrain_version"], {}).get("id", "unavailable")
    return result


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
    previous = mission(db, ident.workspace, mid)
    _, pack, _ = packs.resolve(previous["terrain_version"], previous["site_id"])
    plan_row(db, mid, rev, plan.route, plan.scenario, pack)
    query(db, "UPDATE mission SET revision=:rev WHERE id=:mid", rev=rev, mid=mid)
    audit(db, ident.actor, mid, "plan.save", f"revision {rev}")
    return mission(db, ident.workspace, mid)
