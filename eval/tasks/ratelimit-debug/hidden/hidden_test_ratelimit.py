import unittest
from ratelimit import TokenBucket, PerKeyLimiter

class Clock:
    def __init__(self): self.t = 1000.0
    def __call__(self): return self.t

class Hidden(unittest.TestCase):
    def test_burst_capped_after_idle(self):
        c = Clock(); b = TokenBucket(5, 1, clock=c)
        c.t += 3600
        self.assertEqual(sum(b.allow() for _ in range(20)), 5)

    def test_rate_does_not_grow(self):
        c = Clock(); b = TokenBucket(10, 2, clock=c)
        for _ in range(10): b.allow()
        ok = 0
        for _ in range(100):          # 100 s, 2 tokens/s -> at most 200 + nothing extra
            c.t += 1
            ok += sum(b.allow() for _ in range(5))
        self.assertEqual(ok, 200)

    def test_rejection_takes_nothing(self):
        c = Clock(); b = TokenBucket(2, 1, clock=c)
        self.assertTrue(b.allow(2)); self.assertFalse(b.allow()); self.assertFalse(b.allow())
        c.t += 1
        self.assertTrue(b.allow())

    def test_cost_above_capacity(self):
        b = TokenBucket(3, 1, clock=Clock())
        with self.assertRaises(ValueError):
            b.allow(4)
        self.assertTrue(b.allow(3))

    def test_fractional_refill(self):
        c = Clock(); b = TokenBucket(1, 0.5, clock=c)
        self.assertTrue(b.allow()); c.t += 1; self.assertFalse(b.allow()); c.t += 1; self.assertTrue(b.allow())

    def test_busy_key_keeps_bucket(self):
        c = Clock(); lim = PerKeyLimiter(3, 0.001, idle_ttl=10, clock=c)
        used = 0
        for _ in range(30):            # used every 5 s for 150 s: never idle for 10 s
            used += lim.allow("k"); c.t += 5
        self.assertEqual(used, 3)

    def test_idle_key_dropped(self):
        c = Clock(); lim = PerKeyLimiter(1, 0.0001, idle_ttl=10, clock=c)
        self.assertTrue(lim.allow("k")); self.assertFalse(lim.allow("k"))
        c.t += 11
        lim.allow("other")
        self.assertNotIn("k", lim.buckets)
        self.assertTrue(lim.allow("k"))

if __name__ == "__main__":
    unittest.main()
