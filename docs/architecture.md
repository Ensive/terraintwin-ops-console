# System design

```mermaid
flowchart LR
  Browser -->|same-origin HTTP| Proxy
  Worker[Browser worker] <-->|one WebSocket| Proxy
  Proxy --> API[FastAPI authority]
  API --> PG[(PostgreSQL / PostGIS)]
  Edge[Simulator + SQLite outbox] -->|control poll and exact-record batches| API
  Jobs[Media worker] --> PG
  Jobs --> S3[(SeaweedFS S3)]
  API --> S3
  Worker --> Cache[(IndexedDB)]
  Worker -->|bounded display frames| Browser
```

**Authority and state.** The immutable configuration on a run fixes plan, route, terrain, parameters and scenario. Plan edits create revisions under a database row lock. React Query fetches entities and mutation outcomes. Zustand owns the mission, selection and workspace. Worker memory owns the pose window, recent activity and replay indexes. React subscribes to display frames via useSyncExternalStore. Multiple API replicas and command arbitration across multiple edge controllers have not been qualified.

**Coordinates.** API and GeoJSON use WGS84 longitude then latitude. The geographic origin is the centre of the fictional site. The fixture uses a local tangent-plane approximation with radius 6378137 m, east proportional to longitude times cosine of origin latitude. Three maps east, north, up to x, −z, y. Forward is local north (−Z) and heading increases clockwise. Ground-relative height plus barycentrically interpolated surface elevation on the same triangles used by Three.js gives height relative to the terrain origin. A local projection tolerance of 1 mm applies to fixture transform round trips. PostGIS uses SRID 4326 and geography for route length. ST_Covers permits travel along the geofence boundary.

**Delivery.** Each accepted batch locks its run through commit. The next run-local cursor is allocated transactionally. Exact event IDs are acknowledged after commit. A connection reads ascending committed pages from its cursor, using the same read path during catch-up and subsequent updates. A client more than 8192 records behind receives an explicit resync. A socket write exceeding three seconds ends the connection. The server and worker bound batch sizes. The normal worker display period is 80 ms, with a single outstanding normal frame awaiting main-thread acknowledgement.

**Time and reconstruction.** sim_time_ms is the simulator's run-relative clock. A SQLite transaction commits local simulation progress and queue writes together. Captured and received UTC times identify when a sample was generated and ingested. A browser monotonic clock advances local age between batches. For this single-host demo the age calculation uses a common host wall-clock origin. Replay reads a fixed cursor revision and orders by simulation time and then cursor. Per-asset time indexes make seeks binary searches. Each seek reconstructs poses, quality, altitude history and recent events at the same clock. A newer ingestion cursor invalidates old caches on online replay entry. IndexedDB commits complete sets of 500-event segments together with their coverage manifest. A 64 MiB serialized-data budget evicts older recordings. Live windows retain 120 samples per asset and 40 operational activity records plus 40 diagnostics. A recording exceeding 200,000 events is rejected with a visible error.

**Commands and outages.** Start, hold, resume, return home and abort carry expiry, expected control version and actor-scoped idempotency. An accepted command waits for edge control polling. The API revalidates before issuing a transition proposal. The edge atomically checkpoints its applied version and receipt in SQLite. The API commits the confirmed transition and application event on receipt. Outstanding deliveries stay unconfirmed across outages. Session epochs invalidate commands from an earlier live/replay mode. Local GNSS faults freeze reported fixes while model motion continues. Link injection cuts telemetry upload and remote execution. During that interval the API's queue information stays last-known. Restore drains SQLite batches and reconciles exact duplicates. The replay shows eventual event-time history after backfill. The CLI debug channel explicitly exposes hidden simulator state.

**Media.** Findings are inserted in the observation transaction. Fixture observations enqueue image jobs. User image attachments pass size, ownership and media checks. S3 owns the bytes and PostgreSQL owns job status and attachment identity. The processing worker generates thumbnails and updates job status. Review state is current editorial metadata across replay views.

The local S3 implementation is SeaweedFS 3.85. The attempted MinIO image registries denied access during setup. SeaweedFS was available by pinned digest and passed the actual S3 upload, read, thumbnail and process-recovery checks. Its administration ports stay on the private Compose network.

## Decisions and tradeoffs

1. **Entity and telemetry ownership.** Query invalidation is appropriate for slow network entities. A bounded external store permits frame-rate-independent rendering and limits React work.
2. **HTTP control, one WebSocket for telemetry.** Each retry has an explicit durable outcome. A database-backed cursor reader avoids an in-memory replay/live handoff race at the expense of polling work.
3. **Worker/render boundary.** Validate generated JSON Schema in the worker. Preserve display window altitude minima and maxima while coalescing poses. This trades copy overhead for isolation of parse, history and schema work.
4. **Local terrain.** The same raster, origin and height grid feed both renderers and the simulator. The site extent is deliberately small enough for a local metric frame.
5. **Replay revisions.** Commit cursor high-water marks pin event membership. Chronological replay can change after backfill. A new revision has a distinct cache identity.
6. **Simulation scope.** Fixed-step waypoint kinematics make failures reproducible. Position uncertainty and link zones are scenario parameters. They provide no surveyed, radio-calibrated or flight-safety guarantees.

