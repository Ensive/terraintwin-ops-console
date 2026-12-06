import os
from contextlib import contextmanager
from dataclasses import dataclass
from hmac import compare_digest
from itsdangerous import URLSafeTimedSerializer, BadSignature
from fastapi import HTTPException, Request
from .db import engine, query

SECRET = os.environ.get("SESSION_SECRET", "local-terrain-isolated-demo-secret")
TOKEN = os.environ.get("EDGE_TOKEN", "local-edge-only")
SOURCE_TOKENS = {
    "deterministic": TOKEN,
    "ros2": os.environ.get("ROS2_EDGE_TOKEN", "local-demo-ros2-source"),
    "gazebo": os.environ.get("GAZEBO_EDGE_TOKEN", "local-demo-gazebo-source"),
}
if not all(SOURCE_TOKENS.values()) or len(set(SOURCE_TOKENS.values())) != len(SOURCE_TOKENS):
    raise RuntimeError("Telemetry source credentials must be nonempty and distinct")
MODE = os.environ.get("DEMO_MODE", "local")
ORIGINS = set(os.environ.get("ALLOWED_ORIGINS", "http://localhost:4180,http://127.0.0.1:4180").split(","))
signer = URLSafeTimedSerializer(SECRET, salt="terraintwin-session-v1")
if MODE != "local":
    raise RuntimeError(
        "This release requires a loopback-only local demo; public identity integration is unavailable."
    )


@dataclass(frozen=True)
class Identity:
    role: str
    workspace: str
    session_id: str | None = None


def session(cookie):
    try:
        role, workspace, sid = signer.loads(cookie or "", max_age=8 * 3600)
    except (BadSignature, ValueError):
        raise HTTPException(401, "Local demo session required")
    if role not in ("viewer", "operator") or not isinstance(workspace, str):
        raise HTTPException(403, "Invalid session")
    return Identity(role, workspace, sid)


def read(request: Request):
    identity = session(request.cookies.get("terrain_session"))
    with engine.connect() as db:
        if not query(
            db, "SELECT 1 FROM browser_session WHERE id=:sid AND expires_at>now()", sid=identity.session_id
        ).scalar():
            raise HTTPException(401, "Local demo session expired or replaced")
    return identity


def live_session(db, identity):
    row = (
        query(
            db,
            "SELECT mode,epoch FROM browser_session WHERE id=:sid AND expires_at>now() FOR SHARE",
            sid=identity.session_id,
        )
        .mappings()
        .first()
    )
    if row is None:
        raise HTTPException(401, "Local demo session expired or replaced")
    if row["mode"] != "live":
        raise HTTPException(409, "Return to live before editing the mission")
    return row


@contextmanager
def mutation(identity):
    """Serialize each operator write with role replacement and entry to historical mode."""
    with engine.begin() as db:
        live_session(db, identity)
        yield db


def operate(request: Request):
    identity = read(request)
    if identity.role != "operator":
        raise HTTPException(403, "Operator permission required")
    return identity


def edge(request: Request):
    if not compare_digest(request.headers.get("Authorization", ""), "Bearer " + TOKEN):
        raise HTTPException(403, "Edge credential required")


def source_identity(request: Request):
    presented = request.headers.get("Authorization", "")
    for mode, token in SOURCE_TOKENS.items():
        if compare_digest(presented, "Bearer " + token):
            return mode
    raise HTTPException(403, "Telemetry source credential required")
