"""Benchmark the evaluation module on the default dataset.

Usage (from the backend folder):  python -m scripts.benchmark_evaluation
Uses a throwaway SQLite file, never the app database. Generates the default dataset,
runs detection once, then times evaluation requests through the real FastAPI app
(in-process test client): first request after a cache clear, then cached requests, and a
full slider pass (101 threshold requests). Reports measured numbers only.
"""

import os
import statistics
import sys
import tempfile
import time
from pathlib import Path

RUNS = 3

tmp = Path(tempfile.mkdtemp(prefix="fin06-eval-bench-"))
os.environ["FIN06_DATABASE_URL"] = f"sqlite:///{(tmp / 'bench.db').as_posix()}"
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import psutil  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

from app.main import app  # noqa: E402
from app.services import comparison_cache  # noqa: E402

ENDPOINTS = ["/api/evaluation/status", "/api/evaluation/summary", "/api/evaluation/summary?visibility_mode=single_bank",
             "/api/evaluation/confusion-matrix", "/api/evaluation/threshold?threshold=55.5",
             "/api/evaluation/threshold-sweep", "/api/evaluation/optimal-threshold", "/api/evaluation/comparison",
             "/api/evaluation/false-positives", "/api/evaluation/patterns", "/api/evaluation/rings",
             "/api/evaluation/curves", "/api/evaluation/banks", "/api/overview"]


def timed(client, url) -> float:
    start = time.perf_counter()
    r = client.get(url)
    assert r.status_code == 200, (url, r.status_code, r.text[:300])
    return time.perf_counter() - start


def ms(values) -> str:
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
            first.append(timed(client, "/api/evaluation/summary"))
        print(f"First request after cache clear (loads scores, labels, clusters): {ms(first)}")
        for url in ENDPOINTS:
            print(f"{url:<55} cached: {ms([timed(client, url) for _ in range(RUNS)])}")
        start = time.perf_counter()
        for t in range(101):
            timed(client, f"/api/evaluation/threshold?threshold={t}")
        print(f"Slider pass, 101 /threshold requests: {time.perf_counter() - start:.2f} s total")
        print(f"Process RSS after detection: {rss_before / 2**20:.0f} MiB; after evaluation benchmark: "
              f"{process.memory_info().rss / 2**20:.0f} MiB; cache entries {comparison_cache.size()}")


if __name__ == "__main__":
    main()
