# Release evidence

## Candidate on schema 0008

Consult the [current acceptance and measurements](delivery.md) for tested commits, limits and release state. TT-05 and TT-09 now have a [real offline click, delayed snapshot and lost response test](../apps/operator-ui/tests/control.spec.ts), [durable checkpoint rejection and restart tests](../services/simulator-edge/tests/test_edge.py) and [independent device, stream and loss drills](../apps/operator-ui/tests/degradation-drill.mjs). See [operator instructions](operator-drills.md), [terrain provenance](site-packs.md) and [pilot gates](recovery.md).

## Historical evidence

This page preserves the original implementation matrix and measured runs. A subsequent three-reviewer assessment reproduced failures in command handling and historical display, and identified gaps in readiness and performance evidence. Core and expanded acceptance remain open. [Current requirement dispositions and reproduction details](independent-review.md)

| Requirement | Original test verdict | Implementation | Evidence from the implementation pass |
|---|---|---|---|
| TT-01 · Mission plans | verified | [PostGIS revision logic](../services/api/app/plans.py), [planner](../apps/operator-ui/src/features/PlanEditor.tsx) | [Geometry, frozen configuration and concurrent edits](evidence/api-verification.md), [save-to-export journey](../apps/operator-ui/tests/journey.spec.ts) |
| TT-02 · Local 2D terrain | verified | [Leaflet layers and selections](../apps/operator-ui/src/views/TerrainMap.tsx), [site fixtures](../apps/operator-ui/public/site) | [Production screenshot](evidence/overview.png), [geometry tests](../apps/operator-ui/src/geo.test.ts) |
| TT-03 · Integrated 3D | verified | [Terrain scene](../apps/operator-ui/src/views/TerrainScene.tsx), [coordinate boundary](../apps/operator-ui/src/geo.ts) | [Metric picking test](../apps/operator-ui/tests/spatial.spec.ts), [view lifecycle](evidence/resource-lifecycle.md) |
| TT-04 · Deterministic simulation | verified | [Fixed-step simulation](../services/simulator-edge/simulation.py) | [Edge tests](../services/simulator-edge/tests/test_edge.py), [real nominal workload](evidence/edge-nominal.json) |
| TT-05 · Control authority | verified | [Command and receipt handling](../services/api/app/commands.py), [edge checkpoints](../services/simulator-edge/spool.py) | [Version, expiry, retry, lost-ACK and terminal cases](evidence/api-verification.md) |
| TT-06 · Durable events and stream | verified | [Transactional cursors](../services/api/app/events.py), [WebSocket and recovery](../services/api/app/main.py) | [Concurrent writers and reconnect](../services/api/tests/test_integration.py), [durability hashes](evidence/restart.json) |
| TT-07 · Worker and rendering | verified | [Worker](../apps/operator-ui/src/data/telemetry.worker.ts), [bounded index](../apps/operator-ui/src/data/model.ts) | [Headed timing](evidence/render-release.json), [timed workloads](evidence/processing.json), [resource investigation](evidence/resource-lifecycle.md) |
| TT-08 · Replay and caching | verified | [Replay controller](../apps/operator-ui/src/features/Playback.tsx), [IndexedDB segments](../apps/operator-ui/src/data/cache.ts) | [Speed, refresh and offline equivalence](../apps/operator-ui/tests/offline.spec.ts), [100k-record seek](evidence/seek.json) |
| TT-09 · Degraded quality | verified | [Observation model](../services/simulator-edge/simulation.py), [operator status](../apps/operator-ui/src/components/Status.tsx) | [Independent GNSS and link drill](evidence/edge-drill.json), [age and ordering checks](../apps/operator-ui/src/data/model.test.ts) |
| TT-10 · Durable edge | verified | [SQLite outbox](../services/simulator-edge/spool.py) | [Overflow, restart and reconciliation](evidence/edge-drill.json), [nominal drain](evidence/edge-nominal.json) |
| TT-11 · Inspection media | verified | [Storage and ownership](../services/api/app/media.py), [processing worker](../services/api/app/worker.py) | [Job restart and invalid files](evidence/api-verification.md), [actual browser upload](../apps/operator-ui/tests/journey.spec.ts) |
| TT-12 · Diagnostics | verified | [Local OTel sink](../services/api/app/telemetry.py), [diagnostics workspace](../apps/operator-ui/src/features/Diagnostics.tsx) | [Ingest and trace integration](../services/api/tests/test_integration.py), [live diagnostics](evidence/diagnostics.png) |
| TT-13 · Responsive accessible UI | verified | [Consequential Storybook states](../apps/operator-ui/src/components/Status.stories.tsx) | [Seven rendered stories](evidence/storybook-render.json), [keyboard, layout and fallback](evidence/ui-verification.md) |
| TT-14 · Persistence and permissions | verified | [Schema migrations](../services/api/migrations/versions), [demo identities](../services/api/app/security.py) | [Negative access and replay tests](evidence/api-verification.md) |
| TT-15 · Reproducible verification | verified | [Compose](../compose.yaml), [verification runner](../scripts/verify.sh), [CI](../.github/workflows/verify.yml) | [Clean acceptance](evidence/core-acceptance.md), [retained-data restart](evidence/restart.json), [isolated reset](evidence/reset.json) |
| TT-16 · Reviewer handoff | verified | [README](../README.md), [architecture and ADRs](architecture.md), [operations](operations.md), [case study](case-study.md) | [Five-minute video](evidence/walkthrough.webm), [capture manifest](evidence/walkthrough.json), [timed script](walkthrough.md) |
| EXT-ROS | verified | [Jazzy publishers and subscriber](../integrations/ros2) | Persisted clock epochs and Chrome split replay. [Capture](evidence/ros2-capture.json) · [Browser](evidence/ros2-replay.png) |
| EXT-GZ | verified | [Harmonic world and ROS bridge](../integrations/gazebo) | Application recording, restart and replay. [World and topic probe](../integrations/gazebo/README.md) · [Capture](evidence/gazebo-capture.json) · [Browser](evidence/gazebo-replay.png) |

