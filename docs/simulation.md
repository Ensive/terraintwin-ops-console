# Riverside inspection simulator

The core source is a fixed-step Python process operating on one fictional site. Geographic positions use WGS84 longitude then latitude. The 1,200 × 840 m raster and 121 × 85 terrain grid share the local origin at 122.42° W, 45.55° N. Every row of the heightmap runs west to east, starting at its southwest corner. Each grid cell is 10 m. Interpolation over the same triangular faces used by the 3D mesh supplies the terrain surface in metres relative to the fixture origin. The deck is part of that surface. All scene and simulation asset heights use the sampled surface plus the reported height above ground.

Geographic offsets use a fixed tangent-plane approximation with radius 6,378,137 m and longitude scaling by the cosine of the origin latitude. Most operators make distance comparisons over a few hundred metres here. The API computes plan lengths with PostGIS geography. Independently calculated scene positions and simulation coordinates agree within 1 mm in the known-point tests. Displayed elevation precision and illustrative uncertainty do not establish survey accuracy. Leaflet swaps longitude/latitude at the adapter. Three.js uses east, up and negative north on its x, y and z axes. A model faces local negative z at heading zero. Heading increases clockwise from north.

The default route follows the west approach, traverses the bridge and turns south on the east maintenance track. Kestrel advances at 15 m/s, 26 m above the sampled terrain. Rover advances at 3 m/s on the surface. Both follow cumulative distance along the frozen polyline. Holding stops distance progression. Return-home reverses the polyline. The process requests natural completion when both assets reach their endpoints. Starting the 648 m default route yields a little over 3½ minutes of observations. A run can finish with an unobserved inspection point.

### Time, findings and quality

Each active run advances 50 ms per fixed step, including while holding. A short catch-up loop compensates for scheduler jitter. An extended process suspension pauses the simulator. The checkpoint persists the run-relative millisecond clock, last fixes, distance, finding keys, current command version, scenario stage and unreported loss intervals. Restart resumes from the committed tick and starts a fresh source epoch and sequence. A pose is generated for each asset with a fix, at 20 Hz. UTC capture time identifies when the edge generated the report. The separate measurement time identifies the coordinate's age in the run.

Observation records are seeded at three surveyed fixture locations. The matching simulated asset must pass within 12 m while running with a nominal fix. Each key fires once per run. A route edit or loss of GNSS can prevent capture. The attached JPEGs are original procedural illustrations. The media worker imports them into object storage and generates thumbnails. Inspect the recipe in [build_site.py](../scripts/build_site.py). Regeneration uses Python 3.12.7 and Pillow 12.3.0. All products required at runtime are bundled.

During GNSS degradation the simulator holds the last reported fix, heading and altitude and grows the uncertainty radius at the configured asset speed, capped at 180 m. A missing initial fix yields no pose. Movement may continue locally. Only the local debug command exposes the actual model position. The map zone is a scenario-defined planning warning. A zone intersection raises a saved-plan warning. Link outages are controlled separately by scenario time or the diagnostics switches.

### Repeatable exercises

Select the scenario before creating a new run. Start a fresh run to reset its clock, trigger flags and local outbox. Each run has its own source identity and checkpoints.

| Scenario | Trigger | Observable result |
|---|---|---|
| nominal | Start, then hold or resume | Both poses arrive. Mission time advances while held. |
| gnss_degradation | 8–20 seconds of run time | Last-known fix ages. Uncertainty rises while telemetry remains connected. A later fix restores GNSS. |
| link_loss | 12–18 seconds of run time | Remote command and telemetry endpoints stop. The edge keeps generating. The browser socket stays connected with last-known measurements. |
| recovery | Same timed outage | The edge reverses each upload batch and retransmits the first recovered batch. Committed counts, snapshots and replay reconcile by identity and time. |
| overflow | Same timed outage, capacity of 40 records | More samples arrive than the outbox can retain. Recovery commits an explicit loss interval with a count. |
| restart | Run for several seconds, then execute the command below | Epoch changes, sequence restarts at 1, mission time continues and any unacknowledged IDs remain retryable. |

