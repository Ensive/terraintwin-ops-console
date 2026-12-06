"""Measure the persistence hot path against real PostGIS; roll back the temporary run."""

import argparse
import json
import platform
import statistics
import time

from app import events
from app.contracts import event_adapter
from app.db import engine, uid, now
from app.plans import mission


def measure(modes):
    with engine.connect() as db:
        txn = db.begin()
        try:
            config = mission(db, "riverside", "riverside-bridge")
            runs = {mode: events.new_run(db, config) for mode in modes}
            position = config["route"][0]
            samples = {mode: [] for mode in modes}
            for sample in range(25):
                order = modes if sample % 2 else modes[::-1]
                for mode in order:
                    run = runs[mode]
                    batch = []
                    for idx in range(32):
                        n = sample * 32 + idx
                        event = dict(
                            schema_version=1,
                            event_id=uid(),
                            mission_id=config["id"],
                            run_id=run["id"],
                            source_id="experiment",
                            source_epoch="benchmark",
                            source_sequence=n,
                            sim_time_ms=n * 25,
                            captured_at=now(),
                            type="pose",
                            asset_id=["uav-01", "ugv-01"][n % 2],
                            payload=dict(
                                position=position,
                                agl_m=5,
                                origin_height_m=7,
                                heading_deg=10,
                                battery_pct=93,
                                uncertainty_m=2,
                                position_source="gnss",
                                measurement_time_ms=n * 25,
                                speed_mps=7,
                            ),
                        )
                        batch.append(event_adapter.validate_python(event).model_dump(mode="json"))
                    start = time.perf_counter()
                    if mode == "recordset":
                        events.append_batch(db, run, batch)
                    else:
                        for event in batch:
                            events.append(db, run, event)
                    events.flush(db, run)
                    if sample >= 5:
                        samples[mode].append(round((time.perf_counter() - start) * 1000, 3))
            return dict(
                warmup=5,
                measured_batches=20,
                events_per_batch=32,
                results={
                    key: dict(
                        durations_ms=values, median_ms=statistics.median(values), p95_ms=sorted(values)[18]
                    )
                    for key, values in samples.items()
                },
                host=platform.platform(),
                python=platform.python_version(),
            )
        finally:
            txn.rollback()


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--path", choices=["recordset", "single-record"])
    path = parser.parse_args().path
    print(json.dumps(measure([path] if path else ["single-record", "recordset"]), indent=2))