## Original verification run

The final clean-start run migrated an empty database to 0004 and passed **54 tests** across 23 API/contract tests, 11 simulator-edge tests, 5 ROS normalization tests, 11 frontend tests and 4 real Chrome journeys. The two optional robotics profiles passed separate local checks. The normal CI job uses the clean-start command. Actual DDS/Gazebo smoke tests and the long browser benchmarks run separately. [Final command, environment and counts](evidence/core-acceptance.md)

The ROS 2 recording persisted 230 canonical records (204 poses). The Gazebo recording persisted 375 (342 poses). Both froze the remote snapshot during an injected asset-link outage and continued a single run-relative clock across a real container restart. Independent subscribers compared received ENU positions with the application's geographic recordings. The nearest positions matched within 0.0005 m on these synthetic fixtures. After reloading, reselecting the UGV at the same timestamp reproduced the telemetry values and map position in Chrome. [Middleware execution](../integrations/ros2/README.md) · [Headless world execution](../integrations/gazebo/README.md) · [Replication commands](robotics.md)

These original runs cover the local portfolio scope. The later DigitalOcean deployment added public HTTPS and anonymous visitor isolation. Real navigation, flight safety, calibrated radio behavior and multi-replica delivery remain outside the verified scope. [Public deployment and executed checks](digitalocean.md)

## Core acceptance

On December 6, 2026 the consolidated clean-start `make verify` passed 20 API/contract tests, 11 simulator-edge tests, 11 frontend tests, application and Storybook production builds, lint/type checks and all four real Chrome journeys (36.3 seconds). The suite created and then removed its own PostgreSQL, S3 and SQLite volumes. A separate production-stack run passed the same four journeys in 35.9 seconds. One earlier test expected an obsolete image description. The corrected test finds the image by its specific attachment label and verifies that the stored thumbnail actually decodes. [Media and authorization](evidence/api-verification.md) · [Restart proof](evidence/restart.json) · [UI checks](evidence/ui-verification.md)

## Test boundaries

- `make verify` builds an isolated, newly seeded stack. pytest uses an additional disposable PostgreSQL schema. The upload/thumbnail path calls real S3 APIs. UI tests use the same-origin proxy and real simulator. Negative tests cover invalid geometry, out-of-scope reads/mutations, stale sessions and malformed events.
- The edge fixture suite exercises nonzero-clock restart, concurrent generation/acknowledgement, explicit loss accounting, hold time advancement, independent faults, and durable control receipts. The actual container drill records generated, committed, duplicate and lost events separately. See [final drill](evidence/edge-drill.json) and [initial drill](evidence/edge-drill-initial.json).
- Vitest exercises cross-renderer coordinates, invalid/missing events, bounded storage, stable seek ordering and accessible consequential states. Playwright covers route revision, start, pose, selection, stored images, review, abort, refresh, replay and export. The offline test disables browser networking after downloading a recording.
- Readiness checks use the real schema version, seeded mission, PostGIS and bucket. Failure tests are independent from planned deployment instructions. CI configuration is supplied locally. An external GitHub Actions run requires publication.

## Performance protocol

Run `make benchmark` from the root with Chrome installed. The isolated production-bundled processor receives 100 ms batches on the same local schedule in both modes. Normal is 2 assets × 20 poses/s × 30 s. Sustained is 10 × 10/s × 600 s. Burst is 100 × 20/s × 60 s. The processing timer includes worker message round-trip when present. Its result excludes map, GPU, persistence and simulator timing. The warm-seek test makes 200 indexed seeks in a 100,000-event recording. Rendering tests exercise the real production console separately.