Manual diagnostic switches can inject GNSS loss and complete link outage independently on the nominal scenario. The preconfigured scheduler uses the same authenticated server-side outage gate. This is a local lab control channel. Control polling and telemetry delivery over the simulated asset link stop during the interval.

```sh
docker compose -p terraintwin restart edge
docker compose -p terraintwin exec edge python main.py debug
python3 scripts/edge_drill.py --restart-edge --output /tmp/terrain-edge-report.json
```

The drill creates a dedicated mission, starts its run, restarts the **shared** local edge, injects GNSS loss and checks rejected controls. It observes automated link loss and queue overflow, reads the local debug channel, waits for recovery and a processed S3 thumbnail, aborts, and compares replay with the final snapshot. An ordinary API/browser read during the outage can only know the edge queue count as of the last received report.

### Spool guarantees

The local SQLite database uses WAL and full synchronization. A transaction writes each tick and its source sequence, state, findings, and outbox together. Network work uses a separate connection and thread. A 100-record maximum batch reserves its exact IDs durably before sending. At low capacity the batch is capped at three quarters of the queue. Reserved IDs survive process death or a lost HTTP response. Only IDs explicitly acknowledged from that batch can be removed.

The default per-run outbox limit is 4,096 records (roughly 99 seconds at nominal throughput). Capacity is configurable with `EDGE_CAPACITY` between 16 and 65,536. SQLite limits the shared logical database to 65,536 pages of 4 KiB (256 MiB). Its WAL auto-checkpoints at 512 pages and retains up to 8 MiB after checkpoint. Temporary WAL space depends on concurrent readers. The limit covers record count and the fixed simulator payloads. Queue overflow evicts unreserved poses first, followed by diagnostics, then semantic events. A separate durable summary records the affected earliest/latest simulation times and count until a gap record fits. The interval bounds may contain other records that survived. A failed disk write rolls back the tick and raises an error. Ordinary process restart retains data. Loss of the edge volume discards its unacknowledged records and checkpoint.

The local debug counters distinguish generated, committed, duplicate submissions, queued, and permanently lost events. Local debug retains up to 16 drained terminal checkpoints. The API retains accepted canonical history and can serve bounded cursors after the edge exits. A single edge process owns the simulator volume.

### Startup and command receipts

The edge health check reads the SQLite heartbeat updated by the generator. Discovery/command delivery and outbox upload have separate threads, database connections and HTTP connections. Each upload round reads one bounded reservation per active run. The server verifies link state under the run lock even if a local discovery response is stale.

A matching command offer is applied in the same SQLite transaction as its execution receipt. A late offer fails the local expiry/version check. The edge retries the saved receipt before another proposal, including when a terminal checkpoint survives restart. The authority records an applied command after receipt. The replay clock on the receipt is the local simulation time at that transaction.

### Measured queue behavior

The reference run on the Apple M1 Pro generated 1,356 canonical edge records over 33.22 wall seconds with two 20 Hz pose sources, one short recoverable outage, PostGIS and the local S3 worker. The highest sampled queue before interruption was four records, the largest sampled during interruption was 116, and the terminal queue reached zero in 0.23 s. All 1,356 records were committed. The initial sequential-write implementation under concurrent host load reached 766 queued records at recovery and took longer than the 25 s test timeout to drain. All of its 1,638 records were eventually committed. Host load differed between the two runs. [Nominal samples](evidence/edge-nominal.json) · [Initial observation](evidence/edge-nominal-initial.json)

A separate 40-record-capacity drill generated 814 records. PostgreSQL held 582 unique edge records and recorded 30 repeated submissions. The remaining 232 records were accounted for by a single gap spanning 12.25–18.60 simulated seconds. The final outbox was empty. Across the process restart the last old-epoch sample was at 1,400 ms and the first new-epoch sample at 1,450 ms. The drill compared the latest poses against paginated event-time history and fetched the processed JPEG thumbnail through its authenticated URL. [Full drill](evidence/edge-drill.json)
