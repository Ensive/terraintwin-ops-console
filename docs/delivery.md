# Delivery and acceptance ledger

Starting point is PR #11, 099bf4b (0006). Main 2f6c85b lacks that migration. On 12 December all nine issues were open with no comments. No new unrelated issues were open. The live HTTPS ready response reported 0006 and the seven running containers included the matching release tags. PR #11 still awaited review. Local main has separate edits and was left untouched.

| Issue | Starting gap and required change | Dependency and blocking evidence |
|---|---|---|
| 2 | Offline mutations mint late intent, checkpoint trusts delayed offers | API and spool. Reconnect POST count, stale fix rejection, lost response and receipt retries |
| 5 | Link follows a switch, gaps and decimation mislead | Report time and replay index. Five independent fault drills, chart, map, terrain and linked finding |
| 3 | Fixed Riverside URLs | Verified 3DEP and NAIP tiles, version upgrade, offline browser, geometry and load measurements |
| 8 | Temporary roles only | Explicit provider and origin, two-workspace role, revocation, session, socket, media and guest tests |
| 4 | Bounded list and limited planning | 2, 3, 8. Scoped bookmark 101, two revisions, viewer, keyboard and phone |
| 6 | Review lacks follow-up state | 2, 5, 8. Database races, four outcomes, simulator receipt, historical reconstruction and export |
| 7 | One inspection question | 3, 6. Trail and culvert seed restarts, two outcomes each, replay, coverage and rehearsal |
| 9 | API-only readiness and domain-only seek | Integrated build. Worker and disk drills, encrypted restore, 100k split-view p95, owner budgets |
| 10 | Access policy pending | Private owner inventory, independent disposable provider console, rollback, approved prefix and window, new login and smoke |

## Candidate boundary