Run `cd apps/operator-ui && node tests/render-profile.mjs --headed` against the local demo. The harness waits for durable start and live telemetry, warms each view, then selects the other asset 32 times per mode. The headed harness waits for the selected element to expose its new accessible state, then samples the next animation frame. The earlier headless harness sampled after two frames and checked the selection. Receive timing starts on WebSocket delivery in the worker and ends on the first frame callback after React layout commit. These are local visible-state proxies. No cross-host timestamp subtraction enters latency results. Each scene-cycle measurement waits for teardown and invokes browser GC. The Chrome trace can be imported in DevTools Performance.

| Metric | Normal target | Evidence |
|---|---|---|
| Selection p95 | ≤100 ms | view-specific distributions in render JSON |
| Receive to frame p95 | ≤250 ms | worker-to-React timing |
| Frame interval p95 | ≤33.3 ms | requestAnimationFrame while interacting |
| Warm seek | ≤1000 ms | deterministic fixed-revision domain reconstruction |
| Stability | bounded queues and stable retained resources | ring lengths, edge receipts/loss, repeated view cycles, renderer memory counters |

The first headless production pass used Apple M1 Pro, 16 GiB RAM and Chrome 158.0.8127.108, 1440 × 960 at DPR 1. Split mode recorded 448 frame intervals (p95 16.8 ms), 32 selections (p95 33.5 ms) and 82 receive-to-frame samples (p95 76.3 ms). See [full results](evidence/render-headless.json) and [compressed Chrome trace](evidence/render-headless.json.gz). These figures describe that run. Other work was active on the host.

The final headed production run used the same host, browser and viewport. Each mode used 32 selection changes, 75 receive-to-visible samples and at least 961 frame samples. Chrome recorded zero long tasks or uncaught page errors during these tests. The earlier headed run is retained for comparison. [Final measurements](evidence/render-release.json) · [Final Chrome trace](evidence/render-release.json.gz) · [Earlier run](evidence/render-headed.json)

| Headed production p95, milliseconds | 2D | 3D | Split | Budget |
|---|---:|---:|---:|---:|
| Selection to visible state | 13.9 | 13.8 | 14.5 | 100 |
| Worker receive to visible state | 83.1 | 82.6 | 82.9 | 250 |
| Active frame interval | 7.7 | 7.7 | 7.7 | 33.3 |

The separate development StrictMode run recorded 116 React commits during 20 split-view selections, with 11.9 ms p95 actual render duration. [React Profiler samples](evidence/react-profiler.json)

| Isolated processing workload | Received per mode | Poses retained | Worker round trip p95 | Main-thread processing p95 |
|---|---:|---:|---:|---:|
| 2 × 20/s, 30 seconds | 1,200 | 240 | 1.3 ms | 0.4 ms |
| 10 × 10/s, ten minutes | 60,000 | 1,200 | 2.4 ms | 1.1 ms |
| 100 × 20/s, one minute | 120,000 | 12,000 | 6.5 ms | 3.5 ms |

The worker added measurable copying and scheduling cost while moving validation and indexing off the UI thread. Frame interval p95 was 16.7–16.8 ms in these headless processing-only trials. Across 200 warm in-memory seeks into 100,000 events, domain reconstruction took 0.2 ms p95. This measurement excludes initial download, index creation and drawing. [Load measurements](evidence/processing.json) · [Seek evidence](evidence/seek.json)

A separate live nominal drill ran both real simulator feeds at 20 Hz and committed all 1,356 generated records. The edge process restart and overflow drill committed 582 unique records, deduplicated 30 deliveries and declared one permanent gap of 232 records. The final queue held zero records. [Nominal run](evidence/edge-nominal.json) · [Failure drill](evidence/edge-drill.json)

Heap snapshots exposed a 450,080-byte terrain allocation retained per 3D unload. Disposing OrbitControls before DOM removal eliminated the accumulating document listener. Across 32 headed production cycles the corrected build held 795 DOM nodes, 259 JS listeners and zero live retired WebGL contexts after each unload. All loaded scenes used 14 geometries and one texture. Terrain backing storage varied by 15 bytes. JS heap rose as V8 compiled code. Full heap categories and the bounded remaining CPU-side terrain set are documented in the [resource investigation](evidence/resource-lifecycle.md).

A real WebGL probe issued eight updates to the UAV alone, eight to the UGV alone and eight equal structured clones. Each changing series produced exactly eight asset-mesh renders. The terrain, route, static finding, controls and measurements rendered zero times during those updates. Equal clones triggered zero mesh renders and preserved pixels. The optimized production build held 783 DOM nodes, 259 listeners and 1,934,571 bytes of backing storage at every unload across another 12 cycles. [Component-level execution counts](evidence/scene-selectivity.json) · [Final resource check](evidence/resource-cycles-selective.json)

The database ingest comparison used 20 measured 32-event batches per implementation after five warmups. Median transaction time was 221.5 ms for individual inserts and 64.7 ms with the set-based path; p95 was 485.7 and 243.6 ms respectively. Background host load varied. Both paths preserved the same durable identity and cursor rules. See [individual readings](evidence/ingest-paired.json).
