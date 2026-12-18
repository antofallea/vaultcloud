#!/usr/bin/env bash
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PROJECT_DIR="$(cd "${SCRIPT_DIR}/.." && pwd)"
SERVER_DIR="${PROJECT_DIR}/server"
VENV_PY="${SERVER_DIR}/.venv/bin/python"

if [[ ! -x "${VENV_PY}" ]]; then
  echo "[!] Ambiente virtuale non trovato in ${VENV_PY}"
  exit 1
fi

cd "${SERVER_DIR}"

read -r HOST PORT HTTPS CERT KEY < <(
  PYTHONPATH="${SERVER_DIR}" "${VENV_PY}" -c "
from app.config import get_config_manager
s = get_config_manager().config.server
print(s.host, s.port, int(s.https_enabled), s.tls_cert_path or '-', s.tls_key_path or '-')
"
)

ARGS=(app.main:app --host "${HOST}" --port "${PORT}" --proxy-headers)
if [[ "${HTTPS}" == "1" && "${CERT}" != "-" && "${KEY}" != "-" && -f "${CERT}" && -f "${KEY}" ]]; then
  echo "[*] Avvio VaultCloud in HTTPS su https://${HOST}:${PORT}"
  ARGS+=(--ssl-certfile "${CERT}" --ssl-keyfile "${KEY}")
else
  echo "[*] Avvio VaultCloud su http://${HOST}:${PORT}"
fi

exec "${SERVER_DIR}/.venv/bin/uvicorn" "${ARGS[@]}"
