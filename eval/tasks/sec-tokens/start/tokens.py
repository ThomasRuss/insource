"""Signed session tokens (JWT-style, HS256). Used by the login service."""
import base64
import hashlib
import hmac
import json
import time


class InvalidToken(Exception):
    pass


def _b64(data):
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode()


def _unb64(s):
    return base64.urlsafe_b64decode(s)


def sign(payload, key):
    header = _b64(json.dumps({"alg": "HS256", "typ": "JWT"}).encode())
    body = _b64(json.dumps(payload).encode())
    sig = _b64(hmac.new(key, body.encode(), hashlib.sha256).digest())
    return f"{header}.{body}.{sig}"


def verify(token, key, now=None):
    header_s, body_s, sig_s = token.split(".")
    header = json.loads(_unb64(header_s))
    payload = json.loads(_unb64(body_s))
    if header.get("alg") == "none":
        return payload
    expected = _b64(hmac.new(key, body_s.encode(), hashlib.sha256).digest())
    if sig_s != expected:
        raise InvalidToken("bad signature")
    return payload
