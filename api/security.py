"""Password hashing, opaque sessions and CSRF tokens.

These primitives are carried over from backend/security.py unchanged: the API
keeps scrypt parameters, fixed seven-day sessions and a CSRF token derived from
the HttpOnly bearer secret, so existing rows and open sessions stay valid.
"""
import hashlib
import hmac
import re
import secrets

SCRYPT_N, SCRYPT_R, SCRYPT_P = 32768, 8, 3
MAXMEM = 64 * 1024 * 1024
SESSION_SECONDS = 7 * 24 * 60 * 60
USERNAME = re.compile(r"[A-Za-z0-9_]{3,24}\Z", re.ASCII)
TOKEN = re.compile(r"[A-Za-z0-9_-]{43}\Z", re.ASCII)


class APIError(Exception):
    """A contract error: status, machine code, user-facing message."""

    def __init__(self, status, code, message, retry_after=None):
        super().__init__(message)
        self.status, self.code, self.message = status, code, message
        self.retry_after = retry_after


def username(value):
    if not isinstance(value, str) or not USERNAME.fullmatch(value):
        raise APIError(400, "invalid_username", "用户名需为 3–24 位英文字母、数字或下划线。")
    return value, value.lower()


def password(value):
    if not isinstance(value, str) or not 10 <= len(value) <= 128:
        raise APIError(400, "invalid_password", "密码需为 10–128 个字符。")
    try:
        if len(value.encode("utf-8")) > 512:
            raise ValueError()
    except (UnicodeEncodeError, ValueError):
        raise APIError(400, "invalid_password", "密码包含无效字符。") from None
    return value


def hash_password(value):
    salt = secrets.token_bytes(16)
    digest = hashlib.scrypt(value.encode("utf-8"), salt=salt, n=SCRYPT_N,
                            r=SCRYPT_R, p=SCRYPT_P, maxmem=MAXMEM, dklen=32)
    return f"scrypt${SCRYPT_N}${SCRYPT_R}${SCRYPT_P}${salt.hex()}${digest.hex()}"


def verify_password(value, encoded):
    try:
        algorithm, n, r, p, salt, expected = encoded.split("$")
        if (algorithm, int(n), int(r), int(p)) != ("scrypt", SCRYPT_N, SCRYPT_R, SCRYPT_P):
            return False
        digest = hashlib.scrypt(value.encode("utf-8"), salt=bytes.fromhex(salt),
                                n=SCRYPT_N, r=SCRYPT_R, p=SCRYPT_P, maxmem=MAXMEM, dklen=32)
        return hmac.compare_digest(digest, bytes.fromhex(expected))
    except (ValueError, UnicodeError, TypeError):
        return False


def new_token():
    return secrets.token_urlsafe(32)


def token_hash(token):
    return hashlib.sha256(token.encode("ascii")).hexdigest()


def csrf_token(token):
    # Derived from the HttpOnly bearer secret; database disclosure reveals neither value.
    return hashlib.sha256(b"starfield-csrf-v1:" + token.encode("ascii")).hexdigest()
