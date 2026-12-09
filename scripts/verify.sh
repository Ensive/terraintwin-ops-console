#!/usr/bin/env bash
# Independent acceptance stack. Existing demo data and ports stay available.
set -euo pipefail
export DEMO_PORT=${VERIFY_PORT:-4181}
compose=(docker compose -p terraintwin-verify -f "$PWD/compose.yaml")
trap 'if [[ $? != 0 ]]; then "${compose[@]}" logs --tail=100 init api objects web; fi; "${compose[@]}" down -v' EXIT
"${compose[@]}" up --build -d
endpoint=$("${compose[@]}" port web 80)
python3 scripts/ready.py "$endpoint"
"${compose[@]}" run --rm --no-deps -T \
  -v "$PWD/services/simulator-edge:/project/services/simulator-edge:ro" \
  -v "$PWD/apps/operator-ui/public/site:/project/apps/operator-ui/public/site:ro" \
  -v "$PWD/integrations/ros2:/project/integrations/ros2:ro" \
  -e RUN_INTEGRATION=1 api sh -ec '
    uv sync --frozen
    ruff check app tests migrations
    pytest -q
    pytest -q -p no:cacheprovider /project/services/simulator-edge/tests
    pytest -q -p no:cacheprovider /project/integrations/ros2/tests
  '
cd apps/operator-ui
if [[ "${CI:-}" == true || ! -x node_modules/.bin/vite ]] || ! npm ls --depth=0 >/dev/null; then
  npm ci
fi
npm run lint
npm run build
npm test
STORYBOOK_DISABLE_TELEMETRY=1 npm run build-storybook -- --quiet
DEMO_URL="http://$endpoint" npm run e2e
