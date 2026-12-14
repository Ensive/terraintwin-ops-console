# Supervised inspection teams

Team mode is opt-in. The public deployment keeps its [temporary anonymous workspaces](PUBLIC.md). Use a dedicated hostname, TLS certificate, Docker project, volumes, S3 identity and signing keys for a team installation. Keep the application, source endpoints, database and bucket private behind Caddy. Migration 0007 adds the identity tables and a nullable session foreign key. Upgrade to the current head before starting the matching API.

## Provider and access

The built-in PostgreSQL provider issues a random 32-byte bearer credential per account. The application stores an HMAC-SHA256 digest under a separate installation key. The permanent actor ID is a UUID. A trusted administrator maps this ID to a unique named person and grants one role per workspace. The sign-in form sends the credential once in an Authorization header over HTTPS. Browsers receive a signed Secure, HttpOnly, SameSite=Strict cookie. Keep credentials in an approved password manager. Anyone possessing a credential can sign in as its owner. This provider does not implement SSO or MFA.

| Capability in assigned workspace | Viewer | Operator | Reviewer |
|---|---|---|---|
| Inspect missions, runs, live streams, replay, diagnostics, media and exports | Yes | Yes | Yes |
| Create missions, revise plans, start runs, change scenarios | No | Yes | No |
| Request commands, decide follow-up, attach inspection evidence | No | Yes | No |
| Mark a finding reviewed or reopen it | No | No | Yes |
| Issue credentials or change membership over the application API | No | No | No |

Team sessions expire after 30 minutes without renewal. Each browser may operate one workspace at a time. Sign out before switching workspaces. A role replacement or revocation deletes every affected session transactionally. A credential rotation invalidates all sessions of that actor. Access checks include direct object URLs, exports and every WebSocket page, including idle checks. An already authorized response can be in flight. A command awaiting dispatch is rejected if the originating session expires or is revoked. An already delivered effect still requires a simulator receipt. Historical mode disables writes for that session.

Team responses use private no-store headers. The dashboard rechecks identity every five seconds and on visibility changes, and unloads on failure. Team history stays in memory with no IndexedDB replay fallback. Revocation cannot recall copies already downloaded or exported. Require managed devices and restrict access to exported files.

## Configure and operate

Use `deploy/team.compose.yaml` **after** the VM overlay with the same project and saved settings for all commands. Provision fresh private VM settings using the same generator as `scripts/vm-demo.py`. Do not run that public launcher against team data. Set these additional values in the protected settings file.

- `VM_HOSTNAME` is the approved team hostname. `VM_PUBLIC_ORIGIN` is its exact HTTPS origin without a trailing slash. The overlay supplies `ALLOWED_ORIGINS`.
- Generate independent random 32-byte values encoded as hex for `TEAM_KEY`, `EDGE_TOKEN` and `SESSION_SECRET`. The overlay sets `DEMO_MODE=team` and `TEAM_PROVIDER=postgres`. Missing provider, key or secure origin blocks startup.
- Use matching preloaded VM images and private S3 configuration. Retain the Caddy edge-path denial and public-facing rate limits. Only the private deterministic source can service team runs. ROS and Gazebo remain local.
- In the private API container, use the commands below. Transfer the one-time output of `issue` to the intended person through a confidential channel. Never paste the credential in a tracker, recording, browser address or shell argument.

```sh
python -m app.team issue alex
python -m app.team grant alex team-north operator
python -m app.team grant alex team-south viewer
python -m app.team revoke alex team-north
```

Running `issue` again for the same name rotates the credential and preserves the actor and grants. Never reuse an account name for another person. Revoke all assignments on departure. Grant replacement invalidates the previous sessions even if the role is unchanged. Review authorized assignments with `SELECT name,id,workspace,role FROM team_actor JOIN team_membership ON actor=id` in the private database. Operators see UUIDs in command and decision histories. Database administrators can inspect identity mappings, plan audit, reviews and all activity, and can alter the database. Host administrators and backup custodians with decryption access can read all workspaces. Audit data is operational evidence without tamper protection.

Team mission data, media, grants and audit rows remain until an administrator archives or removes them under an agreed policy. Session expiry is independent. Expired team session rows are collected on subsequent successful sign-in. Guest cleanup targets only guest quota rows. See [retention and recovery proposals](../../docs/recovery.md). Before a pilot, approve the identity provider, assign the named administrator and account roster, confirm the hostname and secure settings, review the limits and agree retention. Public production has no team provider configured.

## Disposable HTTPS rehearsal

Run in a separate local checkout with Docker, Compose and Chrome. Use a fresh project named `terrain-team-drill`. The profile binds Caddy to loopback on 4496 and uses a local certificate trusted only for this browser test. The browser test provisions disposable credentials in process memory.

```bash
umask 077
mkdir -p .local/team
python3 - <<'PY'
import secrets
with open(".local/team/env","x") as f:
    print("VM_PUBLIC_ORIGIN=https://terrain.localhost:4496", file=f)
    print("VM_HOSTNAME=terrain.localhost", file=f)
    for name in ("EDGE_TOKEN","SESSION_SECRET","TEAM_KEY"):
        print(name + "=" + secrets.token_hex(32), file=f)
PY
team=(docker compose -p terrain-team-drill --env-file .local/team/env -f compose.yaml -f deploy/team.compose.yaml -f deploy/team-test.yaml)
"${team[@]}" up --build --wait --wait-timeout 240
(cd apps/operator-ui && node tests/team.mjs)
python3 scripts/health-drill.py
"${team[@]}" stop
```

The standard `make verify` suite separately covers session expiry, direct links, workspace boundaries, revocation of established sockets and command delivery, concurrent sessions and public guest behavior with PostgreSQL and S3. Rehearse the public profile with the operator journeys in [DigitalOcean operations](../../docs/digitalocean.md).
