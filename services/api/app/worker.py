import io
import time
from sqlalchemy.exc import OperationalError
from PIL import Image, UnidentifiedImageError
from botocore.exceptions import BotoCoreError, ClientError

from .db import engine, query, rows, log, correlation
from .commands import expire_undelivered
from . import packs, guests, security, worker_health
from .media import BUCKET, MAX_BYTES, storage


def process_job():
    with engine.begin() as db:
        records = rows(
            db,
            "SELECT * FROM media WHERE status='pending' AND next_try<=now() ORDER BY next_try LIMIT 1 FOR UPDATE SKIP LOCKED",
        )
        if not records:
            return False
        rec = records[0]
        correlation.set(rec["trace_id"] or rec["id"])
        start = time.monotonic()
        try:
            if rec["fixture"]:
                data = packs.fixture(db, rec)
                storage().put_object(Bucket=BUCKET, Key=rec["input_key"], Body=data, ContentType="image/jpeg")
            with storage().get_object(Bucket=BUCKET, Key=rec["input_key"])["Body"] as stream:
                raw = stream.read(MAX_BYTES + 1)
            if len(raw) > MAX_BYTES:
                raise ValueError("Object exceeds size limit")
            with Image.open(io.BytesIO(raw)) as image:
                if image.format not in ("JPEG", "PNG") or image.width * image.height > 12_000_000:
                    raise ValueError("Unsupported image format or dimensions")
                width, height = image.size
                mime = Image.MIME[image.format]
                image.load()
                thumb = image.convert("RGB")
                thumb.thumbnail((480, 360))
                output = io.BytesIO()
                thumb.save(output, "JPEG", quality=84)
            key = rec["input_key"] + ".thumb.jpg"
            storage().put_object(Bucket=BUCKET, Key=key, Body=output.getvalue(), ContentType="image/jpeg")
            if storage().head_object(Bucket=BUCKET, Key=key)["ContentLength"] != output.tell():
                raise ValueError("Thumbnail object verification failed")
            query(
                db,
                "UPDATE media SET status='ready',width=:w,height=:h,content_type=:mime,error=NULL,attempts=attempts+1 WHERE id=:mid",
                mid=rec["id"],
                w=width,
                h=height,
                mime=mime,
            )
            log(
                "media.ready",
                elapsed_ms=round((time.monotonic() - start) * 1000),
                finding=rec["finding_id"],
                media_id=rec["id"],
            )
        except (
            BotoCoreError,
            ClientError,
            OSError,
            ValueError,
            UnidentifiedImageError,
            Image.DecompressionBombError,
        ) as error:
            retry = isinstance(error, (BotoCoreError, ClientError)) and rec["attempts"] < 4
            query(
                db,
                "UPDATE media SET status=:status,error=:err,attempts=attempts+1,next_try=now()+ interval '2 seconds' WHERE id=:mid",
                status="pending" if retry else "failed",
                err=type(error).__name__,
                mid=rec["id"],
            )
            log("media.error", error=type(error).__name__, retry=retry)
    return True


if __name__ == "__main__":
    next_expiry_check = 0.0
    next_guest_cleanup = 0.0
    while True:
        try:
            if time.monotonic() >= next_expiry_check:
                with engine.begin() as db:
                    expire_undelivered(db)
                next_expiry_check = time.monotonic() + 1
            if security.PUBLIC and time.monotonic() >= next_guest_cleanup:
                next_guest_cleanup = time.monotonic() + 10
                try:
                    with engine.begin() as db:
                        guests.retire_expired(db)
                except (BotoCoreError, ClientError) as error:
                    log("guest.retirement_retry", error=type(error).__name__)
            processed = process_job()
            worker_health.progress()
            if not processed:
                time.sleep(0.5)
        except OperationalError as error:
            log("media.database_unavailable", error=type(error).__name__)
            time.sleep(1)
