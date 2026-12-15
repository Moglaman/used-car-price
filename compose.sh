#!/bin/sh
set -eu
cd "$(dirname "$0")"
if docker compose version >/dev/null 2>&1; then
    exec docker compose "$@"
fi
if command -v docker-compose >/dev/null 2>&1; then
    exec docker-compose "$@"
fi
if [ "$(uname -sm)" != "Darwin arm64" ]; then
    echo "Установите Docker Compose." >&2
    exit 1
fi
bin="${TMPDIR:-/tmp}/innopolis-compose-5.8.1-$(id -u)"
digest=775ddf9cfad37b21a29dd83707481d3806c2a83ed2139bc5f19543857d341d81
if [ ! -f "$bin" ]; then
    tmp=$(mktemp "${bin}.XXXXXX")
    curl -fsSL --retry 2 -o "$tmp" https://github.com/docker/compose/releases/download/v5.8.1/docker-compose-darwin-aarch64
    printf '%s  %s\n' "$digest" "$tmp" | shasum -a 256 -c - >/dev/null
    chmod 700 "$tmp"
    mv "$tmp" "$bin"
fi
printf '%s  %s\n' "$digest" "$bin" | shasum -a 256 -c - >/dev/null
exec "$bin" "$@"
