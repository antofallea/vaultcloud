# VaultCloud — Self-Hosted Personal Cloud with Dynamic Disk Selection, WireGuard VPN & Mobile App

<p align="left">
  <a href="https://github.com/antofallea/vaultcloud/actions/workflows/ci.yml">
    <img src="https://img.shields.io/github/actions/workflow/status/antofallea/vaultcloud/ci.yml?style=for-the-badge&label=CI&logo=githubactions" alt="VaultCloud CI" />
  </a>
  <img src="https://img.shields.io/badge/Python-3.12+-3776AB?style=for-the-badge&logo=python&logoColor=white" alt="Python" />
  <img src="https://img.shields.io/badge/FastAPI-0.115+-009688?style=for-the-badge&logo=fastapi&logoColor=white" alt="FastAPI" />
  <img src="https://img.shields.io/badge/WireGuard-VPN-88171A?style=for-the-badge&logo=wireguard&logoColor=white" alt="WireGuard" />
  <img src="https://img.shields.io/badge/Flutter-Android_%26_iOS-02569B?style=for-the-badge&logo=flutter&logoColor=white" alt="Flutter" />
  <img src="https://img.shields.io/badge/Docker-Ready-2496ED?style=for-the-badge&logo=docker&logoColor=white" alt="Docker" />
  <img src="https://img.shields.io/badge/License-MIT-22c55e?style=for-the-badge" alt="MIT License" />
</p>

**VaultCloud** is a fully configurable, self-hosted personal cloud platform engineered for storing **photos, videos, and files** on **any host disk or external drive** you select at runtime, secured by **Email + Password authentication (Argon2id + JWT)** and remote access over an integrated **WireGuard VPN** with QR-code device provisioning, an **installable Mobile PWA**, and a **dedicated Flutter mobile app (Android & iOS)**.

---

## Live Interface Preview

| WireGuard VPN & Peer QR Manager | Real-Time Linux Disk Selector & Migration |
| :---: | :---: |
| ![WireGuard VPN Panel](docs/screenshots/vpn-wireguard.png) | ![Disk Selector Panel](docs/screenshots/disk-selector.png) |

<p align="center">
  <img src="docs/screenshots/gallery-dashboard.png" alt="VaultCloud Photo & Video Gallery" width="85%" />
</p>

---

## System Architecture

```mermaid
flowchart LR
    Phone["Mobile Clients<br/>Flutter App (Android/iOS) · Installable PWA"]
    WG["WireGuard VPN Tunnel<br/>X25519 · Split/Full Tunnel · QR Provisioning"]
    API["VaultCloud Backend (FastAPI)<br/>Argon2id + JWT · Chunked Uploads · HTTP 206 Video Stream · EXIF Thumbnails"]
    DB[("SQLite WAL<br/>Users · Sessions · Files · VPN Peers · Audit")]
    Disks["Dynamic Storage Engine (lsblk)<br/>Hot Disk Switching · Quotas · Live File Migration"]

    Phone -->|Encrypted UDP 51820| WG
    WG -->|10.88.0.1:8443| API
    API --> DB
    API --> Disks
```

---

## Key Features

- **Dynamic Disk Selection & Live Migration**: Automatically detects mounted Linux drives/partitions (`lsblk`), tests writeability, lets admins switch storage paths on the fly without losing access to previously saved files, and optionally migrates existing blobs onto the newly chosen disk.
- **Email & Password Authentication**: Argon2id password hashing, short-lived JWT access tokens + database-backed revocable refresh sessions, sliding-window brute-force rate limiting, role-based admin user management, and first-run guided setup wizard.
- **Photos, Videos & Files**:
  - Single & **chunked resumable uploads** for large 4K videos.
  - Automatic EXIF-oriented JPEG thumbnails via Pillow.
  - Native **HTTP `206 Partial Content` Range streaming** for smooth mobile video scrubbing.
  - Nested folders, search, favorites, soft-delete trash/restore, and per-user quotas.
- **Integrated WireGuard VPN Manager**: Pure-Python X25519 keypair + PresharedKey generation, automated server `wg0.conf` rendering, Split-Tunnel vs Full-Tunnel per-device client `.conf` export, and instant scannable **PNG QR codes** for the official WireGuard mobile app.
- **Fully Configurable**: Atomic `config.json` editable live via `/api/settings` and the web/mobile UI (upload limits, quotas, allowed/blocked extensions, `YYYY-MM` media auto-organization, password/lockout policy, thumbnails, VPN parameters, TLS/HTTPS).
- **Dual Mobile Experience**: Built-in **Mobile-First PWA** (installable directly from Android/iOS browser) + dedicated **Flutter mobile app** (`mobile_app/`).

---

## Quick Start

### Option A — Native Linux (Recommended for full host disk discovery & WireGuard)
```bash
git clone https://github.com/antofallea/vaultcloud.git
cd vaultcloud
python3 -m venv server/.venv
server/.venv/bin/pip install -r server/requirements.txt
./scripts/start-cloud.sh
```
Open `http://localhost:8443` to complete the guided **First-Run Setup Wizard** (create admin account, pick your storage disk, and configure WireGuard).

### Option B — Docker Compose
```bash
VAULTCLOUD_HOST_DISK=/path/to/your/disk docker compose up -d --build
```

---

## WireGuard VPN Setup (Linux Server)

```bash
# 1. Install & start WireGuard wg0 using VaultCloud's generated config
sudo ./vpn/setup-wireguard.sh

# 2. After adding or revoking mobile devices in the UI, live-sync peers with zero downtime
sudo ./vpn/sync-wg-config.sh
```
Scan the QR code from the **VPN WireGuard** tab in VaultCloud using the official WireGuard mobile app, then connect to `http://10.88.0.1:8443`.

---

## Flutter Mobile App (`mobile_app/`)

```bash
cd mobile_app
flutter pub get
flutter build apk --release
```
The compiled Android APK will be at `mobile_app/build/app/outputs/flutter-apk/app-release.apk`.

---

## Observability (Prometheus + Grafana) & Load Benchmark

VaultCloud exposes a native Prometheus endpoint at `GET /metrics` (request counts by route/status, latency histogram buckets, registered users, stored file/byte totals, active WireGuard peers, and live free/total bytes on the selected disk).

Launch the full observability stack (VaultCloud `:8443` + Prometheus `:9090` + Grafana `:3000`):
```bash
docker compose -f docker-compose.yml -f docker-compose.observability.yml up -d --build
```

### Measured Load Benchmark (`benchmarks/load_test.py`)
500 mixed concurrent requests across `/api/health`, `/metrics`, `/api/files`, `/api/files/stats`, and `/api/disks` (JWT-authenticated, concurrency = 25, single Uvicorn worker on Linux):

| Metric | Measured Result |
| :--- | :--- |
| **Throughput** | **571.6 req/s** |
| **Error Rate** | **0.0%** (0 / 500) |
| **Median Latency (p50)** | **30.7 ms** |
| **p95 Latency** | **102.7 ms** |
| **p99 Latency** | **139.4 ms** |

---

## Automated Tests

```bash
cd server
.venv/bin/pytest -v tests/test_cloud.py
```

## License

Released under the [MIT License](LICENSE).