## Compatibility sources

React Leaflet 5.0.0 declares React and React DOM ^19.0.0 and Leaflet ^1.9.0. React Three Fiber 9.8.2 declares React and React DOM >=19 <19.4 and Three >=0.156. The npm lock pins React/DOM 19.3.1, Leaflet 1.9.4 and Three 0.181.2. The browser build checks the shared Pydantic-generated discriminated schema with Ajv 2020.

See the [React external-store contract](https://react.dev/reference/react/useSyncExternalStore), [Leaflet binding installation guide](https://react-leaflet.js.org/docs/start-installation/), [R3F compatibility guide](https://r3f.docs.pmnd.rs/getting-started/introduction), [Three resource lifecycle](https://threejs.org/manual/pages/cleanup.html), [GeoJSON spec](https://www.rfc-editor.org/rfc/rfc7946), [PostGIS distance semantics](https://postgis.net/docs/ST_Distance.html), [WebSocket API](https://developer.mozilla.org/en-US/docs/Web/API/WebSocket) and [Playwright practices](https://playwright.dev/docs/best-practices).

## Partition and recovery sequence

```mermaid
sequenceDiagram
    actor Operator
    participant Browser
    participant API
    participant DB as PostGIS
    participant Edge as Simulator / SQLite
    Operator->>API: Inject local asset-link outage
    Edge->>Edge: Continue fixed steps, checkpoint and enqueue
    Browser->>API: Hold with expected version and expiry
    API->>DB: Record requested and rejected outcomes
    API-->>Browser: Rejected, command link unavailable
    Browser->>Browser: Advance measurement age on monotonic clock
    Operator->>API: Restore link
    Edge->>API: Send reserved records, repeat uncertain batch
    API->>DB: Lock run, deduplicate, commit contiguous cursors
    API-->>Edge: Exact committed event IDs
    Edge->>Edge: Delete acknowledged queue entries
    API-->>Browser: Stream committed cursor page
    Browser->>Browser: Keep newest event-time pose, retain gap records
```

Fixture height is expressed relative to terrain origin; the independent AGL field is metres above the modeled ground. Three's scene tuple is exactly `[east, up, -north]`. A north-facing model points down its local −Z axis before heading rotation. The keyboard waypoint editor exposes east and north in metres, with longitude/latitude conversions confined to named functions.

The authority orders durable events by commit cursor per run. It reserves separate snapshot slots for diagnostic and operational events. Within each source epoch, sequence jumps and reorder counters describe observed delivery order; they do not prove loss. The edge emits explicit gap intervals for permanent loss. The server audit is a writable PostgreSQL table. Local spans are bounded and ephemeral while recorded command outcomes survive process restarts.

## Supporting sources

ROS 2 and Gazebo are independent optional inputs. A capture accepts one scoped source credential, stores its source mode in frozen configuration and records its lifecycle with authority events. Opening a capture subscribes to published simulator state. Finishing fixes its committed cursor. No vehicle actuation is available on either capture endpoint. See the [DDS topics and clock mapping](../integrations/ros2/README.md) and [Gazebo terrain, models and bridge](../integrations/gazebo/README.md).

## Inspection follow-up

A new deterministic debris observation creates one open decision in the same transaction as the finding. Its fixed point and linked generated image come from the frozen pack. Evidence includes capture UTC, the last measured fix age and its reported uncertainty if available. Missing pose data stays unknown. The follow-up deadline is 120 seconds after receipt. The worker appends expiry using the run clock and UTC. Late telemetry can introduce an older trigger at a newer recording revision.

An operator enters a rationale, then explicitly chooses repeat, handover or incomplete closure. The API locks the run and checks the session, actor, mode epoch, decision and control versions, deadline and idempotency key. A repeat is available only in running or holding state with a recent device report. Approval, request, acceptance and final receipt have separate cursors. The simulator checks link, state, deadline, the previously observed checkpoint and both GNSS fixes in the SQLite transaction. The synthetic fixed camera returns one deterministic capture ID. The acknowledgement transaction creates the repeat observation and queues the same generated obstruction fixture. It never certifies clearance. Repeated acknowledgements leave the command and observation unchanged. An issued command without a receipt remains unconfirmed until reconciliation.

Decision rows are append-only under the run's workspace and cascade with the finding on guest retirement. Historical reads cap cursor and mission time. Summary exports use the selected replay revision for event membership, decisions and outage history. Editorial review flags and media processing status reflect the current records. Hosted team access requires fresh session authorization and disables persistent telemetry caching.

See [control and evidence drills](operator-drills.md), [site packs](site-packs.md), [team mode](../services/api/TEAM.md) and [cold recovery](recovery.md).
