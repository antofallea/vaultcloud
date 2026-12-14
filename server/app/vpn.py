from __future__ import annotations

import base64
import io
import ipaddress
import os
import secrets
import subprocess
from pathlib import Path
from typing import Any

import qrcode
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.x25519 import X25519PrivateKey

from app.config import BASE_DIR, detect_local_ip, get_config_manager
from app.database import get_db


def generate_wireguard_keypair() -> tuple[str, str]:
    """Generate a standard WireGuard X25519 (private_key_b64, public_key_b64) pair in pure Python."""
    priv = X25519PrivateKey.generate()
    pub = priv.public_key()
    priv_bytes = priv.private_bytes(
        encoding=serialization.Encoding.Raw,
        format=serialization.PrivateFormat.Raw,
        encryption_algorithm=serialization.NoEncryption(),
    )
    pub_bytes = pub.public_bytes(
        encoding=serialization.Encoding.Raw,
        format=serialization.PublicFormat.Raw,
    )
    return base64.b64encode(priv_bytes).decode("ascii"), base64.b64encode(pub_bytes).decode("ascii")


def generate_preshared_key() -> str:
    return base64.b64encode(secrets.token_bytes(32)).decode("ascii")


def ensure_server_keys() -> tuple[str, str]:
    """Ensure the WireGuard server has a generated X25519 keypair persisted in config.json."""
    cm = get_config_manager()
    vpn = cm.config.vpn
    if vpn.server_private_key and vpn.server_public_key:
        return vpn.server_private_key, vpn.server_public_key
    priv, pub = generate_wireguard_keypair()
    cm.update({"vpn": {"server_private_key": priv, "server_public_key": pub}})
    return priv, pub


def allocate_next_client_ip() -> str:
    """Allocate the next unused IPv4 host address inside the configured WireGuard subnet."""
    vpn = get_config_manager().config.vpn
    network = ipaddress.ip_network(vpn.subnet, strict=False)
    server_ip = ipaddress.ip_address(vpn.server_ip)

    db = get_db()
    with db.connection() as conn:
        rows = conn.execute("SELECT client_ip FROM vpn_peers").fetchall()
    used = {server_ip}
    for row in rows:
        try:
            used.add(ipaddress.ip_address(row["client_ip"].split("/")[0]))
        except ValueError:
            pass

    for host in network.hosts():
        if host not in used:
            return str(host)

    raise RuntimeError(f"Nessun indirizzo IP disponibile nella subnet VPN {vpn.subnet}")


def render_server_wg_conf() -> str:
    """Render the complete /etc/wireguard/wg0.conf file including all active peers."""
    priv, _ = ensure_server_keys()
    vpn = get_config_manager().config.vpn
    net = ipaddress.ip_network(vpn.subnet, strict=False)
    iface = vpn.lan_interface or "eth0"
    wg_if = vpn.interface_name or "wg0"

    lines = [
        "# VaultCloud WireGuard Server Configuration",
        "# Generated automatically by VaultCloud",
        "[Interface]",
        f"Address = {vpn.server_ip}/{net.prefixlen}",
        f"ListenPort = {vpn.listen_port}",
        f"PrivateKey = {priv}",
        "SaveConfig = false",
        f"PostUp = iptables -A FORWARD -i {wg_if} -j ACCEPT; iptables -A FORWARD -o {wg_if} -j ACCEPT; iptables -t nat -A POSTROUTING -o {iface} -j MASQUERADE",
        f"PostDown = iptables -D FORWARD -i {wg_if} -j ACCEPT; iptables -D FORWARD -o {wg_if} -j ACCEPT; iptables -t nat -D POSTROUTING -o {iface} -j MASQUERADE",
        "",
    ]

    db = get_db()
    with db.connection() as conn:
        peers = conn.execute(
            "SELECT name, client_ip, public_key, preshared_key, is_active FROM vpn_peers WHERE is_active = 1 ORDER BY created_at ASC"
        ).fetchall()

    for peer in peers:
        lines.extend(
            [
                f"# Peer: {peer['name']}",
                "[Peer]",
                f"PublicKey = {peer['public_key']}",
                f"PresharedKey = {peer['preshared_key']}",
                f"AllowedIPs = {peer['client_ip']}/32",
                "",
            ]
        )

    return "\n".join(lines).strip() + "\n"


