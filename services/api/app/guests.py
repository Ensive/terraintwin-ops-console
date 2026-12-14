"""Capacity accounting and expiry of the public, anonymous demonstration."""

import hmac
import ipaddress
from collections import Counter, OrderedDict
from datetime import timedelta
from threading import Lock
from time import monotonic

from fastapi import HTTPException

from . import events, media, plans, security
from .db import log, now, query, rows, uid

SESSION_MINUTES = 30
MAX_ACTIVE = 8
MAX_RETAINED = 16
MAX_WRITES = 128
MAX_RUNS = 4
MAX_UPLOADS = 4
SHARED_SEATS_PER_ADDRESS = 2
RESERVED_SEATS = 2
MAX_NEW_PER_ADDRESS = 4
NEW_WINDOW_SECONDS = 30 * 60


# Per-process admission limits for the single API replica.
# Raw addresses are short-lived rate-bucket keys. Workspace quotas use keyed digests.
HTTP_RATE = 120
HTTP_BURST = 240
IP_HTTP_RATE = 30
IP_HTTP_BURST = 60
EDGE_DIRECT_RATE = 2000
EDGE_DIRECT_BURST = 4000
EDGE_EXTERNAL_RATE = 10
EDGE_EXTERNAL_BURST = 20
MAX_HTTP_IN_FLIGHT = 32
MAX_STREAMS_PER_VISITOR = 2
_BUCKET_LIMIT = 4096
_BUCKET_IDLE_SECONDS = 60
_admission = Lock()
_tokens = float(HTTP_BURST)
_last_request = monotonic()
_http_active = 0
_streams = Counter()
_ip_http: OrderedDict[str, tuple[float, float]] = OrderedDict()
_edge_direct: OrderedDict[str, tuple[float, float]] = OrderedDict()
_edge_external: OrderedDict[str, tuple[float, float]] = OrderedDict()


def client_address(header):
    """One gateway-supplied address. Lists and garbage share the unknown bucket."""
    if not header:
        return ""
    value = header.strip()
    if not value or any(ord(char) < 33 or ord(char) == 127 for char in value):
        return ""
    try:
        return str(ipaddress.ip_address(value))
    except ValueError:
        return ""


def _allow(store, key, rate, burst, current):
    # Recently used buckets are last. Bound cleanup work on this shared lock.
    for _ in range(4):
        if not store or current - next(iter(store.values()))[1] < _BUCKET_IDLE_SECONDS:
            break
        store.popitem(last=False)
    tokens, seen = store.pop(key, (float(burst), current))
    if len(store) >= _BUCKET_LIMIT:
        store.popitem(last=False)
    tokens = min(burst, tokens + (current - seen) * rate)
    allowed = tokens >= 1
    store[key] = (tokens - int(allowed), current)
    return allowed


def start_request(address=""):
    global _tokens, _last_request, _http_active
    with _admission:
        current = monotonic()
        _tokens = min(HTTP_BURST, _tokens + (current - _last_request) * HTTP_RATE)
        _last_request = current
        if (
            _http_active >= MAX_HTTP_IN_FLIGHT
            or _tokens < 1
            or not _allow(_ip_http, address, IP_HTTP_RATE, IP_HTTP_BURST, current)
        ):
            return False
        _tokens -= 1
        _http_active += 1
        return True


def start_edge(address=""):
    """Direct simulator traffic and public-gateway traffic do not share a budget."""
    with _admission:
        current = monotonic()
        if not address:
            return _allow(_edge_direct, "", EDGE_DIRECT_RATE, EDGE_DIRECT_BURST, current)
        return _allow(_edge_external, address, EDGE_EXTERNAL_RATE, EDGE_EXTERNAL_BURST, current)


def finish_request():
    global _http_active
    with _admission:
        _http_active -= 1


def reset_admission():
    """Test helper. Production never calls this."""
    global _tokens, _last_request, _http_active
    with _admission:
        _tokens = float(HTTP_BURST)
        _last_request = monotonic()
        _http_active = 0
        _streams.clear()
        _ip_http.clear()
        _edge_direct.clear()
        _edge_external.clear()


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


def provision(db, address=""):
    query(db, "SELECT pg_advisory_xact_lock(48170456)")
    network = hmac.digest(security.SECRET.encode(), b"public-workspace-network-v1:" + address.encode(), "sha256")
    active, retained, network_active, network_recent = query(
        db,
        """SELECT count(*) FILTER (WHERE expires_at > now()), count(*),
                  count(*) FILTER (WHERE network_digest = :net AND expires_at > now()),
                  count(*) FILTER (WHERE network_digest = :net AND issued_at > now()-make_interval(secs => :window))
           FROM browser_session s JOIN guest_quota q ON q.session_id=s.id""",
        net=network,
        window=NEW_WINDOW_SECONDS,
    ).one()
    if active >= MAX_ACTIVE or retained >= MAX_RETAINED:
        raise HTTPException(
            429, "All private demo workspaces are occupied. Try again later.", headers={"Retry-After": "60"}
        )
    if network_recent >= MAX_NEW_PER_ADDRESS:
        raise HTTPException(
            429,
            "This network has opened its 30-minute quota of new workspaces. Reopen an existing session or try later.",
            headers={"Retry-After": "60"},
        )
    if network_active >= SHARED_SEATS_PER_ADDRESS and MAX_ACTIVE - active <= RESERVED_SEATS:
        raise HTTPException(
            429,
            "Remaining demo seats are reserved for other networks. Reopen an existing session or try later.",
            headers={"Retry-After": "60"},
        )
    sid = uid()
    expires = now() + timedelta(minutes=SESSION_MINUTES)
    query(db, "INSERT INTO browser_session(id,expires_at) VALUES(:sid,:ex)", sid=sid, ex=expires)
    query(db, "INSERT INTO guest_quota(session_id,network_digest) VALUES(:sid,:net)", sid=sid, net=network)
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
