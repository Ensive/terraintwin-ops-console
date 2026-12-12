import hashlib
import os
from functools import lru_cache

import boto3
from botocore.config import Config
from botocore.exceptions import ClientError
from fastapi import HTTPException

from . import security
from .db import one, rows, uid, audit, correlation, query

BUCKET = os.environ.get("S3_BUCKET", "terraintwin")
MAX_BYTES = 5 * 1024 * 1024


@lru_cache
def storage():
    return boto3.client(
        "s3",
        endpoint_url=os.environ.get("S3_ENDPOINT", "http://localhost:9000"),
        aws_access_key_id=os.environ.get("S3_ACCESS_KEY", "terrain-local"),
        aws_secret_access_key=os.environ.get("S3_SECRET_KEY", "terrain-local-secret"),
        region_name="us-east-1",
        config=Config(
            signature_version="s3v4",
            connect_timeout=3,
            read_timeout=5,
            retries={"max_attempts": 2},
            s3={"addressing_style": "path"},
        ),
    )


def ensure_bucket():
    try:
        storage().head_bucket(Bucket=BUCKET)
    except ClientError as error:
        if error.response["ResponseMetadata"]["HTTPStatusCode"] != 404:
            raise
        storage().create_bucket(Bucket=BUCKET)


def links(row):
    return dict(
        id=row["id"],
        status=row["status"],
        error=row.get("error"),
        url=f"/api/media/{row['id']}/content",
        provenance="Bundled synthetic fixture" if row.get("fixture") else "Operator attachment",
        thumbnail_url=f"/api/media/{row['id']}/thumbnail",
        width=row.get("width"),
        height=row.get("height"),
    )


def findings(db, rid, revision=None):
    result = rows(
        db,
        """SELECT f.id,f.title,f.description,f.asset_id,f.sim_time_ms,f.status,
            e.body->>'captured_at' captured_at,e.source_id,e.source_epoch,e.received_at,
            jsonb_build_array(ST_X(f.location),ST_Y(f.location)) position
            FROM finding f JOIN event e ON e.event_id=f.id WHERE f.run_id=:rid AND e.cursor<=:high ORDER BY f.sim_time_ms,f.id""",
        rid=rid,
        high=revision if revision is not None else 2**63 - 1,
    )
    for record in result:
        record.update(
            provenance={
                "ros2": "ROS 2 source observation",
                "gazebo": "Gazebo observation received through ROS 2",
            }.get(record["source_id"], "Synthetic simulator observation"),
            media=[
                links(m)
                for m in rows(db, "SELECT * FROM media WHERE finding_id=:fid ORDER BY id", fid=record["id"])
            ],
        )
    return result


def scoped_finding(db, fid, ws):
    return one(
        db,
        """SELECT f.* FROM finding f JOIN run r ON r.id=f.run_id JOIN mission m ON m.id=r.mission_id
          WHERE f.id=:fid AND m.workspace=:ws FOR UPDATE OF f""",
        fid=fid,
        ws=ws,
    )


def upload(db, fid, ident, file, idem):
    finding = scoped_finding(db, fid, ident.workspace)
    if not idem or len(idem) > 128:
        raise HTTPException(422, "Provide a stable Idempotency-Key up to 128 characters")
    data = file.file.read(MAX_BYTES + 1)
    if len(data) > MAX_BYTES:
        raise HTTPException(413, "Maximum upload size is 5 MiB")
    mime = file.content_type
    if not (
        (mime == "image/jpeg" and data.startswith(b"\xff\xd8\xff"))
        or (mime == "image/png" and data.startswith(b"\x89PNG\r\n\x1a\n"))
    ):
        raise HTTPException(415, "Expected a JPEG or PNG with matching file signature")
    digest = hashlib.sha256(data).hexdigest()
    existing = rows(db, "SELECT * FROM media WHERE finding_id=:fid AND idem=:idem", fid=fid, idem=idem)
    if existing:
        if existing[0]["digest"] != digest:
            raise HTTPException(409, "Upload key conflicts with an earlier file")
        return links(existing[0])
    if security.PUBLIC:
        from .guests import MAX_UPLOADS

        attached = query(
            db,
            """SELECT count(*) FROM media a JOIN finding f ON f.id=a.finding_id
            JOIN run r ON r.id=f.run_id JOIN mission m ON m.id=r.mission_id
            WHERE m.workspace=:ws AND a.fixture IS NULL""",
            ws=ident.workspace,
        ).scalar_one()
        if attached >= MAX_UPLOADS:
            raise HTTPException(429, "Private workspace upload limit reached")
    media_id = uid()
    # Deterministic scoped object key makes retry after an interrupted DB commit overwrite the same bytes.
    key = f"{finding['run_id']}/{fid}/{digest}/source"
    storage().put_object(Bucket=BUCKET, Key=key, Body=data, ContentType=mime)
    if storage().head_object(Bucket=BUCKET, Key=key)["ContentLength"] != len(data):
        raise HTTPException(502, "Object storage did not confirm the original file")
    record = one(
        db,
        """INSERT INTO media(id,finding_id,input_key,digest,idem,content_type,trace_id)
        VALUES(:mid,:fid,:key,:digest,:idem,:mime,:trace) RETURNING *""",
        mid=media_id,
        fid=fid,
        key=key,
        digest=digest,
        idem=idem,
        mime=mime,
        trace=correlation.get(),
    )
    audit(db, ident.actor, fid, "media.upload", media_id)
    return links(record)


def content(db, mid, ws, thumbnail):
    record = one(
        db,
        """SELECT a.* FROM media a JOIN finding f ON f.id=a.finding_id JOIN run r ON r.id=f.run_id
          JOIN mission m ON m.id=r.mission_id WHERE a.id=:mid AND m.workspace=:ws""",
        mid=mid,
        ws=ws,
    )
    if record["status"] != "ready":
        raise HTTPException(409, "Media is " + record["status"])
    obj = storage().get_object(Bucket=BUCKET, Key=record["input_key"] + (".thumb.jpg" if thumbnail else ""))
    with obj["Body"] as stream:
        return stream.read(), "image/jpeg" if thumbnail else record["content_type"]
