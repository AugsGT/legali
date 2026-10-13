"""
Limits how many questions one address can ask. It is kept in memory, so it
resets when the app restarts and is separate for each server process.
"""

import threading
import time
from collections import deque

# Addresses remembered before the idle ones are forgotten
MAX_ADDRESSES = 1000


class RateLimiter:
    def __init__(self, limit, window=60, clock=time.monotonic):
        self.limit = limit
        self.window = window
        self.clock = clock
        self.requests = {}
        self.lock = threading.Lock()

    def wait_seconds(self, address):
        """0 if the request is allowed (and counts it), else how long to wait."""
        if self.limit <= 0:
            return 0
        with self.lock:
            now = self.clock()
            if len(self.requests) >= MAX_ADDRESSES:
                self.forget_idle(now)
            times = self.requests.setdefault(address, deque())
            while times and now - times[0] >= self.window:
                times.popleft()
            if len(times) >= self.limit:
                return int(self.window - (now - times[0])) + 1
            times.append(now)
            return 0

    def forget_idle(self, now):
        for address, times in list(self.requests.items()):
            if not times or now - times[-1] >= self.window:
                del self.requests[address]
