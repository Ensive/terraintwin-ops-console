# API persistence and transport validation

The backend suite runs through FastAPI's HTTP and WebSocket entry points. Tests create a temporary PostgreSQL schema, apply every Alembic migration, exercise real PostGIS and SeaweedFS S3, and delete their scoped rows and objects. The integration environment used CPython 3.12.7, SQLAlchemy 2.0.43 and psycopg 3.2.10 on an Apple Silicon Mac with PostGIS in an emulated linux/amd64 container. The API targets a single replica. The command receipt protocol assumes one durable edge executor per run.

| Requirement | Exercised boundary | Test or artifact |
|---|---|---|
| TT-01, TT-02, TT-14 | Frozen revisions, boundary-inclusive line geometry, invalid geometry and metric length | test_postgis_boundary_and_frozen_run |
| TT-05 | Invalid state, expected version, command expiry, stable retries, conflicting reuse, dropped delivery and duplicate edge receipts | test_lost_ack_and_link_lifecycle |
| TT-05, TT-08 | Entering replay invalidates a queued command; stale epoch also fails after returning live | test_mode_switch_invalidates_queued_control |
| TT-05, TT-09 | Partition after delivery, delayed expiry reconciliation and unchanged confirmed state | test_issued_outcome_unknown_during_partition |
| TT-06, TT-08, TT-10 | Reordered batches, new epoch at nonzero simulation time, old-revision history, committed gaps, bounded catch-up and explicit resync | test_restart_duplicate_gap_and_stream |
| TT-06, TT-12 | Four concurrent producers, contiguous committed cursors and parent/child OpenTelemetry spans | test_concurrent_ingestion_commits_contiguous_cursors |
| TT-06, TT-10 | Set-based write with duplicate IDs inside and across batches; conflicting source identity rolls back the full batch | test_set_based_ingest_duplicate_and_atomic_conflict |
| TT-11, TT-14 | Real S3 upload and thumbnail, malformed image, duplicate upload and finding review, viewer and foreign-workspace denials including media and WebSocket | test_storage_job_review_and_scope_boundaries |
| TT-06 | Published runtime schema matches Python validators; malformed payloads and clocks reject | test_contract.py |

### Commit-path experiment

Run `python -m experiments.ingest` inside services/api with DATABASE_URL pointing to the migrated seeded database. The tool opens a transaction, creates two temporary runs, alternates batch order on successive samples, and rolls everything back. Each path gets five warmup batches and twenty measured batches of 32 prevalidated pose records. The monotonic timer covers inserts and cursor update; transaction commit, network HTTP transport, validation, and UI rendering are outside its scope.

On the shared reference host with concurrent acceptance work, median write time was 221.48 ms using individual inserts and 64.72 ms using the set-based path. The corresponding nearest-rank p95 values were 485.67 ms and 243.64 ms. This result is workload- and host-specific. It measures neither device response time nor browser latency. Earlier unpaired measurements with different host load even reversed the apparent ranking. [All paired samples](ingest-paired.json)

Use `RUN_INTEGRATION=1 .venv/bin/pytest -q --tb=short` in services/api with the same DATABASE_URL, S3_ENDPOINT, S3_ACCESS_KEY, S3_SECRET_KEY and S3_BUCKET used by the local stack. The suite also runs in `make verify`.

Final native integration execution on December 6, 2026 completed with **15 passed in 30.29 s**. The sole warning identified a deprecated AnyIO test-client alias in Starlette. The worker restart test held a PostgreSQL update barrier after thumbnail storage, sent SIGKILL to the test-owned Python worker, verified a pending job, then launched a fresh worker and fetched the single ready thumbnail over the API. The command lifecycle test checks that edge checkpoint time becomes the transition's recorded simulation time.

After metadata refinements, the same 15 tests passed in 44.88 s. A subsequent snapshot regression added a finding, 90 diagnostic reports and one later-arriving older report. The query retained the finding alongside the 40 newest reports in event-time order. `pytest -q --tb=line -k noisy` passed in 2.74 s (15 deselected).

## Final access and replay audit

The final Python 3.12.7 container suite completed **20 tests in 10.37 s** against PostgreSQL/PostGIS and S3. Ruff checked the app, tests and migrations. The Starlette test client emitted one AnyIO deprecation warning.

- `test_read_only_replay_blocks_all_operator_writes` exercised mission creation, plan revision, run creation, command submission, scenario changes, finding review and media upload. The server checked live mode inside each write transaction. Replay returned HTTP 409, viewer calls returned HTTP 403, and snapshots and exports remained readable.
- `test_session_replacement_revokes_reads_pending_commands_and_socket` switched an operator to viewer after submitting an undelivered command. The simulator rejected that command on its next control poll. A previously authorized socket closed with code 1008, and the previous cookie received HTTP 401 on new requests. A receipt can still confirm a delivery that had already executed before a role change.
- `test_history_reads_are_side_effect_free_during_expiry` verified that reading history preserves its cursor. The background worker persisted the expired outcome while the simulator was offline.
- `test_browser_and_edge_credentials_have_separate_scope` exercised missing and untrusted WebSocket origins, browser session attempts to call edge operations, and edge credentials supplied to browser endpoints. Foreign-workspace findings, media and stream denials are also covered by `test_storage_job_review_and_scope_boundaries`.

This run used the active local Compose stack, an isolated database schema and a disposable API container. From the repository root:

```bash
docker compose -p terraintwin -f compose.yaml run --rm --no-deps -T \
  -v "$PWD/services/api/app:/srv/app:ro" \
  -v "$PWD/services/api/tests:/srv/tests:ro" \
  -e RUN_INTEGRATION=1 api sh -ec 'uv sync --frozen && pytest -q --tb=line'
```

## External recording contract

Migration 0004 adds a partial unique index on the immutable run source mode. PostgreSQL permits one open ROS 2 recording and one open Gazebo recording across missions. Existing deterministic runs retain their behavior. A live operator can open an observer recording, inject its quality flags, or finish it. Each recording start and finish produces an audit entry and canonical mission transition. Closing the recording ends observation admission at its committed high watermark. Previously committed duplicates still receive exact acknowledgements. Restore and drain a disconnected adapter before finishing when the recording needs its full history.

The API requires distinct credentials for the deterministic edge, ROS 2 source and Gazebo source. A source may discover and upload to its own mode. Only the deterministic edge has command-poll and receipt access. Missing odometry battery measurements retain a JSON null through validation, storage and replay. Export provenance identifies the frozen source mode.

`test_external_capture_is_recording_only` exercised both ROS 2 and Gazebo API contracts with generated canonical inputs. `test_external_mode_uniqueness_across_missions_and_concurrent_creators` raced two requests against real PostGIS. The full backend suite passed **23 tests in 11.26 s**, including all previous core checks. Actual ROS and Gazebo communication require separate profile smoke tests.

The isolated test command above also mounted `$PWD/services/api/migrations:/srv/migrations:ro` and `$PWD/services/api/contracts:/srv/contracts:ro` to verify the new migration and generated schema before image rollout. The matched image includes both paths for normal `make verify` runs.
