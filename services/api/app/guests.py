"""Capacity accounting and expiry of the public, anonymous demonstration."""

from collections import Counter
from datetime import timedelta
from threading import Lock
from time import monotonic

from fastapi import HTTPException

from . import events, media, plans
from .db import log, now, query, rows, uid

SESSION_MINUTES = 30
MAX_ACTIVE = 8
MAX_RETAINED = 16
MAX_WRITES = 128
MAX_RUNS = 4
MAX_UPLOADS = 4


# Per-process admission limits for the single API replica. No peer/IP history is retained.
HTTP_RATE = 120
HTTP_BURST = 240
MAX_HTTP_IN_FLIGHT = 32
MAX_STREAMS_PER_VISITOR = 2
_admission = Lock()
_tokens = float(HTTP_BURST)
_last_request = monotonic()
_http_active = 0
_streams = Counter()


def start_request():
    global _tokens, _last_request, _http_active
    with _admission:
        current = monotonic()
        _tokens = min(HTTP_BURST, _tokens + (current - _last_request) * HTTP_RATE)
        _last_request = current
        if _tokens < 1 or _http_active >= MAX_HTTP_IN_FLIGHT:
            return False
        _tokens -= 1
        _http_active += 1
        return True


def finish_request():
    global _http_active
    with _admission:
        _http_active -= 1


def open_stream(sid):
    with _admission:
        if (
            _streams[sid] >= MAX_STREAMS_PER_VISITOR
            or _streams.total() >= MAX_ACTIVE * MAX_STREAMS_PER_VISITOR
        ):
            return False
        _streams[sid] += 1
        return True


def close_stream(sid):
    with _admission:
        _streams[sid] -= 1
        if not _streams[sid]:
            del _streams[sid]


def provision(db):
    query(db, "SELECT pg_advisory_xact_lock(48170456)")
    active, retained = query(
        db,
        """SELECT count(*) FILTER (WHERE expires_at>now()), count(*)
        FROM browser_session s JOIN guest_quota q ON q.session_id=s.id""",
    ).one()
    if active >= MAX_ACTIVE or retained >= MAX_RETAINED:
        raise HTTPException(
            429, "All private demo workspaces are occupied. Try again later.", headers={"Retry-After": "60"}
        )
    sid = uid()
    expires = now() + timedelta(minutes=SESSION_MINUTES)
    query(db, "INSERT INTO browser_session(id,expires_at) VALUES(:sid,:ex)", sid=sid, ex=expires)
    query(db, "INSERT INTO guest_quota(session_id) VALUES(:sid)", sid=sid)
    workspace = "guest-" + sid
    mission = plans.create_mission(db, workspace, "Riverside Bridge", None, "nominal")
    events.new_run(db, {**mission, "guest_expires_at": expires.isoformat()})
    return sid, workspace


def charge(db, sid):
    remaining = query(
        db,
        """UPDATE guest_quota SET writes=writes+1
        WHERE session_id=:sid AND writes<:budget RETURNING writes""",
        sid=sid,
        budget=MAX_WRITES,
    ).scalar()
    if remaining is None:
        raise HTTPException(429, "This visitor session has reached its write limit.")


def retire_expired(db):
    # Keep a two-minute drain interval after browser expiry for durable edge receipts and backfill.
    sid = query(
        db,
        """SELECT s.id FROM browser_session s JOIN guest_quota q ON q.session_id=s.id
        WHERE s.expires_at<now()-interval '2 minutes' ORDER BY expires_at LIMIT 1 FOR UPDATE OF q SKIP LOCKED""",
    ).scalar()
    if not sid:
        return
    workspace = "guest-" + sid
    missions = list(
        query(db, "SELECT id FROM mission WHERE workspace=:ws FOR UPDATE", ws=workspace).scalars()
    )
    runs = list(query(db, "SELECT id FROM run WHERE mission_id=ANY(:ids) FOR UPDATE", ids=missions).scalars())
    findings = list(query(db, "SELECT id FROM finding WHERE run_id=ANY(:ids) FOR UPDATE", ids=runs).scalars())
    rows(db, "SELECT id FROM media WHERE finding_id=ANY(:ids) FOR UPDATE", ids=findings)
    store = media.storage()
    for rid in runs:
        # A scoped prefix also includes originals from interrupted upload transactions.
        for page in store.get_paginator("list_objects_v2").paginate(Bucket=media.BUCKET, Prefix=rid + "/"):
            for item in page.get("Contents", []):
                store.delete_object(Bucket=media.BUCKET, Key=item["Key"])
    query(db, "DELETE FROM audit WHERE target=ANY(:ids)", ids=missions + runs + findings)
    query(db, "DELETE FROM media WHERE finding_id=ANY(:ids)", ids=findings)
    query(db, "DELETE FROM finding WHERE run_id=ANY(:ids)", ids=runs)
    query(db, "DELETE FROM event WHERE run_id=ANY(:ids)", ids=runs)
    query(db, "DELETE FROM command WHERE run_id=ANY(:ids)", ids=runs)
    query(db, "DELETE FROM run WHERE mission_id=ANY(:ids)", ids=missions)
    query(db, "DELETE FROM plan WHERE mission_id=ANY(:ids)", ids=missions)
    query(db, "DELETE FROM mission WHERE workspace=:ws", ws=workspace)
    query(db, "DELETE FROM browser_session WHERE id=:sid", sid=sid)
    log("guest.retirement", runs=len(runs), findings=len(findings))
