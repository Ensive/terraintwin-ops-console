#!/usr/bin/env bash
# Install a committed release over SSH. Build amd64 images off the small Droplet.
set -euo pipefail
if [[ $# != 1 || $1 == -* ]]; then
  echo "Usage: bash scripts/deploy-vm.sh deploy-user@droplet" >&2
  exit 2
fi
target=$1
cd "$(git rev-parse --show-toplevel)"
revision=$(git rev-parse HEAD)
if [[ -n $(git status --porcelain --untracked-files=normal) ]]; then
  echo "Commit the deployable changes before making release images." >&2
  exit 1
fi
base=".local/share/terraintwin"
release="$base/releases/$revision"
ssh -o BatchMode=yes "$target" "set -eu; docker info >/dev/null; docker compose version; command -v python3 >/dev/null; umask 077; mkdir -p '$release' '$base/state'"
git archive "$revision" compose.yaml deploy services scripts/vm-demo.py scripts/lock-host.sh scripts/health.py scripts/recovery.py apps/operator-ui/public/site |
  ssh "$target" "tar -xf - -C '$release' && ln -sfn '../../state' '$release/.local'"

images=()
for service in api edge web; do
  case "$service" in
    api) context=services/api; dockerfile=services/api/Dockerfile ;;
    edge) context=.; dockerfile=services/simulator-edge/Dockerfile ;;
    web) context=.; dockerfile=deploy/web.Dockerfile ;;
  esac
  image="terraintwin-vm-$service:$revision"
  docker buildx build --platform linux/amd64 --load -t "$image" -f "$dockerfile" "$context"
  images+=("$image")
done
docker image save "${images[@]}" | gzip -1 | ssh "$target" "gzip -d | docker image load"
ssh "$target" "cd '$release' && VM_IMAGE_TAG='$revision' python3 scripts/vm-demo.py --no-build"
