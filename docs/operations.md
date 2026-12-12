# Local operations

Use Docker Compose v2 with a running engine and x86-64 image emulation on arm64. The PostGIS image tested here publishes x86-64. The API, edge and S3 store run natively on arm64. Allow approximately 8 GiB of free disk for builds and a few GiB of Docker VM memory. Initial builds require registry access. All map and media fixtures are bundled.

`make demo` builds, migrates, seeds and polls the proxied readiness endpoint. Open http://127.0.0.1:4180. Only the proxy listens on the host. Demo identities are intentionally selectable in the sidebar. The signed HttpOnly SameSite cookie expires after eight hours. Start in operator mode or select viewer to exercise read-only controls. Use the same hostname throughout a session.

`make down` stops the project and preserves its core data volumes and optional recording volumes. `make demo-reset` deletes all of this project’s core and profile volumes, then starts a fresh Riverside workspace. The final reset drill used DEMO_PROJECT=terraintwin-reset-proof and DEMO_PORT=4182. It removed a test mission, generated a fresh seed run and preserved the 230-event recording on the primary project. [Reset evidence](evidence/reset.json)

Browser replay caches are per origin. Clear site data to remove local history. `make verify` uses a separate Compose project and disposable volumes on port 4181 and requires the pinned Node version, npm, installed Google Chrome and python3. `make benchmark` runs the full worker and main-thread comparison in Chrome and writes JSON under docs/evidence. Allow approximately 23 minutes. Optional middleware profiles and their additional disk requirements are covered in [robotics](robotics.md).

## Team access and recovery

[Team identity and workspace roles](../services/api/TEAM.md) require a dedicated, configured deployment. Follow the [independent health checks, encrypted backup, restore drills and pilot gates](recovery.md). The startup command now waits for both workers before announcing readiness.

## Release and rollback

Read the [release ledger](delivery.md) and [cold recovery procedure](recovery.md). For an upgrade from 0006, preserve its public origin, installation secrets, guest quotas, original pack tree, images, database, S3 and SQLite. Stop incoming writes and confirm pending receipts and jobs have settled before stopping services. Verify a coordinated snapshot by restoring on disposable storage. Keep the prior volumes unchanged until the rehearsal succeeds. A cold backup of an older release can use the reviewed recovery helper copied into its scripts directory without replacing that release's Compose file, images or data.

Start only the new init job against the stopped application, with the original project and configuration. It runs `alembic upgrade head` and the idempotent seed. Confirm revision 0008 before starting matching API, edge, worker, web and gateway together. Refresh clients. Verify health, a new anonymous session, a resumed guest, both live poses, receipt and command history, upload and thumbnail, replay and export. Reconcile retained guest expiry. Do not mix the newer repeat-capture protocol with an older executor. If validation fails, isolate writes, save any new records and restore the whole prior snapshot with its matching images and settings. Reconcile later work separately. The down migrations remove named accounts and decision history.

## Failure drills

- Inspect health with `docker compose ps -a` and `docker compose logs init api worker edge`. Init should exit successfully. Readiness checks database migration, PostGIS, seed and object bucket.
- Restart the edge with `docker compose restart edge`. Inspect the private simulation channel with `docker compose exec edge python main.py debug`. Device truth and disk queue counts are available here during a simulated radio outage.
- In Diagnostics, interrupt the asset link, check that Hold is disabled, then restore the link. Inspect duplicate and gap counts. Disconnecting the browser stream is a separate control. Only the display loses delivery in that drill.
- Restart media processing with `docker compose restart worker`. Inspect job state and actual image bytes in the finding detail. Find the request correlation ID in HTTP response headers and search container logs.
- After completing a run with a ready image, run `python3 scripts/restart_check.py --run RUN_ID --cycle-stack`. It hashes the ordered history and thumbnail, stops the stack with volumes preserved, restarts it and compares the results. The reference drill preserved 600 contiguous records and the thumbnail byte-for-byte. [Restart results](evidence/restart.json)
- For local host-side API development, `docker compose -f compose.yaml -f deploy/local-test.yaml up -d --build` also binds test ports on loopback. Vite uses port 4173 and proxies through port 4180. Set TERRAIN_API_PROXY=http://127.0.0.1:8410 to bypass the proxy for development.
- If readiness fails, inspect the init logs before retrying. An S3 signature error usually indicates inconsistent credentials between the API and the mounted S3 identity document. A denied WebSocket usually indicates an expired session or an origin mismatch.
- Keep canonical run events until deliberate reset. Long-running deployments need an archive and retention policy. The browser cache and SQLite telemetry outbox have separate capacity limits.

## Trusted reviewer VM over SSH

Install Docker Compose on a private VM, copy this repository and .env, set independent session/edge secrets, then run `make demo`. Access the loopback proxy over an authenticated SSH tunnel, e.g. `ssh -L 4180:127.0.0.1:4180 user@vm`. This route retains selectable local identities and a shared mission library for trusted reviewers.

The public DigitalOcean configuration uses a separate Compose overlay, Caddy HTTPS and short-lived anonymous workspaces. Its origin is `terrain.ensive.dev`. Every visitor can operate their own simulator. The Docker network carries source credentials, and the public gateway blocks edge ingestion routes. Migration 0005 creates the guest quotas required by public mode. [Deploy and verify the full stack](digitalocean.md) · [Session limits and retention](../services/api/PUBLIC.md)

Stop writes before making a coordinated backup of PostgreSQL, the S3 volume and edge SQLite volume. Record the image and migration revision with the backup. For an update, stop edge/worker/API, run Alembic upgrade and seed with the new image, then start matching application versions. Migration 0004 adds a partial unique index for active external recordings. Apply it before the source-aware application. Earlier deterministic runs retain their original semantics. The initial migration creates the schema. Restore a matching database/object/edge snapshot if forward repair fails. A database downgrade that drops tables destroys mission history. Logs and audit tables are operator evidence and can be altered by administrators.

## Benchmark and test isolation

The timed workloads require a local Chrome channel. Set DEMO_URL to override the production proxy address for the browser harness. Avoid running additional live missions and database experiments during reference measurements. The overflow fixture deliberately reduces outbox capacity to 40 records. Ordinary scenarios use 4,096. A timeout or rejected/expired command is visible in the command history; an uncertain submission is retried only by explicit action using the original ID and deadline. To request a new action after a definitive outcome, review the run state and click again.

The CI workflow runs the local acceptance boundary on Ubuntu. Open the saved Playwright trace after a failure with `cd apps/operator-ui && npx playwright show-trace <trace.zip>`. Browser builds include a large on-demand 3D chunk. Storybook is a separate build artifact and is excluded from the runtime image.
