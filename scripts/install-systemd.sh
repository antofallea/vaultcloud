#!/usr/bin/env bash
set -euo pipefail

# Install VaultCloud as a systemd service running automatically on boot
# Run with: sudo ./scripts/install-systemd.sh

if [[ "${EUID}" -ne 0 ]]; then
  echo "[!] Esegui come root: sudo $0"
  exit 1
fi

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PROJECT_DIR="$(cd "${SCRIPT_DIR}/.." && pwd)"
RUN_USER="${SUDO_USER:-$(whoami)}"

cat >/etc/systemd/system/vaultcloud.service <<EOF
[Unit]
Description=VaultCloud Personal Cloud Server
After=network-online.target
Wants=network-online.target

[Service]
Type=simple
User=${RUN_USER}
WorkingDirectory=${PROJECT_DIR}/server
ExecStart=${PROJECT_DIR}/scripts/start-cloud.sh
Restart=always
RestartSec=3
Environment=PYTHONUNBUFFERED=1

[Install]
WantedBy=multi-user.target
EOF

systemctl daemon-reload
systemctl enable --now vaultcloud.service
systemctl status vaultcloud.service --no-pager
