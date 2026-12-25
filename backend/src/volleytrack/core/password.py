"""Password hashing, session tokens and the brake on guessing (SPEC §5.16, D69).

DE: Passwort-Hashing, Sitzungs-Token und die Bremse gegen Raten.
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import secrets
import threading
import time
import unicodedata

MIN_LENGTH = 6
MAX_LENGTH = 200

# About 0.2 s and 32 MB per try (DE: etwa 0,2 s und 32 MB je Versuch).
_N, _R, _P = 2**15, 8, 3
_MAXMEM = 64 * 1024 * 1024


def _scrypt(password: str, salt: bytes, n: int, r: int, p: int) -> bytes:
    # "ї" can be typed as one or as two code points, depending on the system.
    # DE: "ї" kann je nach System aus einem oder zwei Codepoints bestehen.
    raw = unicodedata.normalize("NFKC", password).encode("utf-8", "surrogatepass")
    return hashlib.scrypt(raw, salt=salt, n=n, r=r, p=p, maxmem=_MAXMEM, dklen=32)


def hash_password(password: str) -> str:
    salt = secrets.token_bytes(16)
    digest = _scrypt(password, salt, _N, _R, _P)
    parts = (base64.b64encode(raw).decode() for raw in (salt, digest))
    return "$".join(("scrypt", str(_N), str(_R), str(_P), *parts))


def verify_password(password: str, stored: str) -> bool:
    _, n, r, p, salt, digest = stored.split("$")
    found = _scrypt(password, base64.b64decode(salt), int(n), int(r), int(p))
    return hmac.compare_digest(found, base64.b64decode(digest))


def _sign(password_hash: str, username: str, expires: str) -> str:
    message = f"volleytrack-session:{username}:{expires}".encode()
    return hmac.new(password_hash.encode(), message, hashlib.sha256).hexdigest()


def make_token(username: str, password_hash: str, lifetime_s: int) -> str:
    """Signed with the password hash: a new password ends every other session by itself.

    DE: Mit dem Passwort-Hash signiert: Ein neues Passwort beendet alle anderen Sitzungen.
    """
    expires = str(int(time.time()) + lifetime_s)
    return f"{expires}.{_sign(password_hash, username, expires)}"


def token_valid(token: str, username: str, password_hash: str) -> bool:
    expires, _, signature = token.partition(".")
    if not (expires.isascii() and expires.isdigit() and signature.isascii()):
        return False
    good = hmac.compare_digest(signature, _sign(password_hash, username, expires))
    return good and int(expires) > time.time()


class GuessBrake:
    """After ``FREE_TRIES`` wrong passwords in a row every further one costs a pause.

    DE: Nach ``FREE_TRIES`` falschen Passwörtern in Folge kostet jedes weitere eine Pause.
    """

    FREE_TRIES = 5
    PAUSE_S = 30

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self.reset()

    def reset(self) -> None:
        self._wrong = 0
        self._blocked_until = 0.0

    def check(self, password: str, stored: str) -> bool | None:
        """Whether the password is right; None while paused, then it is not looked at."""
        # One at a time, otherwise parallel tries would get past the count.
        # DE: Nacheinander, sonst kämen parallele Versuche an der Zählung vorbei.
        with self._lock:
            if time.monotonic() < self._blocked_until:
                return None
            if verify_password(password, stored):
                self.reset()
                return True
            self._wrong += 1
            if self._wrong >= self.FREE_TRIES:
                self._blocked_until = time.monotonic() + self.PAUSE_S
            return False


brake = GuessBrake()
