#!/usr/bin/env bash
set -euo pipefail

# Generate a self-signed TLS certificate valid for localhost, LAN IP, and WireGuard VPN IP (10.88.0.1)

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PROJECT_DIR="$(cd "${SCRIPT_DIR}/.." && pwd)"
CERT_DIR="${PROJECT_DIR}/certs"
VENV_PY="${PROJECT_DIR}/server/.venv/bin/python"

mkdir -p "${CERT_DIR}"

LAN_IP="$(ip route get 1.1.1.1 2>/dev/null | awk '{for(i=1;i<=NF;i++) if($i=="src") print $(i+1)}' || echo "127.0.0.1")"
VPN_IP="$(PYTHONPATH="${PROJECT_DIR}/server" "${VENV_PY}" -c "from app.config import get_config_manager; print(get_config_manager().config.vpn.server_ip)" 2>/dev/null || echo "10.88.0.1")"

SAN="DNS:localhost,IP:127.0.0.1,IP:${LAN_IP},IP:${VPN_IP}"
echo "[*] Generazione certificato TLS con SAN: ${SAN}"

openssl req -x509 -newkey rsa:4096 -sha256 -days 825 -nodes \
  -keyout "${CERT_DIR}/vaultcloud.key" \
  -out "${CERT_DIR}/vaultcloud.crt" \
  -subj "/CN=VaultCloud" \
  -addext "subjectAltName=${SAN}"

chmod 600 "${CERT_DIR}/vaultcloud.key"
chmod 644 "${CERT_DIR}/vaultcloud.crt"

PYTHONPATH="${PROJECT_DIR}/server" "${VENV_PY}" -c "
from app.config import get_config_manager
get_config_manager().update({
    'server': {
        'https_enabled': True,
        'tls_cert_path': '${CERT_DIR}/vaultcloud.crt',
        'tls_key_path': '${CERT_DIR}/vaultcloud.key',
    }
})
"

echo "[+] Certificato generato e HTTPS abilitato in config.json!"
echo "    Cert: ${CERT_DIR}/vaultcloud.crt"
echo "    Key:  ${CERT_DIR}/vaultcloud.key"
