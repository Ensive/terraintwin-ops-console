"""PostgreSQL identity provider. Provision from the private administration console only."""

import argparse
import hmac
import os
import secrets

from fastapi import APIRouter, HTTPException, Request, Response
from pydantic import BaseModel, ConfigDict, Field

from . import security
from .db import engine, query, uid, audit

router = APIRouter()


class Workspace(BaseModel):
    model_config = ConfigDict(extra="forbid")
    workspace: str = Field(pattern=r"^team-[a-z0-9][a-z0-9-]{0,47}$")


def digest(token):
    return hmac.digest(security.TEAM_KEY.encode(), token.encode(), "sha256")


def issue(db, name):
    """Rotate a random credential without changing the audit identity or grants."""
    token = secrets.token_urlsafe(32)
    actor = query(
        db,
        """INSERT INTO team_actor(id,name,credential_digest) VALUES(:id,:name,:digest)
           ON CONFLICT(name) DO UPDATE SET credential_digest=excluded.credential_digest RETURNING id""",
        id=uid(),
        name=name,
        digest=digest(token),
    ).scalar_one()
    query(db, "DELETE FROM browser_session WHERE actor=:actor", actor=actor)
    audit(db, "team-admin", actor, "credential.rotate", "sessions revoked")
    return actor, token


def assign(db, name, workspace, role):
    actor = query(db, "SELECT id FROM team_actor WHERE name=:name FOR UPDATE", name=name).scalar_one()
    params = dict(actor=actor, ws=workspace)
    # Deleting the grant also deletes every corresponding browser session. Regranting
    # access cannot reactivate a previously issued cookie, even for the same role.
    query(db, "DELETE FROM team_membership WHERE actor=:actor AND workspace=:ws", **params)
    if role:
        query(db, "INSERT INTO team_membership VALUES(:actor,:ws,:role)", **params, role=role)
    audit(db, "team-admin", actor, "membership.change", f"{workspace} {role or 'revoked'}")


@router.post("/api/team/session")
def sign_in(req: Workspace, request: Request, response: Response):
    if not security.TEAM:
        raise HTTPException(404, "Team sign-in disabled")
    scheme, _, token = request.headers.get("authorization", "").partition(" ")
    if scheme != "Bearer" or len(token) != 43:
        raise HTTPException(401, "Invalid workspace or credential")
    sid = uid()
    with engine.begin() as db:
        grant = (
            query(
                db,
                """SELECT m.actor,m.role FROM team_actor a JOIN team_membership m ON a.id=m.actor
               WHERE m.workspace=:ws AND a.credential_digest=:digest FOR SHARE OF a,m""",
                ws=req.workspace,
                digest=digest(token),
            )
            .mappings()
            .first()
        )
        if not grant:
            raise HTTPException(401, "Invalid workspace or credential")
        query(db, "DELETE FROM browser_session WHERE actor IS NOT NULL AND expires_at<=now()")
        query(
            db,
            """INSERT INTO browser_session(id,actor,workspace,role,expires_at)
               VALUES(:id,:actor,:ws,:role,now()+interval '30 minutes')""",
            id=sid,
            ws=req.workspace,
            **grant,
        )
        audit(db, grant["actor"], req.workspace, "session.start", grant["role"])
    response.set_cookie(
        "terrain_session",
        security.signer.dumps([grant["role"], req.workspace, sid, grant["actor"]]),
        httponly=True,
        secure=True,
        samesite="strict",
        max_age=1800,
    )
    return dict(deployment="team", workspace=req.workspace, **grant)


@router.delete("/api/team/session")
def sign_out(request: Request, response: Response):
    if not security.TEAM:
        raise HTTPException(404, "Team sign-in disabled")
    identity = security.read(request)
    with engine.begin() as db:
        query(db, "DELETE FROM browser_session WHERE id=:sid", sid=identity.session_id)
    response.delete_cookie("terrain_session", secure=True, httponly=True, samesite="strict")
    return {"signed_out": True}


def main():
    if not security.TEAM or os.environ.get("DEMO_MODE") != "team":
        raise SystemExit("Use this command only in the team API container.")
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="action", required=True)
    for action in ("issue", "grant", "revoke"):
        sub = commands.add_parser(action)
        sub.add_argument("name")
        if action != "issue":
            sub.add_argument("workspace")
        if action == "grant":
            sub.add_argument("role", choices=["viewer", "operator", "reviewer"])
    args = parser.parse_args()
    with engine.begin() as db:
        if args.action == "issue":
            actor, token = issue(db, args.name)
        else:
            assign(db, args.name, Workspace(workspace=args.workspace).workspace, getattr(args, "role", None))
    if args.action == "issue":
        print(f"Actor {actor}\nCredential (shown once) {token}")


if __name__ == "__main__":
    main()
