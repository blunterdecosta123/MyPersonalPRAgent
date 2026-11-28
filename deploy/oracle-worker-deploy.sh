#!/usr/bin/env bash
set -Eeuo pipefail

image_ref="${1:?usage: oracle-worker-deploy.sh IMAGE_REF}"
container_name="personal-github-agent-arq"
env_file="/etc/personal-github-agent/worker.env"

if [[ ! -r "$env_file" ]]; then
  echo "Worker environment file is missing or unreadable: $env_file" >&2
  exit 1
fi

docker rm --force "$container_name" >/dev/null 2>&1 || true
docker run \
  --detach \
  --name "$container_name" \
  --restart unless-stopped \
  --env-file "$env_file" \
  "$image_ref" \
  arq app.workers.queue.WorkerSettings

echo "ARQ worker is running image $image_ref"
