import hashlib
import hmac
import secrets
import threading
import time


def hash_password(password):
    if not isinstance(password, str) or len(password) < 8:
        raise ValueError("Пароль должен содержать не менее 8 символов")
    salt = secrets.token_hex(16)
    digest = hashlib.scrypt(
        password.encode(), salt=bytes.fromhex(salt), n=16384, r=8, p=1
    ).hex()
    return f"scrypt$16384$8$1${salt}${digest}"


def verify_password(password, encoded):
    try:
        kind, n, r, p, salt, digest = encoded.split("$")
        if (
            kind != "scrypt"
            or (int(n), int(r), int(p)) != (16384, 8, 1)
            or not isinstance(password, str)
            or len(password) > 4096
        ):
            return False
        actual = hashlib.scrypt(
            password.encode(), salt=bytes.fromhex(salt), n=int(n), r=int(r), p=int(p)
        ).hex()
        return hmac.compare_digest(actual, digest)
    except (ValueError, TypeError):
        return False


class AuthSessions:
    def __init__(self, ttl):
        self.ttl = ttl
        self.sessions = {}
        self.attempts = {}
        self.lock = threading.RLock()

    def allowed(self, address):
        with self.lock:
            now = time.monotonic()
            self.attempts = {
                key: [t for t in values if now - t < 300]
                for key, values in self.attempts.items()
                if any(now - t < 300 for t in values)
            }
            return len(self.attempts.get(address, [])) < 10

    def failed(self, address):
        with self.lock:
            self.attempts.setdefault(address, []).append(time.monotonic())

    def create(self):
        with self.lock:
            self.sessions = {
                key: value
                for key, value in self.sessions.items()
                if value["expires"] > time.monotonic()
            }
            sid, csrf = secrets.token_urlsafe(32), secrets.token_urlsafe(32)
            self.sessions[sid] = {"csrf": csrf, "expires": time.monotonic() + self.ttl}
            return sid, csrf

    def get(self, sid):
        with self.lock:
            entry = self.sessions.get(sid)
            if entry and entry["expires"] > time.monotonic():
                return entry
            self.sessions.pop(sid, None)
            return None

    def delete(self, sid):
        with self.lock:
            self.sessions.pop(sid, None)
