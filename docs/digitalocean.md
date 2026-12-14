# DigitalOcean production

The production hostname is `terrain.ensive.dev`. A single persistent x86-64 Ubuntu Droplet runs Caddy, the compiled web application, FastAPI, PostgreSQL/PostGIS, SeaweedFS, the media worker and the simulator. The browser uses its own HTTPS origin for HTTP, downloads and WebSockets. Vercel hosts a separate recorded preview for pull requests. The ROS and Gazebo profiles stay off the public instance.

The local HTTPS rehearsal of revision `b4ab8fc` migrated a fresh database to 0005 and passed both browser journeys in 14.7 seconds. Ten Docker samples across the seven running service containers ranged from 261 to 376 MiB during the journey. These measurements exclude the OS and Docker daemon and cover a single operator. A 1 GiB Basic Droplet with off-host image builds is the initial sizing recommendation. Check memory, free disk and response times again on the actual VM. [Public operating limits](../services/api/PUBLIC.md)

## Release status on December 12, 2026

The live stack served hardening revision `099bf4b` and reported schema 0006. [PR 11](https://github.com/Ensive/terraintwin-ops-console/pull/11) remains under review. The schema 0008 [application candidate](delivery.md) needs its own review, verified recovery point and rollout. Keep Vercel limited to DNS and the separate recorded preview.

## Live deployment verified December 9, 2026

The public hostname resolves to the London Droplet `terraintwin-prod` at `188.166.153.191`. DigitalOcean supplied one Regular Basic 1 vCPU / 1 GiB / 25 GiB instance at a base price of $6/month. Vercel hosts the DNS zone. Caddy obtained the public Let's Encrypt certificate on the Droplet. The running images were built from `8121c9722d38fc9ca10ac9fb8dfcb3441061a345`, the head of the merged deployment PR. [Live console](https://terrain.ensive.dev) · [Deployment PR](https://github.com/Ensive/terraintwin-ops-console/pull/1)

An external client validated HTTPS and received a healthy schema 0005. Both Playwright journeys passed on the actual public URL in 17.0 seconds, including route revision, applied commands, two observed assets, split terrain, image upload and review, abort, replay, export, and the mobile keyboard path. A separate two-browser check verified cookies, reload continuity, private mission/run reads and the blocked public edge endpoint. The exact-SHA PR preview passed its authenticated Chromium walkthrough after the GitHub publisher deployed it. [Readiness](https://terrain.ensive.dev/api/ready) · [Acceptance run](https://github.com/Ensive/terraintwin-ops-console/actions/runs/48314113799) · [Preview publisher](https://github.com/Ensive/terraintwin-ops-console/actions/runs/48314754322)

## Provision and deploy

1. Use a Basic Regular x86-64 Droplet. Select the approved monthly price and region. Ubuntu with Docker Engine and Compose v2.24.4 or newer is required for the `!reset` port override. The inexpensive instance serves prebuilt images. Local verification, image builds and browser benchmarks run elsewhere.
2. Select Ubuntu 24.04 x64 and attach your SSH public key at creation. Use the supplied cloud-init as user data. It installs Docker, Compose and UFW, copies the provisioned public key to the `terrain` deployment user, disables root and password SSH, bounds Docker logs and enables 1 GiB swap on small instances. Wait for `cloud-init status --wait` and verify a fresh `terrain` login. Its Docker group membership is root-equivalent. Host firewall activation is a separate maintenance operation for an administrator with a verified recovery console and operator network prefix. [Cloud-init](../deploy/droplet-cloud-init.yaml)
3. Keep the existing Vercel nameservers for `ensive.dev`. Set the **terrain** A record to the Droplet’s public IPv4. Remove conflicting records for this hostname only after verifying ownership and destination. Caddy uses this DNS name and the open HTTP/HTTPS ports to obtain and renew its certificate. No Vercel project alias is needed.
4. From a clean checkout of the intended release on a machine with Docker Buildx and SSH access, run:

   ```bash
   bash scripts/deploy-vm.sh deploy-user@droplet
   ```

   The command builds Linux/amd64 release images on the deployment workstation, loads them on the Droplet, runs the database migration and seed, and waits for Compose startup. The remote release path is `~/.local/share/terraintwin/releases/<commit>`. Private settings live in the sibling `state/vm` directory. First startup creates independent database, S3, signing and source credentials. Subsequent releases reuse the files. Back them up alongside the volumes.

5. From outside the Droplet check `https://terrain.ensive.dev/api/ready`. Expect schema 0008 only after this release. Follow the [coordinated upgrade and rollback](operations.md#release-and-rollback), including the pre-deployment recovery check. The earlier 0005 rollback instructions apply only to the 0006 release.

   Run the following from the checked-out project with Chrome and the pinned UI dependencies installed:

   ```bash
   DEMO_URL=https://terrain.ensive.dev npm --prefix apps/operator-ui run e2e -- tests/journey.spec.ts
   ```

   This creates test data in an anonymous visitor workspace and exercises route editing, commands, observed telemetry, media upload, replay and export. Check the browser’s certificate, the real WebSocket connection and a second independent browser session. A successful DNS lookup alone cannot verify the application.

## Optional host access configuration

Track the production operator CIDR, recovery-console rehearsal and new SSH login check in [issue #10](https://github.com/Ensive/terraintwin-ops-console/issues/10).

The application deploy ships a copy of [lock-host.sh](../scripts/lock-host.sh) in the release. It does not execute it. The operator's access CIDR must be known, and this work requires a separate maintenance session. On a new or existing Droplet, open the **DigitalOcean Recovery Console** and verify a root login independent of SSH. DigitalOcean documents how to establish a console password on a key-only Droplet. The normal browser Droplet Console uses SSH and is unsuitable for this recovery path. [Recovery Console instructions](https://docs.digitalocean.com/products/droplets/how-to/recovery/recovery-console/)

1. Establish a fresh `terrain` SSH connection from the intended IPv4 network and keep it open. On the trusted workstation obtain the full deployed Git revision and run `git show FULL_REVISION:scripts/lock-host.sh | shasum -a 256`, substituting that revision. Keep the expected digest.
2. In the root recovery console, install UFW if the original image predates the new cloud-init (`apt-get update && apt-get install -y ufw`). Copy the shipped script into root-controlled storage with `install -m 0700 /home/terrain/.local/share/terraintwin/releases/FULL_REVISION/scripts/lock-host.sh /root/terraintwin-lock-host.sh`. Compare `sha256sum /root/terraintwin-lock-host.sh` with the workstation digest before execution.
3. Run `bash /root/terraintwin-lock-host.sh OPERATOR_IPV4_CIDR` with the actual prefix, for example a single operator's public IPv4 address with /32. The script validates the prefix, both UFW rule files, the deployment user's key and SSH settings, saves the old policy under /var/backups, and applies a managed rule for new SSH connections. The IPv4 prefix can initiate SSH, IPv6 SSH is blocked, and existing sessions continue. UFW permits HTTP and HTTPS and retains unrelated rules and host defaults. Inspect the active packet rules with `ufw show raw`. The current Compose deployment publishes only Caddy's web ports.
4. From the workstation, start a **new** `ssh -o ControlMaster=no -o ControlPath=none terrain@DROPLET_IP id -un` and verify the HTTPS application. Type `CONFIRM` in the recovery console only after these both succeed. An error, disconnect, declined confirmation or expiry of the 180-second prompt restores the saved policy. If the machine or script stops abruptly, run the exact `--restore` command printed before application in the recovery console. Keep that backup until subsequent access checks pass. Avoid concurrent changes to UFW during this operation.

## Operate

From the deployed release directory, inspect containers with `docker compose -p terraintwin-vm ps -a`. Inspect logs with `docker compose -p terraintwin-vm logs --tail 100 api worker edge` and `docker logs terraintwin-vm-gateway-1`. Watch free disk, container memory, edge liveness and worker progress, especially on the lowest priced instances.

The edge migrates the ownership of its existing SQLite database and SQLite sidecars before running as UID 10001. Its checkpoint and unacknowledged queue survive an upgrade. Inspect its local diagnostic view with `docker compose -p terraintwin-vm exec --user 10001:10001 edge python main.py debug`.

Ordinary restarts preserve the three application volumes and Caddy's certificate data. Before upgrading, take a coherent backup during a write pause, including the database, object store, edge queue and private settings. A restore needs the matching release and credentials. Use the previous release images only with a compatible database schema. Never run the local demo reset command against the production project. [VM launcher](../scripts/vm-demo.py) · [Compose overlay](../deploy/vm.compose.yaml) · [Preview deployment](vercel-pr-previews.md)

## Access change proposal for issue 10

Read-only inspection on 12 December found no DigitalOcean firewall attached to the terrain Droplet. The deployment account authenticated with a key, has one authorized-key line, belongs to the Docker group and can inspect running containers. Treat it as a host administrator. Noninteractive sudo could not inspect UFW or effective sshd settings. Readable files include a root-login allowance and password and keyboard-interactive denials. A restricted drop-in prevents concluding effective policy from those files. Verify it from the independent console with `sshd -T` including applicable Match contexts, `ufw status verbose` and `ufw show raw`. Record only conclusions in public evidence. No network or SSH settings were changed.

Propose a 30-minute session on 19 December 2026 at 10:00 UTC, conditional on owner agreement and a successful rehearsal. Keep public TCP 80/443 and current egress. Permit new TCP 22 only from the owner's approved stable VPN egress IPv4 /32. Use a fixed office /32 instead if that is the normal administration path. Avoid authorizing an entire ISP range for a dynamic address. The shipped host script drops new IPv6 SSH, so do not apply it where IPv6 administration or multiple prefixes are needed. Prepare and rehearse a separately reviewed dual-stack or multiple-source rule in that case. An IPv6 /128 matches one address. Check the [provider firewall rules](https://docs.digitalocean.com/products/networking/firewalls/how-to/configure-rules/) independently from the host rules.

Before scheduling, privately inventory operators and approved key fingerprints, egress stability and VPN fallback, IPv6 requirements, primary and alternate recovery custodians and their ability to reach the provider account during a lockout. Keep separate named keys and recovery copies in owner-controlled storage. For rotation add the replacement first, verify a new connection without multiplexing, then remove the superseded line and retest. For a network change retain an existing session, rehearse and approve the replacement source first, switch through the recovery console and verify the new connection before closing the old one.

Rehearse on an explicitly authorized disposable Droplet with equivalent Ubuntu, UFW and Docker policy. Establish independent console credentials as described in the [Recovery Console guide](https://docs.digitalocean.com/products/droplets/how-to/recovery/recovery-console/). Confirm console access with SSH unavailable on the disposable host. From the console perform the four steps above once with cancellation and once with confirmation, verify another source cannot initiate SSH, exercise explicit restore, and compare the prior effective rules including unrelated rules. Check the deployment account with `id -nG` and `docker ps`. Save elapsed times and a redacted pass/fail log. Prior local Ubuntu tests in PR 11 do not demonstrate this recovery path.

In production retain both sessions and the console. After a successful new key login, verify HTTPS readiness and a new private guest's WebSocket telemetry, applied Start and Abort, media and replay. Use the recovery command immediately on any failed check. Record the UTC window, tested image and schema, new login result, service results, restore outcome if invoked and custody confirmation. As of this inspection the disposable provider rehearsal, owner inventory, prefix and window approval and live change are pending.
