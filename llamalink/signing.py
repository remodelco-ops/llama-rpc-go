"""Signing for commands the host sends to a helper.

The pairing code never travels over the network. Both sides stretch it into a
key, and every command carries an HMAC over the method, path, time, a one-use
number and the hash of the body. This stops other devices on the network from
driving a helper. It does not encrypt anything.
"""

import hashlib
import hmac
import secrets
import threading
import time

ALPHABET = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"  # no 0/O/1/I
MAX_SKEW = 600  # seconds
UNSIGNED_BODY = "UNSIGNED-BODY"


def new_code(length: int = 8) -> str:
    return "".join(secrets.choice(ALPHABET) for _ in range(length))


def normalise_code(code: str) -> str:
    return "".join(c for c in code.upper() if c.isalnum())


def derive_key(code: str, node_id: str) -> bytes:
    return hashlib.pbkdf2_hmac(
        "sha256", normalise_code(code).encode(), ("llamalink:" + node_id).encode(), 200_000
    )


def body_hash(body: bytes) -> str:
    return hashlib.sha256(body).hexdigest()


def sign(key: bytes, method: str, path: str, bhash: str, ts: int, nonce: str) -> str:
    msg = "\n".join([method.upper(), path, str(int(ts)), nonce, bhash]).encode()
    return hmac.new(key, msg, hashlib.sha256).hexdigest()


def headers(key: bytes, method: str, path: str, bhash: str, clock_offset: float = 0.0) -> dict:
    ts = int(time.time() + clock_offset)
    nonce = secrets.token_hex(12)
    return {
        "X-LL-Time": str(ts),
        "X-LL-Nonce": nonce,
        "X-LL-Sig": sign(key, method, path, bhash, ts, nonce),
    }


class Verifier:
    """Checks signatures and refuses a one-use number seen before."""

    def __init__(self, key: bytes, now=time.time):
        self.key = key
        self.now = now
        self._seen: dict[str, float] = {}
        self._lock = threading.Lock()

    def check(self, method: str, path: str, bhash: str, ts, nonce, sig) -> tuple[bool, str]:
        try:
            ts = int(ts)
        except (TypeError, ValueError):
            return False, "missing signature"
        if not nonce or not sig:
            return False, "missing signature"
        now = self.now()
        if abs(now - ts) > MAX_SKEW:
            return False, "clock too far off"
        want = sign(self.key, method, path, bhash, ts, nonce)
        if not hmac.compare_digest(want, str(sig)):
            return False, "bad signature"
        with self._lock:
            for old in [n for n, t in self._seen.items() if now - t > 2 * MAX_SKEW]:
                del self._seen[old]
            if nonce in self._seen:
                return False, "replayed"
            self._seen[nonce] = now
        return True, "ok"
