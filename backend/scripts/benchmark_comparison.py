"""Benchmark the cross-bank comparison on the default dataset.

Usage (from the backend folder):  python -m scripts.benchmark_comparison
Uses a throwaway SQLite file, never the app database. Generates the default dataset,
runs detection once, then times comparison requests through the real FastAPI app
(in-process test client): cold (cache cleared) and warm (cached). Reports measured
numbers only.
"""

import os
import statistics
import sys
import tempfile
import time
from pathlib import Path

RUNS = 3

tmp = Path(tempfile.mkdtemp(prefix="fin06-bench-"))
os.environ["FIN06_DATABASE_URL"] = f"sqlite:///{(tmp / 'bench.db').as_posix()}"
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import psutil  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

from app.main import app  # noqa: E402
from app.services import comparison_cache  # noqa: E402

ENDPOINTS = ["/api/comparison/status", "/api/comparison/summary", "/api/comparison/accounts?page_size=50",
             "/api/comparison/newly-flagged", "/api/comparison/banks", "/api/comparison/clusters",
             "/api/comparison/highlights"]


def timed(client, url) -> float:
    start = time.perf_counter()
    r = client.get(url)
    assert r.status_code == 200, (url, r.status_code, r.text[:300])
    return time.perf_counter() - start


def fmt(values) -> str:
    return f"median {statistics.median(values) * 1000:.0f} ms (min {min(values) * 1000:.0f}, max {max(values) * 1000:.0f})"


def main() -> None:
    process = psutil.Process()
    with TestClient(app) as client:  # startup generates the default dataset and queues detection
        while client.get("/api/detection/status").json()["status"] not in ("completed", "failed"):
            time.sleep(0.5)
        rss_before = process.memory_info().rss
        print(f"Python {sys.version.split()[0]}, CPU count {os.cpu_count()}, {RUNS} runs each")

        first = []
        for _ in range(RUNS):
            comparison_cache.clear()
            first.append(timed(client, "/api/comparison/summary"))
        print(f"First request after cache clear (loads graph, 2-hop reach, comparison table): {fmt(first)}")
        for url in ENDPOINTS:
            warm = [timed(client, url) for _ in range(RUNS)]
            print(f"{url:<45} warm: {fmt(warm)}")

        accounts = [i["account_id"] for i in client.get(
            "/api/comparison/accounts", params={"sort": "graph_delta_desc", "page_size": 20}).json()["items"]]
        for depth in (1, 2, 3):
            cold = [timed(client, f"/api/comparison/accounts/{a}/network?depth={depth}") for a in accounts]
            warm = [timed(client, f"/api/comparison/accounts/{a}/network?depth={depth}") for a in accounts]
            print(f"Network comparison depth {depth}, {len(accounts)} accounts: first {fmt(cold)}; cached {fmt(warm)}")
        detail = [timed(client, f"/api/comparison/accounts/{a}") for a in accounts]
        print(f"Account detail with explanation, {len(accounts)} accounts: {fmt(detail)}")
        print(f"Process RSS after detection: {rss_before / 2**20:.0f} MiB; after comparison benchmark: "
              f"{process.memory_info().rss / 2**20:.0f} MiB; cache entries {comparison_cache.size()}")


if __name__ == "__main__":
    main()
