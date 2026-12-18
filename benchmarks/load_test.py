#!/usr/bin/env python3
"""VaultCloud async HTTP load-test benchmark (health, authenticated file listing, stats & Prometheus /metrics)."""
from __future__ import annotations

import argparse
import asyncio
import json
import statistics
import time
from pathlib import Path

import httpx


def percentile(sorted_values: list[float], pct: float) -> float:
    if not sorted_values:
        return 0.0
    idx = min(len(sorted_values) - 1, max(0, int(round((pct / 100.0) * (len(sorted_values) - 1)))))
    return sorted_values[idx]


async def run_load_test(base_url: str, concurrency: int, total_requests: int, token: str | None) -> dict:
    headers = {"Authorization": f"Bearer {token}"} if token else {}
    endpoints = ["/api/health", "/metrics"]
    if token:
        endpoints.extend(["/api/files", "/api/files/stats", "/api/disks"])

    latencies_ms: list[float] = []
    errors = 0
    sem = asyncio.Semaphore(concurrency)

    async with httpx.AsyncClient(base_url=base_url, timeout=15.0) as client:
        async def hit(i: int) -> None:
            nonlocal errors
            path = endpoints[i % len(endpoints)]
            async with sem:
                t0 = time.perf_counter()
                try:
                    res = await client.get(path, headers=headers)
                    if res.status_code >= 400:
                        errors += 1
                except Exception:
                    errors += 1
                finally:
                    latencies_ms.append((time.perf_counter() - t0) * 1000.0)

        t_start = time.perf_counter()
        await asyncio.gather(*(hit(i) for i in range(total_requests)))
        total_seconds = time.perf_counter() - t_start

    latencies_ms.sort()
    return {
        "base_url": base_url,
        "concurrency": concurrency,
        "total_requests": total_requests,
        "errors": errors,
        "error_rate_pct": round((errors / total_requests) * 100.0, 3) if total_requests else 0.0,
        "duration_seconds": round(total_seconds, 3),
        "throughput_rps": round(total_requests / total_seconds, 1) if total_seconds > 0 else 0.0,
        "latency_ms": {
            "min": round(latencies_ms[0], 2) if latencies_ms else 0.0,
            "mean": round(statistics.mean(latencies_ms), 2) if latencies_ms else 0.0,
            "p50": round(percentile(latencies_ms, 50), 2),
            "p95": round(percentile(latencies_ms, 95), 2),
            "p99": round(percentile(latencies_ms, 99), 2),
            "max": round(latencies_ms[-1], 2) if latencies_ms else 0.0,
        },
    }


def main() -> None:
    parser = argparse.ArgumentParser(description="VaultCloud async load benchmark")
    parser.add_argument("--url", default="http://127.0.0.1:8443")
    parser.add_argument("--concurrency", type=int, default=25)
    parser.add_argument("--requests", type=int, default=500)
    parser.add_argument("--token", default=None)
    parser.add_argument("--out", default=None)
    args = parser.parse_args()

    result = asyncio.run(run_load_test(args.url, args.concurrency, args.requests, args.token))
    print(json.dumps(result, indent=2))
    if args.out:
        Path(args.out).write_text(json.dumps(result, indent=2) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
