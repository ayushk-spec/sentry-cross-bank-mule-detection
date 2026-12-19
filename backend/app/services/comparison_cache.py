"""Small in-process LRU cache for cross-bank comparison results.

Keys always include the simulation ID and the detection run IDs (and the configuration
version, account, depth, limits and threshold where they matter). A new simulation or a
new detection run therefore never reuses an old entry. clear() is also called when a
detection batch becomes current or a new simulation is generated, to free memory early.
No external service (Redis etc.) is needed.
"""

import threading
from collections import OrderedDict
from collections.abc import Callable, Hashable
from typing import Any

_MAX_ENTRIES = 256
_lock = threading.Lock()
_entries: OrderedDict[Hashable, Any] = OrderedDict()
stats = {"hits": 0, "misses": 0}


def get_or_compute(key: Hashable, compute: Callable[[], Any]) -> Any:
    with _lock:
        if key in _entries:
            _entries.move_to_end(key)
            stats["hits"] += 1
            return _entries[key]
    value = compute()  # outside the lock: a rare duplicate computation is harmless
    with _lock:
        stats["misses"] += 1
        _entries[key] = value
        _entries.move_to_end(key)
        while len(_entries) > _MAX_ENTRIES:
            _entries.popitem(last=False)
    return value


def clear() -> None:
    with _lock:
        _entries.clear()


def size() -> int:
    with _lock:
        return len(_entries)
