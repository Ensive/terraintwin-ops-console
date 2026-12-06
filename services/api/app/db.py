import json
import os
from contextvars import ContextVar
from datetime import datetime, timezone
from functools import lru_cache
from pathlib import Path
from uuid import uuid4

from fastapi import HTTPException
from sqlalchemy import create_engine, text

engine = create_engine(
    os.environ.get("DATABASE_URL", "postgresql+psycopg://terrain:terrain@localhost:5432/terrain"),
    pool_pre_ping=True,
    pool_size=8,
    max_overflow=4,
)
correlation = ContextVar("correlation", default="system")


def query(db, sql, **params):
    return db.execute(text(sql), params)


def rows(db, sql, **params):
    return [dict(row) for row in query(db, sql, **params).mappings()]


def one(db, sql, **params):
    found = rows(db, sql, **params)
    if not found:
        raise HTTPException(404, "Resource unavailable in this workspace")
    return found[0]


def uid():
    return str(uuid4())


def now():
    return datetime.now(timezone.utc)


def encode(value):
    return json.dumps(value, allow_nan=False)


def log(action, **fields):
    print(
        encode(dict(at=now().isoformat(), action=action, correlation_id=correlation.get(), **fields)),
        flush=True,
    )


def audit(db, actor, target, action, result):
    query(
        db,
        "INSERT INTO audit(actor,target,action,result,correlation_id) VALUES (:actor,:target,:action,:result,:cid)",
        actor=actor,
        target=target,
        action=action,
        result=result,
        cid=correlation.get(),
    )


SITE_DIR = Path(
    os.environ.get(
        "SITE_DIR",
        Path(__file__).resolve().parents[3] / "apps/operator-ui/public/site"
        if len(Path(__file__).resolve().parents) > 3
        else "/site",
    )
)


@lru_cache
def site():
    return json.loads((SITE_DIR / "site.json").read_text())
