# Riverside Bridge inspection

After a storm, the operator needs to distinguish an inspection finding from a route waypoint and a current observation from an old fix. The product keeps the reported source, its age, and the active timebase beside the terrain. The image review and export refer to the same persisted run.

## Three engineering changes

1. **Make receipt loss observable.** An API control response could be lost before the simulator saved it. The revised handshake records a versioned delivery proposal, an atomic edge checkpoint and a separate idempotent application receipt. API recovery tests cover an issued command with an unknown outcome during a partition.
2. **Preserve omitted intervals.** The overflow drill exposed queue pressure outside the deliberate outage. Bounded transactions reserve in-flight records and acknowledge exact IDs. Reconnection intentionally repeats a batch. Faster draining and fewer idle control polls reduced avoidable pressure while preserving the explicit permanent-loss records. The before/after runs used the same 40-record stress limit and had different concurrent host load.
3. **Keep one historical clock.** The live view protects the newest event-time pose during backfill. A replay downloads one immutable cursor revision and indexes by asset and time. At each seek, the same state reconstructs the marker, mesh, altitude trace, recent events and recorded run status. Versioned cache segments make a loaded workspace useful during disconnection.

The same console subsequently recorded 204 poses from the ROS 2 publisher and 342 from actual Gazebo odometry through the ROS bridge. Source-specific credentials and explicit missing battery values kept the interface usable with two independent producers. Both actual recordings passed the restart, outage and browser replay drills. [ROS capture](evidence/ros2-capture.json) · [Gazebo capture](evidence/gazebo-capture.json)

## Three smaller changes

- Generate runtime browser validation from the Pydantic event contract and check drift in CI.
- Use the GPU mesh's triangle diagonal for simulator interpolation. A non-coplanar fixture caught the discrepancy with ordinary bilinear sampling.
- Keep diagnostic checkpoints out of the default activity feed so findings and command outcomes stay visible.

## Evidence-backed portfolio bullets

- Built an end-to-end React/TypeScript inspection console with one shared geographic contract across Leaflet, Three.js, a deterministic simulator and real PostGIS persistence.
- Implemented durable simulator command receipts, per-run transactional stream cursors, edge backfill and explicit overflow gaps; exercised these paths through a real process restart and PostgreSQL/S3 integration tests.
- Measured 14.5 ms p95 asset selection and 82.9 ms p95 receive-to-visible state in the production split view on the reference M1 Pro. The separate ten-minute processing workload accepted 60,000 records and retained 1,200 live poses across ten assets. [Browser profile](evidence/render-release.json) · [Processing workload](evidence/processing.json)

These measurements describe a local software workload. The release evidence and any open gates are listed in [verification](verification.md).

## Further engineering work

1. Stream larger historical windows into the replay index. The current reader caps a recording at 200,000 events and browser storage at 64 MiB.
2. Establish an archive/retention policy for canonical events and qualify multiple API replicas before serving long-running or concurrent teams.
3. For public access, integrate an identity provider, isolated tenants, TLS session configuration and rate limits. The tested delivery environment is a trusted local workstation.
