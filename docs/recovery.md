# Recovery and team pilot gate

**No-go for a team pilot.** A passing cold local restore does not demonstrate recovery from host loss. Obtain owner approval for the targets below, a private off-host destination, key custody, the operating window and retention policy. Rehearse on an independently provisioned host with the intended team configuration before accepting. A paid host or storage allocation requires separate approval. Keep the existing public deployment in guest mode.

## Proposed targets for owner agreement

The documented host has one vCPU, 1 GiB RAM and 25 GiB disk. Limit a first pilot to one operator running one two-asset mission at a time, plus one observer. Keep the existing single API and edge executor. A nominal two-asset stream at 20 Hz per asset can produce 24,000 pose records in ten minutes. Near 1 KiB per indexed event this suggests roughly 24 MiB per recording, before extra indexes, media, WAL and storage overhead. This is a sizing estimate. Measure actual size using `pg_total_relation_size('event')`, bucket inventory and Docker volume usage before expanding.

| Item | Proposed budget | Verification |
|---|---|---|
| Recovery time | Two hours from declaring host loss to verified private service | Include provisioning, transfer, key access, restore, playback, HTTPS and handover. |
| Recovery point | 24 hours, with an additional snapshot after critical inspections and before upgrades | Daily scheduled write pause, verified encrypted copy off-host. Alert when a copy is late or fails. Uncopied work can be lost. |
| Pilot records | 30 days active, up to four ten-minute recordings and 20 MiB of uploads daily | About 2.8 GiB of events and 600 MiB of original uploads under these assumptions. Reserve up to 6 GiB total application data, 2 GiB free floor and sufficient extra temporary space for snapshots and images. Measure daily and stop admissions before exhaustion. |
| Backup retention | Seven daily and four weekly copies, up to 88 GiB off-host if each sealed copy is 8 GiB | Custodian verifies checksums, restore tests and expiry on the approved store. No automated deletion of team records is enabled. |

The browser cap is 200,000 events per replay, with a separate 64 MiB cache for supported demo profiles. [Team mode](../services/api/TEAM.md) disables persistent browser replay. The ordinary edge outbox holds 4,096 records, about 102 seconds at 40 records/s before diagnostics. Overflow creates permanent gaps. Public visitors lose access at 30 minutes and cleanup begins after the two-minute grace period. Do not copy public guest data into the proposed team archive. For a public upgrade, confine any short-lived rollback copy to authorized private recovery storage and arrange destruction after validation. A restored guest workspace keeps its original expiry.

## Independent dependency checks

Compose waits for API, simulator and media worker health on startup. The API ready endpoint covers schema, seed, PostGIS and bucket access. The edge additionally checks the SQLite scheduler heartbeat (under eight seconds) and successful discovery and uplink loop passes (under 45 seconds). A deliberate link outage can leave the uplink loop healthy while one asset is unreachable. The media worker updates its local progress file after a completed job pass or successful idle poll. A 45-second gap fails the worker probe. A processed job can still have a failed outcome. Inspect media errors and S3 retries separately.

Run `python3 scripts/health.py --project PROJECT` once a minute from a private host monitor. The exit code is nonzero for missing, paused, unhealthy or duplicated services, unavailable probes and less than 2 GiB free on a data mount. Each Docker call times out in 12 seconds. Two inventory calls and three parallel space checks bound a pass to about 36 seconds. Route a failed check to the approved on-call channel once, suppress repeats for ten minutes and record recovery. The script emits local output only. No alert delivery integration is provisioned. Check Docker access first if many probes fail. For a worker fault inspect the last 30 log lines, database and bucket, then restart only the affected service and confirm media status, readable thumbnails or expected event flow. For disk pressure stop new admissions, preserve unacknowledged edge data, inspect usage and follow the approved retention policy. Avoid pruning volumes or deleting evidence as a quick fix.

