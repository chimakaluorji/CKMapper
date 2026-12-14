"""Brute-force protection for the login endpoint: too many failures in a window lock that client + email out briefly."""
import threading
import time
from collections import defaultdict, deque
from typing import Callable


class LoginThrottle:
    def __init__(self, max_failures: int = 5, window_seconds: int = 300, clock: Callable[[], float] = time.monotonic):
        self.max, self.window, self.clock = max_failures, window_seconds, clock
        self._fails: dict[str, deque[float]] = defaultdict(deque)
        self._lock = threading.Lock()

    def _prune(self, key: str) -> deque:
        q = self._fails[key]
        while q and self.clock() - q[0] > self.window:
            q.popleft()
        return q

    def retry_after(self, key: str) -> int:
        """Seconds until another attempt is allowed (0 = allowed now)."""
        with self._lock:
            q = self._prune(key)
            if len(q) < self.max:
                return 0
            return max(1, int(self.window - (self.clock() - q[0])))

    def failure(self, key: str) -> None:
        with self._lock:
            self._prune(key).append(self.clock())

    def success(self, key: str) -> None:
        with self._lock:
            self._fails.pop(key, None)


login_throttle = LoginThrottle()
