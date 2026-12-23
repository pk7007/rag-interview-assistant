"""Single-process budget for expensive panel searches. No query text is retained."""

from collections import deque
from threading import Lock
from time import monotonic

from app.errors import SearchLimitError


class SearchBudget:
    def __init__(self, limit: int = 30) -> None:
        self.limit = limit
        self._lock = Lock()
        self._recent: dict[int, deque[float]] = {}

    def consume(self, panelist_id: int) -> None:
        with self._lock:
            now = monotonic()
            for key, times in list(self._recent.items()):
                while times and times[0] <= now - 60:
                    times.popleft()
                if not times:
                    del self._recent[key]
            if panelist_id not in self._recent and len(self._recent) >= 1024:
                raise SearchLimitError("Search is busy. Try again in a minute.")
            requests = self._recent.setdefault(panelist_id, deque())
            if len(requests) >= self.limit:
                raise SearchLimitError("Search limit reached. Try again in a minute.")
            requests.append(now)
