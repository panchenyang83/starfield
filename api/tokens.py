"""Scoped bearer tokens for clients that are not a browser session.

Only the SHA-256 digest is stored; the plaintext leaves the process exactly
once, when it is issued.  Tokens are deliberately *not* a replacement for the
Cookie session: a browser keeps using the cookie plus CSRF header, while a
script or an agent uses `Authorization: Bearer sf_...` and needs no CSRF
header, because a cross-site page cannot attach that header without a
preflight this deployment never answers.
"""
import hashlib
import hmac
import re
import secrets
import time
import uuid

from .models import ApiToken, User
from .security import APIError

PREFIX = "sf_"
# token_urlsafe(32) is 43 base64url characters, the same shape as a session.
FORMAT = re.compile(r"sf_[A-Za-z0-9_-]{43}\Z", re.ASCII)
AUTHORIZATION = re.compile(r"[Bb]earer[ \t]+([A-Za-z0-9_-]{1,128})\Z", re.ASCII)
READ = "read"
WRITE = "write"
DEFAULT_SCOPES = (READ, WRITE)


def digest(raw):
    return hashlib.sha256(raw.encode("ascii")).hexdigest()


def issue(user, scopes=DEFAULT_SCOPES, provider="", expires_at=None):
    """Mint a token.  The plaintext is returned once and never stored."""
    user_id = getattr(user, "id", user)
    raw = PREFIX + secrets.token_urlsafe(32)
    row = ApiToken.objects.create(
        id=str(uuid.uuid4()), user_id=user_id, token_hash=digest(raw),
        scopes=" ".join(sorted({str(scope) for scope in scopes if scope})),
        provider=str(provider or ""), state="active", expires_at=expires_at,
        created_at=int(time.time()))
    return raw, row


def authenticate(raw):
    """Return (user, scopes) for a live token; (None, ()) for anything else."""
    if not isinstance(raw, str) or not FORMAT.fullmatch(raw):
        return None, ()
    encoded = digest(raw)
    row = ApiToken.objects.filter(token_hash=encoded).select_related("user").first()
    # The lookup already matched the digest; compare_digest keeps the answer
    # timing-independent even if the column is ever indexed differently.
    if row is None or not hmac.compare_digest(row.token_hash, encoded):
        return None, ()
    if row.state != "active":
        return None, ()
    now = int(time.time())
    if row.expires_at is not None and row.expires_at <= now:
        return None, ()
    # Touch at most once an hour: a write on every request would turn reads
    # into a write storm on the table that authorises them.
    if row.last_used_at is None or now - row.last_used_at > 3600:
        ApiToken.objects.filter(id=row.id).update(last_used_at=now)
    return row.user, tuple(scope for scope in row.scopes.split() if scope)


def parse_authorization(header):
    """The raw token from an Authorization header, or a contract 401."""
    match = AUTHORIZATION.fullmatch((header or "").strip())
    if match is None:
        raise APIError(401, "token", "登录凭证无效，请重新登录。")
    return match.group(1)


def revoke(token=None, user_id=None):
    """Revoke one token or every live token of an account; returns the count."""
    if token is None and user_id is None:
        raise ValueError("revoke() needs a token or a user id")
    # Only live tokens count: revoking twice must report zero the second time,
    # or a retried command would claim it changed something.
    rows = ApiToken.objects.filter(state="active")
    if token is not None:
        rows = rows.filter(token_hash=digest(token))
    if user_id is not None:
        rows = rows.filter(user_id=user_id)
    return rows.update(state="revoked")


def scopes_of(user, provider=""):
    """Scopes an account has granted to a given provider (inspection helper)."""
    rows = ApiToken.objects.filter(user_id=getattr(user, "id", user), state="active")
    if provider:
        rows = rows.filter(provider=provider)
    found = set()
    for value in rows.values_list("scopes", flat=True):
        found.update(value.split())
    return tuple(sorted(found))


def lookup(username_key):
    """Resolve an account for the management commands."""
    return User.objects.filter(username_key=username_key).first()
