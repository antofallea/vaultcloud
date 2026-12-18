#!/usr/bin/env bash
set -euo pipefail

# Sync updated VaultCloud WireGuard peers into active /etc/wireguard/wg0.conf without dropping connections
# Run with: sudo ./vpn/sync-wg-config.sh

if [[ "${EUID}" -ne 0 ]]; then
  echo "[!] Esegui questo script come root: sudo $0"
  exit 1
fi

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PROJECT_DIR="$(cd "${SCRIPT_DIR}/.." && pwd)"
VENV_PY="${PROJECT_DIR}/server/.venv/bin/python"

PYTHONPATH="${PROJECT_DIR}/server" "${VENV_PY}" -c "
from app.vpn import write_local_server_wg_conf
from app.config import get_config_manager
p = write_local_server_wg_conf()
cfg = get_config_manager().config
print('IFACE=' + cfg.vpn.interface_name)
print('CONF=' + str(p))
" > /tmp/vc_wg_sync.$$

source /tmp/vc_wg_sync.$$
rm -f /tmp/vc_wg_sync.$$

install -d -m 700 /etc/wireguard
install -m 600 "${CONF}" "/etc/wireguard/${IFACE}.conf"

if ip link show "${IFACE}" >/dev/null 2>&1; then
  # Live zero-downtime peer sync using wg-quick strip
  wg syncconf "${IFACE}" <(wg-quick strip "${IFACE}")
  echo "[+] Peer WireGuard sincronizzati a caldo su ${IFACE}."
else
  wg-quick up "${IFACE}"
  echo "[+] Interfaccia ${IFACE} avviata."
fi

wg show "${IFACE}"
