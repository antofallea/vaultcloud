from __future__ import annotations

import re
import shutil
import threading
import time
from collections import defaultdict

from app.database import get_db
from app.storage import get_active_storage_root

DURATION_BUCKETS = (0.005, 0.01, 0.025, 0.05, 0.1, 0.25, 0.5, 1.0, 2.5)
_UUID_RE = re.compile(r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}", re.IGNORECASE)


def normalize_path(path: str) -> str:
    """Collapse dynamic UUIDs in paths so Prometheus label cardinality stays strictly bounded."""
    if path.startswith("/static/"):
        return "/static/:asset"
    return _UUID_RE.sub(":id", path)


class MetricsRegistry:
    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._started_at = time.monotonic()
        self._req_counts: dict[tuple[str, str, str], int] = defaultdict(int)
        self._duration_buckets: dict[float, int] = {b: 0 for b in DURATION_BUCKETS}
        self._duration_inf = 0
        self._duration_sum = 0.0
        self._duration_count = 0

    def observe_request(self, method: str, path: str, status_code: int, duration_seconds: float) -> None:
        norm = normalize_path(path)
        key = (method.upper(), norm, str(status_code))
        with self._lock:
            self._req_counts[key] += 1
            self._duration_sum += duration_seconds
            self._duration_count += 1
            self._duration_inf += 1
            for b in DURATION_BUCKETS:
                if duration_seconds <= b:
                    self._duration_buckets[b] += 1

    def render_prometheus(self) -> str:
        uptime = max(0.0, time.monotonic() - self._started_at)
        lines: list[str] = [
            "# HELP vaultcloud_uptime_seconds Process uptime in seconds.",
            "# TYPE vaultcloud_uptime_seconds gauge",
            f"vaultcloud_uptime_seconds {uptime:.3f}",
            "",
            "# HELP vaultcloud_http_requests_total Total HTTP requests handled by VaultCloud.",
            "# TYPE vaultcloud_http_requests_total counter",
        ]

        with self._lock:
            for (method, path, code), count in sorted(self._req_counts.items()):
                safe_path = path.replace("\\", "\\\\").replace('"', '\\"')
                lines.append(
                    f'vaultcloud_http_requests_total{{method="{method}",path="{safe_path}",status="{code}"}} {count}'
                )
            lines.extend(
                [
                    "",
                    "# HELP vaultcloud_http_request_duration_seconds HTTP request latency histogram.",
                    "# TYPE vaultcloud_http_request_duration_seconds histogram",
                ]
            )
            for b in DURATION_BUCKETS:
                lines.append(f'vaultcloud_http_request_duration_seconds_bucket{{le="{b}"}} {self._duration_buckets[b]}')
            lines.append(f'vaultcloud_http_request_duration_seconds_bucket{{le="+Inf"}} {self._duration_inf}')
            lines.append(f"vaultcloud_http_request_duration_seconds_sum {self._duration_sum:.6f}")
            lines.append(f"vaultcloud_http_request_duration_seconds_count {self._duration_count}")

        # Live storage & database gauges
        users_cnt = files_cnt = files_bytes = peers_active = 0
        try:
            db = get_db()
            with db.connection() as conn:
                users_cnt = int(conn.execute("SELECT COUNT(*) FROM users").fetchone()[0])
                row = conn.execute(
                    "SELECT COUNT(*), COALESCE(SUM(size_bytes), 0) FROM files WHERE is_trashed = 0"
                ).fetchone()
                files_cnt, files_bytes = int(row[0]), int(row[1])
                peers_active = int(conn.execute("SELECT COUNT(*) FROM vpn_peers WHERE is_active = 1").fetchone()[0])
        except Exception:
            pass

        disk_total = disk_free = 0
        try:
            usage = shutil.disk_usage(get_active_storage_root())
            disk_total, disk_free = usage.total, usage.free
        except Exception:
            pass

        lines.extend(
            [
                "",
                "# HELP vaultcloud_registered_users Number of registered user accounts.",
                "# TYPE vaultcloud_registered_users gauge",
                f"vaultcloud_registered_users {users_cnt}",
                "",
                "# HELP vaultcloud_stored_files_total Active non-trashed files stored in VaultCloud.",
                "# TYPE vaultcloud_stored_files_total gauge",
                f"vaultcloud_stored_files_total {files_cnt}",
                "",
                "# HELP vaultcloud_stored_bytes_total Total active file bytes stored across disks.",
                "# TYPE vaultcloud_stored_bytes_total gauge",
                f"vaultcloud_stored_bytes_total {files_bytes}",
                "",
                "# HELP vaultcloud_vpn_peers_active Number of active WireGuard VPN peers.",
                "# TYPE vaultcloud_vpn_peers_active gauge",
                f"vaultcloud_vpn_peers_active {peers_active}",
                "",
                "# HELP vaultcloud_storage_disk_free_bytes Free bytes remaining on the active storage disk.",
                "# TYPE vaultcloud_storage_disk_free_bytes gauge",
                f"vaultcloud_storage_disk_free_bytes {disk_free}",
                "",
                "# HELP vaultcloud_storage_disk_total_bytes Total bytes on the active storage disk.",
                "# TYPE vaultcloud_storage_disk_total_bytes gauge",
                f"vaultcloud_storage_disk_total_bytes {disk_total}",
                "",
            ]
        )
        return "\n".join(lines)


metrics_registry = MetricsRegistry()
