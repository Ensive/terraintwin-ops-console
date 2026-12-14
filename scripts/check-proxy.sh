#!/usr/bin/env bash
# Exercise the release image on container loopback. A tiny burst makes this
# deterministic with three ordinary reads and no external network or services.
set -euo pipefail
image=${1:?pass the web image ID}
for mode in public local; do
  docker run --rm -i --network none -e TERRAIN_WEB_MODE="$mode" "$image" sh -eu <<'PROBE'
/docker-entrypoint.sh nginx -t
conf=/etc/nginx/conf.d/default.conf
sed -i -e 's/rate=30r\/s/rate=1r\/m/' -e 's/burst=60 /burst=1 /' \
       -e 's/set \$api_upstream api:8000/set $api_upstream 127.0.0.1:8000/' "$conf"
echo 'server { listen 127.0.0.1:8000; access_log off; return 200 "fixture"; }' >/etc/nginx/conf.d/fixture.conf
# Capture the effective server access_log without changing its configured format.
rm /var/log/nginx/access.log
touch /var/log/nginx/access.log
nginx
check() {
  path=$1 expected=$2
  status=$(curl --silent --show-error --noproxy '*' --max-time 5 \
    --dump-header /tmp/probe.headers --output /tmp/probe.body --write-out '%{http_code}' \
    "http://127.0.0.1$path")
  if [ "$status" != "$expected" ]; then
    echo "$TERRAIN_WEB_MODE $path expected HTTP $expected, received $status" >&2
    cat /tmp/probe.headers /tmp/probe.body >&2
    exit 1
  fi
  if [ "$expected" = 200 ] && [ "$(cat /tmp/probe.body)" != fixture ]; then
    echo "$TERRAIN_WEB_MODE $path did not reach the API fixture" >&2
    exit 1
  fi
  if [ "$expected" = 429 ] && ! grep -Eiq '^Retry-After:[[:space:]]*1[[:space:]]*$' /tmp/probe.headers; then
    echo "$TERRAIN_WEB_MODE $path missing the expected Retry-After header" >&2
    cat /tmp/probe.headers >&2
    exit 1
  fi
}
check '/api/health' 200
check '/api/budget?private_marker=yes' 200
check '/api/budget' 200
if [ "$TERRAIN_WEB_MODE" = public ]; then check '/api/budget' 429; else check '/api/budget' 200; fi
check '/api/health' 200
grep -q 'GET status=200' /var/log/nginx/access.log
if grep -Eq '127\.0\.0\.1|private_marker|/api/' /var/log/nginx/access.log; then
  echo 'A routine access record included the address or request target' >&2
  exit 1
fi
echo "$TERRAIN_WEB_MODE proxy passed"
PROBE
done
