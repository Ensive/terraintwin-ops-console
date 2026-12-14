# Release ledger

## 12 December 2026 · Inspection release candidate

[PR 13](https://github.com/Ensive/terraintwin-ops-console/pull/13) builds on the deployed PR 11 revision. It covers control integrity, degraded indications, versions and revisions, inspection decisions, role checks and recovery tooling. The [delivery ledger](delivery.md) records regression findings and measurements. Production remains at 0006. The [access proposal](https://github.com/Ensive/terraintwin-ops-console/pull/12) is separate. Owner approval of SSH changes, storage, key custody and pilot targets remains pending.

## Historical implementation

December 6, 2026. This repository began empty. The [requirement matrix](verification.md) links each release requirement to code and executed evidence. Execution modes are deterministic simulator, recorded event-time replay and the separately gated robotics profiles.

| UTC | Decision or completed check |
|---|---|
| 18:33 | Integrated the local terrain, immutable route, authoritative control, PostGIS, simulator outbox and S3 worker. A recovery test restarted the edge at nonzero run time. |
| 18:38 | A cold Compose build applied all three migrations. A fixture test caught a difference between bilinear interpolation and the terrain mesh. Both renderers and the simulator now use the same triangle diagonal. |
| 18:44 | Isolated verification passed the operator journey, mobile fallback and offline replay. Completed the five-minute recording against real services and checked stored media and export. |
| 18:46 | Ran a project-scoped reset and started the demo from empty storage. Verified 3D terrain picking on the production build. |
| 18:50 | Finished the ten-minute sustained and one-minute burst browser workloads in both processing modes. Reconciled all 1,356 nominal edge records. The overflow drill recorded exactly 232 permanently lost records in one interval. |
| 18:54 | A full down/start cycle preserved all 600 canonical records and the thumbnail hash. Direct seeking and two playback speeds produced matching visible replay state. The browser test also checked refresh and network disconnection. |
| 18:55 | Browser heap snapshots traced a retained terrain mesh to a document keyboard listener on detached orbit controls. The corrected build held DOM counts and terrain backing storage steady across sixteen headed cycles. Hardened replay and viewer permissions on all browser mutations. |
| 18:59 | Clean core acceptance passed 20 API, 11 edge, 11 frontend and four browser tests. Thirty-two headed terrain cycles held 795 DOM nodes, 259 listeners and zero live retired contexts. |
| 19:03 | Source-aware runs, scoped adapter identities, actual rclpy publication/subscription and the Gazebo Harmonic world are implemented. An isolated headless topic subscriber observed motion and the world clock for both Gazebo models. |
| 19:06 | Actual ROS 2 and Gazebo recordings passed raw-topic, outage, epoch-reset, export and browser replay checks. Both optional processes stopped after capture. Schema 0004 clean acceptance passed all 54 tests. |
| 19:14 | Final optimized production build passed all 54 tests. Split-view p95 was 14.5 ms for selection, 82.9 ms for receive-to-visible state and 7.7 ms for frame interval. Seven static-built Storybook states passed direct browser checks. |

The subsequent three-reviewer assessment reran all 54 tests and the headless Gazebo topic check. Targeted probes reproduced an offline command sent on reconnect, a return-home applied after GNSS freshness expired, and a replay dialog preceding its observation. The next acceptance step is a browser regression requiring a fresh operator click after reconnection, followed by an edge execution-time quality check. [Current requirement matrix and review](independent-review.md) · [Release measurements](verification.md) · [Robotics reproduction](robotics.md)
