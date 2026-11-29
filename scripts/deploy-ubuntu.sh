#!/usr/bin/env bash
set -euo pipefail

cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.."

if [[ ! -r /etc/os-release ]]; then
    echo "Скрипт предназначен для Ubuntu." >&2
    exit 1
fi
source /etc/os-release
if [[ "${ID:-}" != ubuntu ]]; then
    echo "Скрипт предназначен для Ubuntu." >&2
    exit 1
fi

as_root() {
    if (( EUID == 0 )); then
        "$@"
    else
        sudo "$@"
    fi
}

if ! command -v dockerd >/dev/null || ! as_root docker compose version >/dev/null 2>&1 || ! as_root docker buildx version >/dev/null 2>&1; then
    echo "Установка Docker Engine, Buildx и Docker Compose"
    as_root apt-get update
    as_root apt-get install -y --no-remove ca-certificates curl
    as_root install -m 0755 -d /etc/apt/keyrings
    as_root curl -fsSL --retry 3 https://download.docker.com/linux/ubuntu/gpg -o /etc/apt/keyrings/docker.asc
    as_root chmod 0644 /etc/apt/keyrings/docker.asc

    as_root tee /etc/apt/sources.list.d/docker.sources >/dev/null <<EOF
Types: deb
URIs: https://download.docker.com/linux/ubuntu
Suites: ${UBUNTU_CODENAME:-$VERSION_CODENAME}
Components: stable
Architectures: $(dpkg --print-architecture)
Signed-By: /etc/apt/keyrings/docker.asc
EOF

    as_root apt-get update
    as_root apt-get install -y --no-remove docker-ce docker-ce-cli containerd.io docker-buildx-plugin docker-compose-plugin
fi

as_root systemctl enable --now docker
as_root docker compose config --quiet
as_root docker compose pull db
as_root docker compose build --pull web
if ! as_root docker compose up -d --wait --wait-timeout 120; then
    as_root docker compose logs --tail=30
    exit 1
fi

echo "КофеСмена запущена на http://127.0.0.1:8000"
