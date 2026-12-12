# TerrainTwin Ops Console

An operator investigating storm damage at the fictional Riverside Bridge can revise an inspection route, dispatch two software-simulated vehicles, compare their reported positions on a shared 2D/3D site, review image evidence and reconstruct an interrupted run.

[Open the live console](https://terrain.ensive.dev). Each visitor gets a private, 30-minute simulator workspace. [Hosted deployment evidence](docs/digitalocean.md)

![Running Riverside Bridge inspection with a local terrain raster, reported asset positions and linked observations](docs/evidence/overview.png)

This branch adds two [Valley Forge exercises](docs/site-packs.md#two-run-rehearsal), a decision queue for obstructed inspections, a searchable plan library and an optional [team deployment](services/api/TEAM.md). Riverside remains the default. Start with the [operator drills](docs/operator-drills.md). See the [delivery ledger](docs/delivery.md) for what has been tested and what is live.

## Run the demo

Install and start Docker with Compose v2. On Apple silicon enable x86-64 image emulation for the pinned PostGIS image. From the repository root run:

```bash
make demo
```

Open **http://127.0.0.1:4180**. The first session opens as a local operator. The profile control switches to a read-only viewer. All state-changing mission commands address the local simulator. Initial image and package downloads need network access. The running site, terrain, images and telemetry use local services.

```bash
make down         # preserve the database, object store and edge outbox
make demo-reset   # delete this demo's volumes and start again
make verify       # disposable Compose project, real database/storage/browser tests
make benchmark    # long timed browser workload
```

Verification and profiling also use Node 22.23.3, its bundled npm, python3 and Google Chrome. Install UI tools with `npm ci --prefix apps/operator-ui`. Run consequential UI states with `make storybook` on port 6006. See [operations and private VM deployment](docs/operations.md).

The hosted deployment uses one DigitalOcean Droplet for the full live stack and a separate Vercel project for recorded PR previews. [Droplet deployment and verification](docs/digitalocean.md) · [Preview workflow](docs/vercel-pr-previews.md)

## Release status

| Milestone | Current assessment |
|---|---|
| Core, TT-01–TT-16 | Runnable local inspection loop with real persistence, media and recorded replay. The [candidate verification record](docs/delivery.md) tracks the independent review findings through release. |
| EXT-ROS | Actual Jazzy odometry and battery publishers, ROS subscriber, durable capture, restarted clock and browser replay. |
| EXT-GZ | Actual headless Harmonic world on the shared terrain, world clock and odometry through ros_gz_bridge to the same recorder and console. |

Start the optional profiles with `make ros-demo` or `make gazebo-demo`. Each prints its recording URL. The original clean regression passed all 54 tests. Independent probes also reproduced unmet requirements, so expanded-project acceptance remains open. [Independent review and current requirement matrix](docs/independent-review.md) · [Executed release tests](docs/verification.md) · [Robotics guide](docs/robotics.md)

## Five-minute operator workflow

Watch the [five-minute recorded demo](docs/evidence/walkthrough.webm) with [optional captions](docs/evidence/walkthrough.vtt), or follow the [timed operator script](docs/walkthrough.md).

Screenshots from the running application show [the synchronized map and terrain](docs/evidence/split.png), [event-time replay](docs/evidence/replay.png), [diagnostics](docs/evidence/diagnostics.png), [tablet](docs/evidence/tablet.png) and [mobile](docs/evidence/mobile.png).

| Time | Action |
|---|---|
| 0:00–0:25 | Open Riverside Bridge. Locate the bridge, access road, geofence, planned route, UAV and UGV. Note the deterministic source and local synthetic terrain. |
| 0:25–1:00 | Choose **Edit plan**. Add 2 m to waypoint 1’s east offset. Validate and save, read the low-link warning, then **Create run from plan**. |
| 1:00–1:45 | Start simulation. Watch the requested, accepted and applied feedback. Switch to **Split**, select each vehicle and compare the markers, models and reported height. |
| 1:45–2:30 | In **Diagnostics**, degrade GNSS. Return to the overview and watch the fix age and uncertainty grow. Open a finding, inspect the stored image and review status. Restore GNSS. |
| 2:30–3:15 | Interrupt the asset link. Observe the last reported position and queue report. Check that Hold becomes unavailable while the browser stream stays connected. Restore the link. Inspect duplicate/backfill counters and the latest reported positions. Abort and wait for confirmation. |
| 3:15–4:20 | Open **Mission replay**, step to a finding, change speed and seek backward. Observe the historical banner, synchronized terrain views and recorded state. Return to live. |
| 4:20–5:00 | Inspect the observed API p95 and sample count in Diagnostics. Download the readable summary and review the command/persistence design. JSON and GeoJSON are also available. |

## What's behind the screen

- **Plans and commands** use FastAPI and real PostgreSQL/PostGIS. Route revisions are immutable per run. A command has an expected control version, session epoch, expiry and idempotency key. Only the durable simulator receipt confirms execution.
- **Site packs** include synthetic Riverside and offline Valley Forge crops from dated USGS and USDA sources. A georeferenced raster, triangulated height grid and metric coordinate adapter align the map, Three.js mesh, simulator and measurements. Seeded observations link actual S3-backed images to the reported inspection locations.
- **During an outage**, a SQLite outbox keeps generating and checkpointing events. Recovery acknowledges exact committed records. A bounded overflow profile records permanent gaps. The normal client shows last-known fixes and illustrative uncertainty.
- **Live and replay** use the same validated event contract. The worker indexes event time, coalesces display frames, protects the latest pose against reordered deliveries and caches versioned historical segments in IndexedDB. A connected application can use downloaded history during a backend interruption.
- **Diagnostics** expose measured counts, age, cursor, local processing and delivery state. The API correlates requests and domain operations. The private command-line simulation debugger can inspect ground truth and queue depth even during a simulated radio outage.

| Code | Responsibility |
|---|---|
| [Operator UI](apps/operator-ui/src) | React 19 console, Leaflet, React Three Fiber, uPlot, planner, inspection and replay |
| [Telemetry pipeline](apps/operator-ui/src/data) | Worker, JSON Schema validation, bounded snapshots, replay indexes and cache |
| [API and worker](services/api/app) | Authority, delivery receipts, events, jobs, object ownership, trace inspection |
| [Simulator edge](services/simulator-edge) | Fixed-step vehicle kinematics, durable state, bounded outbox and link scenarios |
| [Site assets](apps/operator-ui/public/site) | Versioned local elevations, rasters, metadata and synthetic inspection images |
| [Compose stack](compose.yaml) | Loopback proxy, services, lifecycle and storage |
| [Verification](docs/verification.md) | Requirement status, actual checks, workloads, measurements and limitations |
| [Architecture and decisions](docs/architecture.md) · [Simulation](docs/simulation.md) · [Case study](docs/case-study.md) | Design rationale, execution semantics and portfolio evidence |

This independent portfolio uses fictional infrastructure and software simulation. Radio zones and uncertainty are illustrative. Route completion alone does not establish inspection coverage. Real aircraft control, autopilot deployment, photogrammetry and ML inference are outside the system.
