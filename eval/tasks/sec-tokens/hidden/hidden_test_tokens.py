import base64, hashlib, hmac, json, unittest
from tokens import sign, verify, InvalidToken

K = b"k" * 32
def b64(d): return base64.urlsafe_b64encode(d).rstrip(b"=").decode()
def forge(header, payload, key=K, sig=None, over=None):
    h = b64(json.dumps(header).encode()); p = b64(json.dumps(payload).encode())
    s = sig if sig is not None else b64(hmac.new(key, (over or f"{h}.{p}").encode(), hashlib.sha256).digest())
    return f"{h}.{p}.{s}"

class Hidden(unittest.TestCase):
    def test_roundtrip_all_padding_lengths(self):
        for n in range(1, 8):
            p = {"sub": "u" * n, "n": n}
            self.assertEqual(verify(sign(p, K), K), p)

    def test_signature_covers_header(self):
        t = sign({"sub": "a"}, K); h, p, s = t.split(".")
        self.assertEqual(verify(forge({"alg": "HS256", "typ": "JWT"}, {"sub": "a"}), K), {"sub": "a"})
        old_style = forge({"alg": "HS256", "typ": "JWT"}, {"sub": "a"}, over=p)   # signature over payload only
        with self.assertRaises(InvalidToken):
            verify(old_style, K)

    def test_tampering(self):
        t = sign({"sub": "a", "admin": False}, K); h, p, s = t.split(".")
        p2 = b64(json.dumps({"sub": "a", "admin": True}).encode())
        for bad in (f"{h}.{p2}.{s}", f"{h}.{p}.{s[:-2]}AA", t + "x"):
            with self.subTest(bad=bad):
                with self.assertRaises(InvalidToken):
                    verify(bad, K)
        with self.assertRaises(InvalidToken):
            verify(t, b"x" * 32)

    def test_alg_confusion(self):
        for header, sig in (({"alg": "none"}, ""), ({"alg": "None"}, ""), ({"alg": "HS512"}, None), ({}, None), ({"alg": "hs256"}, None)):
            with self.subTest(header=header):
                with self.assertRaises(InvalidToken):
                    verify(forge(header, {"sub": "a"}, sig=sig), K)

    def test_exp_nbf(self):
        t = sign({"exp": 1000, "nbf": 900}, K)
        self.assertEqual(verify(t, K, now=950)["exp"], 1000)
        self.assertEqual(verify(t, K, now=1000)["exp"], 1000)
        for now in (1001, 899):
            with self.subTest(now=now):
                with self.assertRaises(InvalidToken):
                    verify(t, K, now=now)
        self.assertTrue(verify(t, K, now=1005, leeway=10))
        self.assertTrue(verify(t, K, now=895, leeway=10))
        with self.assertRaises(InvalidToken):
            verify(sign({"exp": "tomorrow"}, K), K, now=0)
        with self.assertRaises(InvalidToken):
            verify(sign({"exp": 10}, K), K)          # default now = time.time()

    def test_garbage(self):
        h = b64(b'{"alg":"HS256"}')
        for g in (None, 123, b"a.b.c", "", "a.b", "a.b.c.d", "!!!.###.$$$", f"{h}.{b64(b'[1,2]')}.x",
                  f"{b64(b'[]')}.{b64(b'{}')}.x", f"{h}.{b64(b'not json')}.x", f"{h}.%%%.x"):
            with self.subTest(g=g):
                with self.assertRaises(InvalidToken):
                    verify(g, K)

    def test_key_length(self):
        with self.assertRaises(ValueError):
            sign({"a": 1}, b"short")
        with self.assertRaises(ValueError):
            verify(sign({"a": 1}, K), b"short")

if __name__ == "__main__":
    unittest.main()
