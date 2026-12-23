"""Single-process rolling budgets: expensive panel searches (per panelist) and new
applications (per server). Only timestamps are kept, never query text or applicant data."""

from collections import deque
from threading import Lock
from time import monotonic

from app.errors import ApplicationLimitError, SearchLimitError


class ApplicationBudget:
    """At most `limit` applications per rolling minute for the whole server process.

    Each application stores a CV and starts an interview, so a flood of them would fill the
    disk. A per-server limit needs no client identity (no IP addresses are kept)."""

    def __init__(self, limit: int = 20) -> None:
        self.limit = limit
        self._lock = Lock()
        self._recent: deque[float] = deque()

    def consume(self) -> None:
        with self._lock:
            now = monotonic()
            while self._recent and self._recent[0] <= now - 60:
                self._recent.popleft()
            if len(self._recent) >= self.limit:
                raise ApplicationLimitError(
                    "Many applications are arriving right now. Try again in a minute."
                )
            self._recent.append(now)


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