[PR 13](https://github.com/Ensive/terraintwin-ops-console/pull/13) contains the coordinated API, edge and web release. [PR 12](https://github.com/Ensive/terraintwin-ops-console/pull/12) contains only the access proposal. Both build on [PR 11](https://github.com/Ensive/terraintwin-ops-console/pull/11). Review PR 11 first and retain its hardening when integrating the two branches. Neither application deployment nor host-policy changes follow automatically from a green Actions run. The separate Vercel artifact is a recorded viewer.

### Reproductions and corrections

The isolated 099bf4b baseline migrated to 0006 and passed 36 API, 12 edge, five ROS normalization, 23 frontend and four browser tests. The browser journeys took 39.1 seconds. Two focused probes still failed. The baseline interface submitted one intercepted POST on reconnect after an offline Start, without a new action. The edge accepted return-home at 11,050 ms from a nominal offer at 7,950 ms despite a degraded fix. These probes explain why the earlier passing matrix was insufficient.

| Review scope | Evidence on schema 0008 |
|---|---|
| TT-05/09 · Intent | [Chrome](../apps/operator-ui/tests/control.spec.ts) saw zero POSTs during the 9,040 ms reconnect observation, then two identical explicitly submitted bodies after losing the first response. Only one command and version advance committed. History can beat the run snapshot. A forced delay checks that controls stay disabled until they agree. |
| TT-05/09 · Execution | [SQLite](../services/simulator-edge/tests/test_edge.py) rejected the delayed offer without changing motion or control version. Restart returned the same negative receipt. [PostgreSQL](../services/api/tests/test_integration.py) checked one outcome and matching command, timeline and audit reasons. |
| TT-01/03/08 · Site and history | [Source ledger](site-packs.md) and [build checks](evidence/site-packs.json) cover Valley Forge. Rebuild matched 15 files. Six mesh checks differed by at most 0.0961 m from native pixels. The isolated API installation adds v2 after creating a v1 run. Chrome selects v2, reloads the v1 bookmark and separately removes v1 access to verify a recovery message. |
| TT-01/14 · Operator workflow | Search, filtering, scoped cursors, direct lookup and the 101st newest run after reload. A 390 px keyboard journey exercises two revisions, invalid edits, low-link warnings, frozen live settings, launch and viewer permissions. A concurrent edit blocks launch. |
| TT-08/10/12/13 · Display | Deep links seek both views and the media dialog to the finding. Model tests cover missing intervals, aged fixes, trace breaks and the accessible latest value across decimation. See the five drills below. |
| TT-11 · Upload | A browser loses a native multipart response after the real 202, selects the same bytes and sees the same media ID and decoded thumbnails. PostgreSQL verifies one operator media row and one processing attempt. The media row is the worker job. |
| TT-14 · Decisions | [Chrome](../apps/operator-ui/tests/decisions.spec.ts) exercises repeat after offline refusal, response loss, explicit retry of defer, close incomplete, 120-second expiry, export and read-only replay. PostgreSQL tests competing choices and stale, altered, unauthorized and duplicate requests. A late capture receipt retains both original clocks. |
| TT-14 · Team | Two workspaces, viewer, operator and reviewer, concurrent sessions, direct run and media links, exports, mode changes, denied decisions, expired sessions, active socket revocation and reconnect denial. [Identity, permissions and retention](../services/api/TEAM.md) remain configuration decisions for a separate installation. |
| TT-15 · Recovery | [Independent probes and recovery runbook](recovery.md). Fresh volumes, a retained release and local encryption keys exercise restoration. Owner targets, independent storage and loss of the host remain open. |

Both inspection templates run twice with the same seed. The two outcomes are deferred handover and incomplete closure. The selected capture times agree, the final telemetry and decision text survive refresh at the same revision, and the obscured checkpoint remains incomplete. Neither test sends an external tile request. [Exercise steps and exact sizes](site-packs.md#two-run-rehearsal)

### Reproduction

Use Node 22.23.3, the committed lockfiles, Compose v2 with Chrome and Python 3.12. Run `npm ci --prefix apps/operator-ui` followed by `make verify`. The latter builds the site and Storybook and runs Playwright against real PostGIS, SeaweedFS, media worker and edge services. Use [the dedicated fault stack](operator-drills.md) and [recovery instructions](recovery.md) for disruptive cases. The [PR rehearsal](../scripts/acceptance-drills.sh) runs only on a clean disposable runner. It uses no production configuration.

For visible replay, start a fresh disposable project with `DEMO_PORT=4196 make demo DEMO_PROJECT=terrain-delivery`, then run `cd apps/operator-ui && node tests/visible-seek.mjs`. It inserts a terminal synthetic Riverside recording into that local database. Use a fresh project for subsequent acceptance. Run `BENCH_DIR=/private/tmp/terrain-processing make benchmark` separately for the processing comparison. Choose a new output directory to avoid overwriting results.

## 12 December measurements

The local `make verify` run on [c645b94](https://github.com/Ensive/terraintwin-ops-console/commit/c645b94c056c62b19154b28af8c8e7f34ff84e49) passed 115 tests on an Apple M1 Pro, 10 logical cores, 16 GiB, Node 22.23.3, npm 10.9.9 and Chrome 159.0.8154.58 with OrbStack and the pinned PostGIS amd64 image. Schema 0008 passed fresh install and populated guest migration. The run covered 45 API and contract tests with PostgreSQL and S3, 19 edge, five ROS normalization, 31 frontend and 15 Chrome tests in 5.1 minutes for the browser portion. Proxy, SQLite volume upgrade, lint, type checking, application and Storybook builds passed. Starlette's test client emitted an AnyIO deprecation warning. The lazy Three.js chunk still triggers a size warning. No changes were made to the pinned dependencies. Full ROS and Gazebo middleware runs remain historical.

From mission creation to decoded map and then first split-view texture, local trail-v1 took 168 ms and 929 ms. Culvert-v1 took 355 ms and 1,316 ms. Each is a single sample, including creation, UI actions and renderer initialization. These timings do not predict live Droplet latency.

### TT-05/09 and replay

[Raw measurements and all 50 warm seeks](evidence/inspection-c645b94.json) come from the isolated [c645b94 rehearsal](https://github.com/Ensive/terraintwin-ops-console/actions/runs/49039611277/job/150842612479). That job passed the following drills, visible replay, restore and team browser checks. Its subsequent immediate check after unpausing a worker failed. Docker still reported the dependency unhealthy. The revised test requires the service to recover within 45 seconds while independent services stay healthy.

| Riverside v1 drill | Affected indication | Independent check |
|---|---|---|
| GNSS degraded | Both views identified last-known assets. UAV fix age 0.6 s, ±11.5 m. Return-home rejected. | Device available, stream connected |
| Edge container stopped | Contact stale, queue last known at zero, controls unavailable | Stream connected and API ready |
| Browser stream paused | Stream disconnected | HTTP reports advanced, device available, GNSS fix age 0.9 s, ±1.5 m |
| Link restored | 169 records backfilled after interruption, two duplicates, zero permanent loss | Stream remained connected, device and GNSS recovered |
| Bounded queue overflow | 226 records missing on riverside-edge between 12,250 and 18,450 ms. Timeline, scrubber and 390 px replay warning confirmed. | Stream connected and device available again |

### Visible replay and cold recovery

On the disposable Ubuntu 24.04 runner with four logical Xeon Platinum 8573C CPUs, 16,759,283,712 bytes of RAM and Chrome 158.0.8127.88, the 100,000-pose Riverside recording represents two assets at 20 Hz. Warm input-to-both-renderers p95 was **83.4 ms**, passing the one-second target. Range was 65.2–95.7 ms. The timer starts on a real range input event and ends when Leaflet and the Three.js scene both report the selected mission time after their render callbacks. These are frame markers, without a display scan-out measurement. Five warm-up seeks, initial history transfer, and initial scene creation are excluded. The test exercises a pose-only workload. It gives no cold-load or multi-user guarantee.

The same job encrypted a 49,142,886-byte coordinated snapshot in 7.59 s. Restore to a new Compose project took 41.27 s and **44 s through health and Chrome playback**. The target recording recovered all 150 consecutive events with zero observed loss. The checkpoint, event list, export, original and thumbnail SHA-256 digests matched. Resubmitting the original start left two applied transitions total, start and abort. The SQLite outbox and receipt were empty. The exported recording opened and played at the recovered revision with both renderers at the final clock. Images were already present on that Docker engine. No host provisioning, independent transfer or recovery-key retrieval time is included.

### Populated public profile and rollback rehearsal

The M1 Pro workstation ran prebuilt Linux amd64 API, web and edge images. The [guest upgrade browser test](../apps/operator-ui/tests/guest-upgrade.mjs) exercised a disposable Caddy HTTPS profile with separate credentials and no production data. The [redacted comparison](evidence/guest-upgrade.json) records the release revisions, hashes and counts.

1. A guest at 099bf4b on 0006 started and aborted Riverside with processed media. After a clean stop the 16,973,545-byte local CMS backup took 7.57 s.
2. Restoring the previous release into fresh isolated volumes took 46.88 s, or 53 s including gateway startup and the resumed guest's Chrome check. All 203 consecutive events survived. The old guest could read the recording and both images.
3. Starting the matching c645b94 application images on the original disposable volumes migrated them to 0008. The same guest cookie, frozen configuration, 203 events, common report fields, original and thumbnail digests matched. The test explicitly checks the renamed synthetic observation label and excludes it from the comparison hash. Replaying the original start request left exactly two applied commands. The simulator and worker probes passed.
4. Fresh guests exercised Riverside with a real upload and review, both trail outcomes and both culvert outcomes over HTTPS in 1.2 minutes. Creation to map and split scene took 236 and 985 ms for trail-v1, 259 and 1,003 ms for culvert-v1. One Docker sample during the drill totaled 590.47 MiB across seven services. The engine is arm64 with amd64 image emulation. This is a deployment-profile observation, with no peak, host-memory or production performance claim.

The local lab also exposed resource pressure during concurrent builds and unrelated workloads. Initial drill attempts observed delayed reports, database recovery and startup failures. The measured local release runs used one application project at a time. Leave the pilot on **no-go** until the [proposed budgets and external recovery](recovery.md) are agreed and tested.

### Integrated rehearsal at c1601c3

[Application checks](https://github.com/Ensive/terraintwin-ops-console/actions/runs/49039859821/job/150843404455) and the [operational rehearsal](https://github.com/Ensive/terraintwin-ops-console/actions/runs/49039859821/job/150843404189) ran on separate Ubuntu runners. Only the health drill changed from c645b94. The [measured results](evidence/inspection-c1601c3.json) include all visible seek samples and the comparison hashes.

| Check | Result |
|---|---|
| Five browser drills | GNSS last known with link available. Edge stale with stream and API healthy. Paused stream with fresh device report. Recovery backfilled 167 records with two duplicates and zero loss. Overflow lost 238 records from 12,050 to 18,550 ms, with both links healthy after recovery. |
| 100,000 poses, 50 warm seeks | **99.3 ms p95, pass**. Range 64.2–132.2 ms. Same protocol and CPU model as above with 16,759,279,616 bytes of RAM. |
| Local cold recovery | 49,172,417 bytes sealed in 8.73 s. Restore 42.68 s, **46 s through playback**. All 152 events recovered with matching hashes, zero observed loss and two applied commands including the retried start. |
| Dependency health | Worker pause detected in 0.10 s, healthy 5.68 s after unpause. Simulator pause detected in 0.09 s, healthy 11.10 s after unpause. API remained healthy. These are direct probe durations. Scheduled monitoring adds its polling interval. |
| Disk pressure | A dedicated eight MiB tmpfs fell to two MiB free, below a four MiB rehearsal floor. The probe warned to pause jobs and recovered when space was released. The normal reserve remains two GiB. |
| Hosted identities | Caddy HTTPS team sign-in, inspection, reviewer update, workspace denial and immediate viewer revocation passed. The separate anonymous public-mode run passed all four Chrome journeys in 1.3 minutes, including mobile keyboard fallback. |

**Release limits.** Team production still needs its host, exact HTTPS origin, independent secrets, provider approval, roster, roles and retention. There is no agreed team recovery point or off-host backup destination and no approved SSH maintenance. Keep the public deployment on the reviewed release path. Recheck live service behavior, load times and free storage after an authorized rollout. For the processing-only benchmark, preserve the earlier [schema and retention timings](evidence/processing.json) and [indexed reconstruction](evidence/seek.json) as historical comparisons. Current supplementary results belong with [issue 9](https://github.com/Ensive/terraintwin-ops-console/issues/9).
