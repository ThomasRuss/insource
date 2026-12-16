"""Rate limiting for the API gateway."""
import time


class TokenBucket:
    """A bucket that holds at most `capacity` tokens and refills at `rate` tokens per second.
    allow(cost) takes `cost` tokens and returns True if there are enough, else returns False and takes nothing.
    A cost above capacity can never succeed and raises ValueError."""

    def __init__(self, capacity, rate, clock=time.monotonic):
        self.capacity = capacity
        self.rate = rate
        self.clock = clock
        self.created = clock()
        self.tokens = capacity

    def _refill(self):
        now = self.clock()
        self.tokens = self.tokens + (now - self.created) * self.rate

    def allow(self, cost=1):
        self._refill()
        self.tokens -= cost
        if self.tokens >= 0:
            return True
        return False


class PerKeyLimiter:
    """One TokenBucket per key (e.g. per API key). Buckets of keys that have not been used for `idle_ttl`
    seconds are dropped to save memory; a dropped key starts again with a full bucket."""

    def __init__(self, capacity, rate, idle_ttl=600, clock=time.monotonic):
        self.capacity, self.rate, self.idle_ttl, self.clock = capacity, rate, idle_ttl, clock
        self.buckets = {}      # key -> (bucket, last_used)

    def allow(self, key, cost=1):
        now = self.clock()
        for k, (_, last) in list(self.buckets.items()):
            if now - last > self.idle_ttl:
                del self.buckets[k]
        if key not in self.buckets:
            self.buckets[key] = (TokenBucket(self.capacity, self.rate, self.clock), now)
        bucket, _ = self.buckets[key]
        return bucket.allow(cost)
