"""Benchmark detection on the default dataset (2,000 accounts, 30,000 transactions, 5 banks).

Usage (from the backend folder):  python -m scripts.benchmark_detection
Uses a throwaway SQLite file, never the app database. Reports measured numbers only:
wall-clock time per scope and for a whole batch (6 scopes, including storage), and the
process's peak resident memory (sampled every 50 ms with psutil).
"""

import os
import statistics
import sys
import tempfile
import threading
import time
from pathlib import Path

RUNS = 3

tmp = Path(tempfile.mkdtemp(prefix="fin06-bench-"))
os.environ["FIN06_DATABASE_URL"] = f"sqlite:///{(tmp / 'bench.db').as_posix()}"
os.environ["FIN06_DETECTION_AUTO_RUN"] = "false"
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import psutil  # noqa: E402
from sqlalchemy import select  # noqa: E402

from app.core.config import get_settings  # noqa: E402
from app.database.connection import SessionLocal, init_db  # noqa: E402
from app.database.models import Bank, DetectionBatch, Simulation  # noqa: E402
from app.schemas.simulation import SimulationConfig  # noqa: E402
from app.services import detection_service  # noqa: E402
from app.services.simulation_service import create_simulation  # noqa: E402


class PeakMemory:
    def __init__(self):
        self.process = psutil.Process()
        self.peak = self.process.memory_info().rss
        self._stop = threading.Event()
        self._thread = threading.Thread(target=self._sample, daemon=True)

    def _sample(self):
        while not self._stop.is_set():
            self.peak = max(self.peak, self.process.memory_info().rss)
            time.sleep(0.05)

    def __enter__(self):
        self._thread.start()
        return self

    def __exit__(self, *exc):
        self._stop.set()
        self._thread.join()


def fmt(values):
    return f"median {statistics.median(values):.2f}s (min {min(values):.2f}s, max {max(values):.2f}s)"


def main() -> None:
    settings = get_settings()
    init_db()
    with SessionLocal() as db:
        create_simulation(db, SimulationConfig(), settings)
        sim = db.scalar(select(Simulation).where(Simulation.is_active.is_(True)))
        banks = db.scalars(select(Bank.bank_id).where(Bank.simulation_id == sim.simulation_id)
                           .order_by(Bank.bank_id)).all()

    baseline_rss = psutil.Process().memory_info().rss
    per_scope: dict[str, list[float]] = {}
    batches: list[float] = []
    with PeakMemory() as memory:
        for _ in range(RUNS):
            with SessionLocal() as db:
                sim = db.get(Simulation, sim.simulation_id)
                for mode, bank in [("shared", None)] + [("single_bank", b) for b in banks]:
                    start = time.perf_counter()
                    detection_service.analyse_scope(db, sim, mode, bank)
                    per_scope.setdefault(bank or "shared", []).append(time.perf_counter() - start)
                start = time.perf_counter()
                batch, _ = detection_service.request_detection(db, sim.simulation_id)
            detection_service._executor.shutdown(wait=True)
            detection_service._executor = detection_service.ThreadPoolExecutor(max_workers=1)
            batches.append(time.perf_counter() - start)
            with SessionLocal() as db:
                status = db.get(DetectionBatch, batch.batch_id).status
                assert status == "completed", status

    print(f"Default dataset: {sim.configuration['account_count']} accounts, "
          f"{sim.configuration['transaction_count']} transactions, {len(banks)} banks")
    print(f"Python {sys.version.split()[0]}, {RUNS} runs each, CPU count {os.cpu_count()}")
    for scope, values in per_scope.items():
        print(f"Analyse scope {scope:<8} (engines only, no storage): {fmt(values)}")
    print(f"Whole batch, 6 scopes incl. storage:              {fmt(batches)}")
    print(f"Process RSS before detection: {baseline_rss / 2**20:.0f} MiB; "
          f"peak during detection: {memory.peak / 2**20:.0f} MiB")


if __name__ == "__main__":
    main()
