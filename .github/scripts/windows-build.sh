#!/usr/bin/env bash
# Executed as root inside a fresh Ubuntu WSL 2 distribution on the Windows runner.
set -euo pipefail

export DEBIAN_FRONTEND=noninteractive
apt-get update -qq
apt-get install -y --no-install-recommends docker.io docker-compose-v2 docker-buildx
if ! docker info >/dev/null 2>&1; then
  nohup dockerd >/tmp/calculator-dockerd.log 2>&1 </dev/null &
  for attempt in {1..30}; do
    if docker info >/dev/null 2>&1; then break; fi
    sleep 1
  done
  if ! docker info >/dev/null; then
    cat /tmp/calculator-dockerd.log
    exit 1
  fi
fi

uname -sr
docker version
docker build .
docker compose up -d --wait --wait-timeout 90

# A live foreground WSL command keeps the distribution and port forwarding active.
exec docker compose wait calculator
