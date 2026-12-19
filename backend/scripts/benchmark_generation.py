"""Benchmark default dataset generation.

Usage (from the backend folder):  python -m scripts.benchmark_generation
Uses a throwaway SQLite file, never the app database.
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

from app.core.config import get_settings  # noqa: E402
from app.database.connection import SessionLocal, init_db  # noqa: E402
from app.generator.simulation import generate_dataset  # noqa: E402
from app.schemas.simulation import SimulationConfig  # noqa: E402
from app.services.simulation_service import create_simulation  # noqa: E402


def main() -> None:
    settings = get_settings()
    config = SimulationConfig()
    in_memory = []
    for _ in range(RUNS):
        start = time.perf_counter()
        dataset = generate_dataset(config, settings.simulation_reference_date, settings.pseudonym_secret)
        in_memory.append(time.perf_counter() - start)

    init_db()
    end_to_end = []
    for _ in range(RUNS):
        with SessionLocal() as db:
            start = time.perf_counter()
            create_simulation(db, config, settings)
            end_to_end.append(time.perf_counter() - start)

    print(f"Default dataset: {len(dataset.accounts)} accounts, {len(dataset.transactions)} transactions")
    print(f"Python {sys.version.split()[0]}, {RUNS} runs each")
    print(
        "Generation in memory:   "
        f"median {statistics.median(in_memory):.2f}s (min {min(in_memory):.2f}s, max {max(in_memory):.2f}s)"
    )
    print(
        "Generate + persist:     "
        f"median {statistics.median(end_to_end):.2f}s (min {min(end_to_end):.2f}s, max {max(end_to_end):.2f}s)"
    )


if __name__ == "__main__":
    main()