The [disposable team rehearsal](../services/api/TEAM.md#disposable-https-rehearsal) runs `scripts/health-drill.py`. It pauses each dependency separately and checks the other services, then writes six MiB to an isolated eight MiB tmpfs with a four MiB reserve, releases the space and rechecks. It never fills the workstation filesystem.

## Cold backup

Use Python 3.12+, Docker Compose, OpenSSL with [CMS](https://docs.openssl.org/3.5/man1/openssl-cms/) AES-256-GCM support and the **running release's** site directory and configuration. Run the new recovery utility from that release root. Keep the decryption key on a separate approved recovery workstation. Supply only the trusted recipient certificate to the VM. Escrow a recovery key under separate custody and test decryption before relying on it. Use private storage for temporary files, with space for any saved images and encrypted output. Keep an independent record of the expected SHA-256, release, migration, service image IDs, last run cursors, command outcomes and object hashes.

1. Schedule a maintenance window, prevent new sessions and writes, let pending receipts and S3 jobs settle, record any outstanding queue, then stop the full stack with the exact deployment Compose parameters. Preserve containers and volumes. Prevent concurrent automated restarts. Confirm PostgreSQL exited cleanly.
2. Run the backup command below. `--vm` includes the private S3 and installation settings. `--with-images` includes the exact API, edge, web and data images. Otherwise pre-stage those immutable image IDs separately on the restore host. The helper uses read-only mounts to stream a compressed archive of the stopped PostGIS, SeaweedFS and SQLite volumes, release configuration, installed packs and service environment through CMS encryption. Use compatible architecture and filesystem semantics for physical data. No signing material or plaintext archive should be sent to a remote store.
3. `--off-host` needs a separately approved SSH alias, pinned host key and private pre-existing destination directory. It creates a new file without overwriting an existing copy and checks its SHA-256 over SSH. Validate the recovery copy from a trusted host. Retain the expected digest through a separate authenticated channel. Anyone with the public certificate can encrypt another file. Reject incomplete transfers, changed digests and failed decryptions. Arrange independent immutable storage or access controls that prevent the source host from deleting prior backups.
4. Restart the original stack unchanged after backup using its exact Compose parameters. Validate health and the browser journey. Do not start a second executor on the same volumes. For a rollout, verify restoration with the previous release before applying migrations. For rollback after writes, preserve the newer volumes and reconcile intervening data separately.

```bash
python3 scripts/recovery.py backup --project terraintwin-vm --vm --with-images \
  --certificate "$RECIPIENT_CERT" --output "$NEW_ENCRYPTED_FILE" \
  --off-host "$APPROVED_SSH_ALIAS:$UNIQUE_REMOTE_PATH"
```

## Restore drill

On a fresh isolated host, validate the approved release and protected digest. The helper requires a new `terrain-restore-*` project and nonexistent private directory. It authenticates and decrypts before extracting, uses exact image IDs, restores new named volumes while stopped and starts the stack bound to loopback. Keep the restore directory private since it contains plaintext settings. For a hosted restore keep the exact trusted origin and use isolated DNS and an isolated TLS gateway. The script excludes the production gateway and certificate volumes to avoid accidentally serving the rehearsal. Re-provision TLS and replace sensitive credentials under the approved incident procedure before switching traffic after an actual compromise. Reconcile revocations since the recovery point. Invalidate restored team cookies before reopening access.

For a **local-only** rehearsal use the following sequence with the disposable demo project, a private temporary directory and a temporary certificate. Leave out `--vm`, `--off-host` and `--with-images` only for this same-engine drill. Use Node 22.23.3 and the UI's pinned Chrome harness.

```bash
umask 077
proof=$(mktemp -d)
openssl req -x509 -newkey rsa:3072 -nodes -days 1 -subj /CN=terrain-drill \
  -keyout "$proof/key.pem" -out "$proof/cert.pem"
node apps/operator-ui/tests/restore.mjs before http://127.0.0.1:4180 "$proof/run.json"
docker compose -p "$DEMO_PROJECT" stop
python3 scripts/recovery.py backup --project "$DEMO_PROJECT" \
  --certificate "$proof/cert.pem" --output "$proof/copy.cms"
# Set EXPECTED_SHA256 from the successful backup record.
python3 scripts/recovery.py restore --project terrain-restore-check --port 4184 \
  --directory "$proof/restored" --sha256 "$EXPECTED_SHA256" \
  --input "$proof/copy.cms" --certificate "$proof/cert.pem" --key "$proof/key.pem"
node apps/operator-ui/tests/restore.mjs after http://127.0.0.1:4184 "$proof/run.json"
python3 scripts/health.py --project terrain-restore-check
```

Compare every cursor, original, thumbnail and export digest. The browser test resubmits the original start, confirms exactly two applied transitions including abort, opens replay and verifies the map and terrain at the final mission time. Also inspect the restored SQLite checkpoint and unacknowledged outbox. Record elapsed time through verified service, last recovered cursor and any observed losses. Stop the isolated project and restart the original when finished. Retain sensitive files only as authorized. For actual host recovery also validate origins, new key-authenticated network access, gateway TLS, WebSocket streaming and the applicable team or public session journey. The [delivery ledger](delivery.md) separates local acceptance evidence from outstanding operational gates.

## Rehearse a populated 0006 guest upgrade privately

Use a fresh disposable host or equivalent isolated Docker environment and the same browser workstation for all three phases. Reserve project `terrain-guest-upgrade` and gateway ports 4218 and 4518. Keep the two committed releases in sibling directories named by full revision. Use the same private state directory for the original installation and the upgrade, mounted through each release's `.local` symlink. Build all three corresponding amd64 images with the Dockerfiles and tags used by `scripts/deploy-vm.sh`. Keep them on the rehearsal engine. Do not invoke the production SSH deployment script.

Set the following parameters in the rehearsal shell. Use a host where the project, volumes, private proof directory and installation state are new. The first launch initializes dedicated temporary settings. Do not copy production credentials. Run the node commands in the candidate checkout with the pinned dependencies.

```bash
umask 077
proof=$(mktemp -d)
export VM_COMPOSE_PROJECT=terrain-guest-upgrade VM_BIND_IP=127.0.0.1
export VM_HOSTNAME=terrain.localhost VM_PUBLIC_ORIGIN=https://terrain.localhost:4518
export VM_HTTP_PORT=4218 VM_HTTPS_PORT=4518
VM_IMAGE_TAG="$BASE_SHA" python3 "$BASE_DIRECTORY/scripts/vm-demo.py" --no-build
node apps/operator-ui/tests/guest-upgrade.mjs before "$proof/guest.json"
```

1. The proof includes a temporary Secure cookie. Keep it private and finish within the 30-minute guest lifetime. The browser creates a recording with processed evidence and two applied commands, checks consecutive cursors and opens historical playback.
2. Stop the original guest stack including gateway. Use the reviewed recovery helper in the **base** release directory for an encrypted `--vm` backup with a disposable certificate. Restore to a new project with fresh volumes and a different loopback web port. Use the same isolated TLS origin by attaching a temporary Caddy container to the restored Compose network, using the restored Caddyfile, `SITE_HOST=terrain.localhost` and only loopback port 4518 mapped to 443. Run the same node command with `restore` in place of `before`. Stop this isolated gateway and restored stack.
3. On the original test volumes run `VM_IMAGE_TAG="$CANDIDATE_SHA" python3 "$CANDIDATE_DIRECTORY/scripts/vm-demo.py" --no-build`. Confirm schema 0008 and probe the dependencies. Run the node command with `upgrade`. It resumes the same session and resends the original start identity. It checks the unaltered recording, config and images, the shared report fields and the expected change to the synthetic observation label.
4. Exercise a fresh guest separately. Respect the four admissions per network per 30 minutes. Use a clean project for the complete four-journey public test if the upgraded guest already consumes one allocation. Stop the lab containers. Remove only the disposable lab state, proof, settings, images and keys under the lab's retention procedure.
