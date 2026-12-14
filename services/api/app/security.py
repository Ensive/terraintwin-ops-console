import os
from contextlib import contextmanager
from dataclasses import dataclass
from hmac import compare_digest
from urllib.parse import urlsplit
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
MODE = os.environ.get("DEMO_MODE", "local")
PUBLIC = MODE == "public"
TEAM = MODE == "team"
TEAM_KEY = os.getenv("TEAM_KEY", "")
ORIGINS = set(os.environ.get("ALLOWED_ORIGINS", "http://localhost:4180,http://127.0.0.1:4180").split(","))


def validate_settings():
    if MODE not in ("local", "public", "team"):
        raise RuntimeError("Unknown DEMO_MODE")
    if TEAM and (
        os.getenv("TEAM_PROVIDER") != "postgres"
        or len(TEAM_KEY) < 32
        or TEAM_KEY in (TOKEN, SECRET)
        or TEAM_KEY.startswith("local-")
    ):
        raise RuntimeError("Team mode requires TEAM_PROVIDER=postgres and a distinct private TEAM_KEY")
    if PUBLIC or TEAM:
        parsed = urlsplit(next(iter(ORIGINS)))
        # Accessing port validates its syntax and range.
        _ = parsed.port
        if (
            len(ORIGINS) != 1
            or parsed.scheme != "https"
            or not parsed.hostname
            or parsed.username
            or parsed.password
            or parsed.path
            or parsed.query
            or parsed.fragment
            or "*" in parsed.netloc
        ):
            raise RuntimeError("Hosted mode requires exactly one HTTPS ALLOWED_ORIGINS origin")
        if any(len(value) < 32 or value.startswith("local-") for value in (TOKEN, SECRET)) or TOKEN == SECRET:
            raise RuntimeError("Hosted mode requires distinct private EDGE_TOKEN and SESSION_SECRET values")
    elif not all(SOURCE_TOKENS.values()) or len(set(SOURCE_TOKENS.values())) != len(SOURCE_TOKENS):
        raise RuntimeError("Telemetry source credentials must be nonempty and distinct")


validate_settings()
if PUBLIC or TEAM:
    SOURCE_TOKENS = {"deterministic": TOKEN}
signer = URLSafeTimedSerializer(
    SECRET,
    salt="terraintwin-team-v1" if TEAM else "terraintwin-public-v1" if PUBLIC else "terraintwin-session-v1",
)


@dataclass(frozen=True)
class Identity:
    role: str
    workspace: str
    session_id: str | None = None
    subject: str | None = None

    @property
    def actor(self):
        return self.subject or self.role


def session(cookie):
    try:
        values = signer.loads(cookie or "", max_age=1800 if TEAM else 8 * 3600)
        if TEAM:
            role, workspace, sid, actor = values
            if role not in ("operator", "viewer", "reviewer") or not actor:
                raise HTTPException(401, "Invalid team session")
            return Identity(role, workspace, sid, actor)
        role, workspace, sid = values
    except (BadSignature, ValueError):
        raise HTTPException(401, "Demo session required")
    if role not in ("viewer", "operator") or not isinstance(workspace, str):
        raise HTTPException(403, "Invalid session")
    if PUBLIC and (role != "operator" or workspace != "guest-" + str(sid)):
        raise HTTPException(403, "Invalid visitor workspace")
    return Identity(role, workspace, sid)


def valid_for_delivery(db, sid):
    # The command service also checks the live-mode epoch. Membership deletion
    # cascades to the session before a subsequent dispatch can lock its row.
    return not TEAM or bool(
        query(
            db,
            """SELECT 1 FROM browser_session WHERE id=:sid AND role='operator'
               AND expires_at>clock_timestamp() FOR SHARE""",
            sid=sid,
        ).scalar()
    )


def verify_team(db, identity, lock=False):
    if (
        TEAM
        and not query(
            db,
            """SELECT 1 FROM browser_session WHERE id=:sid AND actor=:actor
              AND workspace=:ws AND role=:role AND expires_at>clock_timestamp()"""
            + (" FOR SHARE" if lock else ""),
            sid=identity.session_id,
            actor=identity.actor,
            ws=identity.workspace,
            role=identity.role,
        ).scalar()
    ):
        raise HTTPException(401, "Team session expired or revoked")


def read(request: Request):
    identity = session(request.cookies.get("terrain_session"))
    with engine.connect() as db:
        verify_team(db, identity)
        if (
            not TEAM
            and not query(
                db,
                "SELECT 1 FROM browser_session WHERE id=:sid AND expires_at>now()",
                sid=identity.session_id,
            ).scalar()
        ):
            raise HTTPException(401, "Demo session expired or replaced")
    return identity


def live_session(db, identity):
    verify_team(db, identity, lock=True)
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
        raise HTTPException(401, "Demo session expired or replaced")
    if row["mode"] != "live":
        raise HTTPException(409, "Return to live before editing the mission")
    return row


@contextmanager
def mutation(identity):
    """Serialize each operator write with role replacement and entry to historical mode."""
    with engine.begin() as db:
        if PUBLIC:
            from .guests import charge

            charge(db, identity.session_id)
        live_session(db, identity)
        yield db


def operate(request: Request):
    identity = read(request)
    if identity.role != "operator":
        raise HTTPException(403, "Operator permission required")
    return identity


def review(request: Request):
    if not TEAM:
        return operate(request)
    identity = read(request)
    if identity.role != "reviewer":
        raise HTTPException(403, "Reviewer permission required")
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
