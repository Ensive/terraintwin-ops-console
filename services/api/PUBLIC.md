# Anonymous simulator sessions

Set `DEMO_MODE=public`, one exact HTTPS `ALLOWED_ORIGINS` value, and different random `SESSION_SECRET` and `EDGE_TOKEN` values of at least 32 characters. Generated deployment secrets belong on the VM. Terminate TLS at the same origin that serves the application, keep the API and object store private, and block external `/api/edge/*` access at the gateway. Public mode authorizes only the private deterministic source. Alembic revision 0005 must be applied before startup.

A visitor receives a private copy of Riverside Bridge with one ready run. Its signed, Secure, HttpOnly, SameSite=Strict cookie expires 30 minutes after creation. Posting the same operator session resumes it. Browsers must supply the configured Origin for writes and WebSockets. The public API scopes all application reads and writes to the signed workspace. Every visitor has operator permissions within that workspace. Local role selection and robotics captures belong to the local deployment mode.

| Per single API replica | Limit and behavior |
| --- | --- |
| Visitors | Eight active. Sixteen retained, including expired workspaces awaiting cleanup. Full capacity returns HTTP 429 and a retry interval. |
| Runs | Two active and four total per visitor, including the seeded run. Only the deterministic simulator is available. |
| Writes and uploads | 128 successful transactional writes per visitor. Four operator attachments of up to 5 MiB each, in addition to the three bundled inspection fixtures per run. |
| Requests | A shared token bucket replenishes 120 browser HTTP requests per second, with a burst of 240 and 32 in flight. Two simultaneous streams per session, sixteen overall. The private edge ingestion path has independent batch bounds. |
| Retention | Browser access and local sample generation end at expiry. For two more minutes the service can reconcile buffered data and issued command receipts. The worker removes each expired workspace's S3 prefixes and relational records. S3 failures leave the workspace counted against retained capacity and cleanup retries. |
| Interrupted edge | A temporary disconnection preserves the SQLite outbox. When the API confirms deletion of an expired public recording, the edge logs the discarded unacknowledged count, pending gap count and outstanding receipt before removing the local checkpoint. |

These shared capacity limits suit a small public portfolio VM. They permit a visitor to consume more than one workspace by clearing cookies. Watch capacity responses and worker retirement logs. Browser-side saved history, exports and downloads have their own retention. Operators should keep bounded container logs and disk space alerts. During an extended storage failure, restore the private service or use a project-scoped reset if discarding the demo data is appropriate.
