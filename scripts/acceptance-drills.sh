#!/usr/bin/env bash
# Only run in an empty checkout on the ephemeral PR runner. No production settings or backups.
set -euo pipefail
[[ ${GITHUB_ACTIONS:-} == true && ${DRILL_HOST:-} == github-hosted && ! -e .local ]] || exit 2
umask 077
root=$PWD
work=$(mktemp -d)
export DEMO_PORT=4196
stack=(docker compose -p terrain-delivery -f compose.yaml)
echo "Integrated release $(git rev-parse HEAD)"
npm ci --prefix apps/operator-ui
python3 scripts/test_recovery.py
make demo DEMO_PROJECT=terrain-delivery
python3 scripts/health.py --project terrain-delivery
(
  cd apps/operator-ui
  DRILL_PROJECT=terrain-delivery node tests/degradation-drill.mjs
  node tests/visible-seek.mjs
  node tests/restore.mjs before http://127.0.0.1:4196 "$work/check.json"
)
"${stack[@]}" stop
openssl req -x509 -newkey rsa:3072 -nodes -keyout "$work/key.pem" -out "$work/cert.pem" -subj '/CN=disposable-restore' -days 1 2>/dev/null
python3 scripts/recovery.py backup --project terrain-delivery --certificate "$work/cert.pem" --output "$work/cold.cms"
checksum=$(sha256sum "$work/cold.cms" | cut -d' ' -f1)
start=$SECONDS
python3 scripts/recovery.py restore --project terrain-restore-ci --directory "$work/isolated" --port 4184 --certificate "$work/cert.pem" --key "$work/key.pem" --input "$work/cold.cms" --sha256 "$checksum"
python3 scripts/health.py --project terrain-restore-ci
node apps/operator-ui/tests/restore.mjs after http://127.0.0.1:4184 "$work/check.json"
echo "Restore through health checks and browser playback took $((SECONDS-start)) seconds"
(cd "$work/isolated/release" && DEMO_PORT=4184 docker compose -p terrain-restore-ci -f compose.yaml -f recovery.json stop)
mkdir -p .local/team
{
  echo VM_PUBLIC_ORIGIN=https://terrain.localhost:4496
  echo VM_HOSTNAME=terrain.localhost
  for key in EDGE_TOKEN SESSION_SECRET TEAM_KEY; do
    echo "$key=$(openssl rand -hex 32)"
  done
} > .local/team/env
team=(docker compose -p terrain-team-drill --env-file .local/team/env -f compose.yaml -f deploy/team.compose.yaml -f deploy/team-test.yaml)
"${team[@]}" up --build --wait --wait-timeout 240
node apps/operator-ui/tests/team.mjs
python3 scripts/health-drill.py
"${team[@]}" stop
VM_COMPOSE_PROJECT=terrain-guest-delivery VM_IMAGE_TAG=delivery VM_BIND_IP=127.0.0.1 VM_HOSTNAME=terrain.localhost VM_HTTP_PORT=4197 VM_HTTPS_PORT=4497 VM_PUBLIC_ORIGIN=https://terrain.localhost:4497 python3 scripts/vm-demo.py
DEMO_URL=https://terrain.localhost:4497 npm --prefix "$root/apps/operator-ui" run e2e -- journey.spec.ts site-packs.spec.ts
