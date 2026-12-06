from .db import engine, query, site
from .plans import create_mission
from .events import new_run
from .media import ensure_bucket


def seed():
    ensure_bucket()
    with engine.begin() as db:
        query(db, "SELECT pg_advisory_xact_lock(164296)")
        if not query(db, "SELECT 1 FROM mission WHERE id='riverside-bridge'").scalar():
            config = create_mission(
                db, "riverside", "Riverside Bridge", site()["route"], "nominal", "riverside-bridge"
            )
            # A reset creates a new recording, including when its cursor matches an old cache.
            new_run(db, config)


if __name__ == "__main__":
    seed()
