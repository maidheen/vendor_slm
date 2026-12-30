"""Per-vendor sign-in for the Vendor App API (stdlib only).

The Vendor App's BACKEND (never the mobile app) knows which vendor is logged in. It signs that with
SLM_VENDOR_TOKEN_SECRET and sends the result in the X-Vendor-Token header:

    token = "<vendor_id>.<expiry unix time>.<hex HMAC-SHA256(secret, 'vendor:<vendor_id>:<expiry>')>"

web.py then answers only for that vendor_id. With SLM_VENDOR_AUTH=legacy (temporary) a request without a token
still works the old way; a token that IS sent is always checked.

    python vendor_auth.py 2          -> a test token for vendor 2 (needs SLM_VENDOR_TOKEN_SECRET)
"""
import hashlib
import hmac
import sys
import time

import config as C


def _sig(secret: str, vendor_id: int, exp: int) -> str:
    return hmac.new(secret.encode(), f"vendor:{int(vendor_id)}:{int(exp)}".encode(), hashlib.sha256).hexdigest()


def mint(vendor_id: int, ttl_s: int | None = None, secret: str | None = None, now: float | None = None) -> str:
    secret = C.VENDOR_TOKEN_SECRET if secret is None else secret
    if len(secret) < 32:
        raise ValueError("SLM_VENDOR_TOKEN_SECRET must be set (32+ characters).")
    exp = int((time.time() if now is None else now) + (C.VENDOR_TOKEN_TTL_S if ttl_s is None else ttl_s))
    return f"{int(vendor_id)}.{exp}.{_sig(secret, vendor_id, exp)}"


def verify(token: str | None, secret: str | None = None, now: float | None = None) -> int | None:
    """The vendor_id the token was signed for, or None (missing, malformed, tampered, expired, no secret)."""
    secret = C.VENDOR_TOKEN_SECRET if secret is None else secret
    if not token or len(secret) < 32:
        return None
    parts = str(token).strip().split(".")
    if len(parts) != 3 or not parts[0].isdigit() or not parts[1].isdigit():
        return None
    vid, exp = int(parts[0]), int(parts[1])
    if exp < (time.time() if now is None else now):
        return None
    if not hmac.compare_digest(parts[2].encode(), _sig(secret, vid, exp).encode()):
        return None
    return vid


def check(token: str | None, vendor_id: int, mode: str | None = None) -> str | None:
    """None = allowed. Otherwise the reason (web.py answers 403)."""
    mode = C.VENDOR_AUTH if mode is None else mode
    if not token:
        return None if mode != "required" else "Missing X-Vendor-Token."
    signed = verify(token)
    if signed is None:
        return "Invalid or expired X-Vendor-Token."
    if signed != int(vendor_id):
        return "X-Vendor-Token is for a different vendor."
    return None


if __name__ == "__main__":
    if len(sys.argv) != 2 or not sys.argv[1].isdigit():
        sys.exit("usage: python vendor_auth.py <vendor_id>")
    print(mint(int(sys.argv[1])))