def write_local_server_wg_conf() -> Path:
    """Write server WireGuard config to BASE_DIR/vpn/<iface>.conf with strict 0600 permissions."""
    vpn = get_config_manager().config.vpn
    vpn_dir = BASE_DIR / "vpn"
    vpn_dir.mkdir(parents=True, exist_ok=True)
    conf_path = vpn_dir / f"{vpn.interface_name}.conf"
    content = render_server_wg_conf()
    conf_path.write_text(content, encoding="utf-8")
    os.chmod(conf_path, 0o600)
    return conf_path


def render_client_wg_conf(peer: dict[str, Any]) -> str:
    """Render a ready-to-import WireGuard .conf file for Android / iOS / Desktop."""
    _, server_pub = ensure_server_keys()
    cfg = get_config_manager().config
    vpn = cfg.vpn
    net = ipaddress.ip_network(vpn.subnet, strict=False)

    endpoint_host = vpn.public_endpoint.strip() or detect_local_ip()
    if ":" in endpoint_host and not endpoint_host.startswith("["):
        # User already included port or IPv6
        endpoint = endpoint_host
    else:
        endpoint = f"{endpoint_host}:{vpn.listen_port}"

    tunnel_mode = peer.get("tunnel_mode") or vpn.tunnel_mode
    allowed_ips = "0.0.0.0/0, ::/0" if tunnel_mode == "full" else str(net)

    lines = [
        f"# VaultCloud VPN Profile - {peer['name']}",
        f"# Cloud URL once connected: {'https' if cfg.server.https_enabled else 'http'}://{vpn.server_ip}:{cfg.server.port}",
        "[Interface]",
        f"PrivateKey = {peer['private_key']}",
        f"Address = {peer['client_ip']}/{net.prefixlen}",
    ]
    if vpn.dns.strip():
        lines.append(f"DNS = {vpn.dns.strip()}")

    lines.extend(
        [
            "",
            "[Peer]",
            f"PublicKey = {server_pub}",
            f"PresharedKey = {peer['preshared_key']}",
            f"Endpoint = {endpoint}",
            f"AllowedIPs = {allowed_ips}",
            f"PersistentKeepalive = {vpn.persistent_keepalive}",
            "",
        ]
    )
    return "\n".join(lines)


def generate_qr_png_bytes(config_text: str) -> bytes:
    """Render WireGuard config text as a crisp scannable PNG QR code."""
    qr = qrcode.QRCode(
        version=None,
        error_correction=qrcode.constants.ERROR_CORRECT_L,
        box_size=8,
        border=3,
    )
    qr.add_data(config_text)
    qr.make(fit=True)
    img = qr.make_image(fill_color="black", back_color="white")
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    return buf.getvalue()


def get_vpn_runtime_status() -> dict[str, Any]:
    """Inspect WireGuard tool availability, interface status, and local config presence."""
    cfg = get_config_manager().config
    vpn = cfg.vpn
    wg_if = vpn.interface_name

    wg_bin = subprocess.run(["which", "wg"], capture_output=True, text=True)
    wg_installed = wg_bin.returncode == 0

    interface_up = False
    active_peers_info: list[str] = []
    try:
        ip_res = subprocess.run(
            ["ip", "link", "show", wg_if], capture_output=True, text=True, timeout=3
        )
        interface_up = ip_res.returncode == 0
    except Exception:
        interface_up = False

    if wg_installed and interface_up:
        try:
            wg_show = subprocess.run(["wg", "show", wg_if], capture_output=True, text=True, timeout=3)
            if wg_show.returncode == 0 and wg_show.stdout.strip():
                active_peers_info = wg_show.stdout.strip().splitlines()
        except Exception:
            pass

    local_conf = BASE_DIR / "vpn" / f"{wg_if}.conf"
    scheme = "https" if cfg.server.https_enabled else "http"
    return {
        "enabled": vpn.enabled,
        "interface_name": wg_if,
        "wg_tools_installed": wg_installed,
        "interface_up": interface_up,
        "server_ip": vpn.server_ip,
        "subnet": vpn.subnet,
        "listen_port": vpn.listen_port,
        "public_endpoint": vpn.public_endpoint,
        "local_lan_ip": detect_local_ip(),
        "lan_interface": vpn.lan_interface,
        "cloud_vpn_url": f"{scheme}://{vpn.server_ip}:{cfg.server.port}",
        "cloud_lan_url": f"{scheme}://{detect_local_ip()}:{cfg.server.port}",
        "server_public_key": vpn.server_public_key,
        "local_server_conf_path": str(local_conf),
        "local_server_conf_exists": local_conf.exists(),
        "live_output": active_peers_info,
    }
