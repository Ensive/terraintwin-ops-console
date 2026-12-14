# Anonymous simulator sessions

Set `DEMO_MODE=public`, one exact HTTPS `ALLOWED_ORIGINS` value, and different random `SESSION_SECRET` and `EDGE_TOKEN` values of at least 32 characters. Generated deployment secrets belong on the VM. Terminate TLS at the same origin that serves the application, keep the API and object store private, and block external `/api/edge/*` access at the gateway. Public mode authorizes only the private deterministic source. Apply Alembic head before startup. Dedicated [team mode](TEAM.md) uses separate settings, membership and retention.

A visitor receives a private copy of Riverside Bridge with one ready run. Its signed, Secure, HttpOnly, SameSite=Strict cookie expires 30 minutes after creation. Posting the same operator session resumes it. Browsers must supply the configured Origin for writes and WebSockets. The public API scopes all application reads and writes to the signed workspace. Every visitor has operator permissions within that workspace. Local role selection and robotics captures belong to the local deployment mode.

| Per single API replica | Limit and behavior |
| --- | --- |
| Visitors | Eight active and sixteen retained, including guests awaiting cleanup. A shared network can open four new workspaces per rolling 30 minutes. Once it has two active visitors, another admission must leave at least two seats for other networks. A returning visitor with a valid cookie resumes their own workspace even at capacity or after changing networks. Full capacity returns HTTP 429 with a retry interval. |
| Runs | Two active and four total per visitor, including the seeded run. Only the deterministic simulator is available. |
| Writes and uploads | 128 successful transactional writes per visitor. Four operator attachments of up to 5 MiB each, in addition to the three bundled inspection fixtures per run. |
| Requests | Public API admission has a per-address 30 requests/s bucket with burst 60, a global 120/s bucket with burst 240, and 32 requests in flight. Liveness is exempt. Readiness shares a single dependency probe and caches success for five seconds and failure for one second. A visitor can open two streams, up to sixteen overall. Direct simulator traffic uses a separate budget. |
| Retention | Browser access and local sample generation end at expiry. For two more minutes the service can reconcile buffered data and issued command receipts. The worker removes each expired workspace's S3 prefixes and relational records. S3 failures leave the workspace counted against retained capacity and cleanup retries. |
| Interrupted edge | A temporary disconnection preserves the SQLite outbox. When the API confirms deletion of an expired public recording, the edge logs the discarded unacknowledged count, pending gap count and outstanding receipt before removing the local checkpoint. |

These capacity limits suit a small public portfolio VM. Clearing cookies uses a new workspace allocation. A missing gateway address shares one network bucket. Watch capacity responses and worker retirement logs. Browser-side saved history, exports and downloads have their own retention. Operators should keep bounded container logs and disk space alerts. During an extended storage failure, restore the private service or use a project-scoped reset if discarding the demo data is appropriate.

## Upgrade from 0006

0007 adds the optional team provider tables and nullable membership on signed sessions. 0008 adds device contact, library indexes and run-scoped decision history. Existing Riverside and guest sessions keep their workspace and expiry. Contact starts unknown until a device reports. Existing recordings without decisions retain their original evidence. Use the [coordinated rollback procedure](../../docs/operations.md#release-and-rollback) for this candidate. Confirm the original public mode and origin before opening ingress.

## Network accounting and historical migration from 0005 to 0006

The API keeps short-lived request budgets in process memory with at most 4,096 keys per address table. The least recently used entry gives way at capacity; new requests incrementally discard idle buckets. Restarting resets those short-term request budgets. For new workspace admission, Postgres stores a domain-separated HMAC of the normalized network address using the installation’s session-signing secret. Only the private gateway supplies that address. The digest stays in the internal quota row, counts allocations in their rolling window, and is deleted with the workspace by the retention worker. If retirement stalls, the sixteen-retained-workspace limit still applies. Resume, writes and data access continue to use session identity.

The API does not write raw network addresses to quota rows or application logs. The public proxy access log omits address, forwarded headers, path and query. Exceptional proxy failures can include a client address in bounded infrastructure logs. Operators should apply their host log rotation and access controls there.

Migration 0006 adds two columns to the bounded quota table. Existing visitors retain their workspaces and count toward global limits. Their prior network cannot be reconstructed, so their pre-upgrade allocations do not count against a specific network. A subsequent API restart with the same signing secret preserves new network quotas.

To roll back to the previous 0005 release, pause writes and take a consistent snapshot first. On the VM use the 0006 release directory, its exact image tag, and the same project and saved settings used for deployment:

```bash
export VM_IMAGE_TAG=$(basename "$PWD")
stack=(docker compose -p terraintwin-vm --env-file .local/vm/settings.env -f compose.yaml -f deploy/vm.compose.yaml)
"${stack[@]}" stop edge worker api
"${stack[@]}" run --rm --no-deps init alembic downgrade 0005
```

Then run the previous release’s VM launcher with its own image tag and the saved settings. The downgrade removes only the network-admission columns. It preserves workspaces, mission evidence and recordings. Prior release images check for schema 0005. Returning to 0006 starts a new network-accounting window for retained guests.
