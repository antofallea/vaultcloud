#!/usr/bin/env bash
set -euo pipefail

# VaultCloud - Automated WireGuard VPN Server Setup
# Run with: sudo ./vpn/setup-wireguard.sh

if [[ "${EUID}" -ne 0 ]]; then
  echo "[!] Esegui questo script come root: sudo $0"
  exit 1
fi

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PROJECT_DIR="$(cd "${SCRIPT_DIR}/.." && pwd)"
VENV_PY="${PROJECT_DIR}/server/.venv/bin/python"

echo "=== VaultCloud WireGuard VPN Setup ==="

# 1. Install wireguard-tools and iptables if missing
if ! command -v wg >/dev/null 2>&1 || ! command -v wg-quick >/dev/null 2>&1; then
  echo "[*] Installazione wireguard-tools e iptables..."
  apt-get update -qq
  DEBIAN_FRONTEND=noninteractive apt-get install -y wireguard wireguard-tools iptables qrencode
else
  echo "[+] wireguard-tools già installato."
fi

# 2. Ensure WireGuard server keys and wg0.conf are generated from VaultCloud config
echo "[*] Generazione configurazione WireGuard da VaultCloud..."
PYTHONPATH="${PROJECT_DIR}/server" "${VENV_PY}" -c "
from app.vpn import ensure_server_keys, write_local_server_wg_conf
from app.config import get_config_manager
ensure_server_keys()
p = write_local_server_wg_conf()
cfg = get_config_manager().config
print('IFACE=' + cfg.vpn.interface_name)
print('PORT=' + str(cfg.vpn.listen_port))
print('CLOUD_PORT=' + str(cfg.server.port))
print('CONF=' + str(p))
" > /tmp/vc_wg_env.$$

source /tmp/vc_wg_env.$$
rm -f /tmp/vc_wg_env.$$

# 3. Enable IPv4 forwarding persistently
echo "[*] Abilitazione IPv4 forwarding..."
cat >/etc/sysctl.d/99-vaultcloud-wireguard.conf <<EOF
net.ipv4.ip_forward=1
EOF
sysctl -p /etc/sysctl.d/99-vaultcloud-wireguard.conf >/dev/null

# 4. Install /etc/wireguard/<iface>.conf with strict permissions
install -d -m 700 /etc/wireguard
install -m 600 "${CONF}" "/etc/wireguard/${IFACE}.conf"
echo "[+] Installato /etc/wireguard/${IFACE}.conf"

# 5. Open WireGuard UDP port in UFW if active
if command -v ufw >/dev/null 2>&1 && ufw status | grep -q "Status: active"; then
  echo "[*] Configurazione firewall UFW (UDP ${PORT} e porta cloud ${CLOUD_PORT} su ${IFACE})..."
  ufw allow "${PORT}/udp" comment "VaultCloud WireGuard VPN" >/dev/null
  ufw allow in on "${IFACE}" to any port "${CLOUD_PORT}" proto tcp comment "VaultCloud over VPN" >/dev/null
fi

# 6. Start and enable wg-quick@<iface>
echo "[*] Avvio servizio WireGuard wg-quick@${IFACE}..."
systemctl enable "wg-quick@${IFACE}" >/dev/null 2>&1 || true
if ip link show "${IFACE}" >/dev/null 2>&1; then
  wg-quick down "${IFACE}" || true
fi
wg-quick up "${IFACE}"

echo ""
echo "=== WireGuard ATTIVO! ==="
wg show "${IFACE}"
echo ""
echo "Ricorda: per collegarti da fuori casa (rete 4G/5G), apri la porta UDP ${PORT}"
echo "sul router verso l'IP locale di questo PC (Port Forwarding UDP ${PORT} -> questo PC)."
echo "Quando aggiungi o rimuovi dispositivi dall'app, applica le modifiche con:"
echo "  sudo ${SCRIPT_DIR}/sync-wg-config.sh"
