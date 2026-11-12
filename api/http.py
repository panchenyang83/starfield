"""Request parsing and JSON responses for the /api contract.

The legacy service validates before it allocates: exact Origin, JSON content
type, a bounded transfer size, duplicate-free JSON with bounded integers and no
NaN, then authentication.  Every rule here keeps that behaviour so the account
contract tests pass unchanged against this implementation.
"""
import hmac
import ipaddress
import json
import math
import re

from django.http import HttpResponse

from . import limits as limiter
from . import service
from . import tokens
from .security import APIError, SESSION_SECONDS, TOKEN, csrf_token, token_hash
from .service import apply_rate_limit, current_user, session_state

MAX_BODY = 12 * 1024 * 1024
AUTH_BODY = 4096
JSON_TYPES = ("application/json",)


class Site:
    """Per-deployment constants: public origin and cookie flavour."""

    def __init__(self, origin="https://star.wmmath.xin", secure=True):
        self.configure(origin, secure)

    def configure(self, origin, secure):
        self.origin = origin
        self.secure = secure
        self.cookie_name = "__Host-starfield_session" if secure else "starfield_session"


SITE = Site()


def json_response(status, body, cookie=None, headers=None):
    encoded = json.dumps(body, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    response = HttpResponse(encoded, status=status, content_type="application/json; charset=utf-8")
    response["Cache-Control"] = "no-store"
    response["X-Content-Type-Options"] = "nosniff"
    if cookie is not None:
        response["Set-Cookie"] = cookie
    for name, value in (headers or {}).items():
        response[name] = value
    return response


def session_cookie(token):
    max_age = SESSION_SECONDS if token else 0
    value = (SITE.cookie_name + "=" + token +
             "; Path=/; HttpOnly; SameSite=Lax; Max-Age=" + str(max_age))
    return value + ("; Secure" if SITE.secure else "")


def error_response(error):
    headers = {"Retry-After": str(max(1, error.retry_after))} if error.retry_after else None
    return json_response(error.status, {"error": error.message, "code": error.code}, headers=headers)


def session_token(request):
    """The browser session cookie, if it has the right shape."""
    token = request.COOKIES.get(SITE.cookie_name)
    return token if token and TOKEN.fullmatch(token) else None


def require_session(request, scope=tokens.READ):
    """Authenticate a request: browser cookie first, then a bearer token.

    The cookie path keeps the CSRF header requirement unchanged.  A bearer
    request needs none: an Authorization header is not something a cross-site
    page can attach without a CORS preflight this deployment never answers.
    """
    token = session_token(request)
    if token:
        user = current_user(token)
        if user is None:
            raise APIError(401, "session", "请先登录。")
        csrf = request.META.get("HTTP_X_CSRF_TOKEN", "")
        if not csrf.isascii() or not hmac.compare_digest(csrf_token(token), csrf):
            raise APIError(403, "csrf", "页面验证已失效，请刷新后重试。")
        return token, user
    raw = tokens_from_header(request)
    if raw:
        user, granted = tokens.authenticate(raw)
        if user is None:
            raise APIError(401, "token", "登录凭证无效，请重新登录。")
        if scope not in granted:
            raise APIError(403, "scope", "该令牌没有这项权限。")
        return None, service.user_dict(user)
    raise APIError(401, "session", "请先登录。")


def tokens_from_header(request):
    """The bearer token in Authorization, or None; malformed means 401."""
    if "Authorization" in duplicates(request):
        raise APIError(400, "invalid_body", "请求格式不正确。")
    header = request.META.get("HTTP_AUTHORIZATION")
    return tokens.parse_authorization(header) if header else None


def optional_identity(request, scope=tokens.READ):
    """The viewer for a public endpoint: None when anonymous, 403 on bad scope."""
    token = session_token(request)
    if token:
        return current_user(token)
    raw = tokens_from_header(request)
    if not raw:
        return None
    user, granted = tokens.authenticate(raw)
    if user is None:
        raise APIError(401, "token", "登录凭证无效，请重新登录。")
    if scope not in granted:
        raise APIError(403, "scope", "该令牌没有这项权限。")
    return service.user_dict(user)


def session_body(token):
    user, node = session_state(token)
    return {"user": user, "csrfToken": csrf_token(token) if user else None, "node": node}


def real_ip(request):
    peer = ipaddress.ip_address(request.META.get("REMOTE_ADDR") or "127.0.0.1")
    forwarded = request.META.get("HTTP_X_REAL_IP") if peer.is_loopback and SITE.secure else None
    try:
        return str(ipaddress.ip_address(forwarded)) if forwarded else str(peer)
    except ValueError:
        return str(peer)


# Read-only endpoints with a real per-request cost.  Identities follow the same
# "<action>:ip:<address>" shape the SQLite table stores.
READ_POLICIES = {
    "search": ("search:ip:", 40, 60),
    "gallery": ("gallery:ip:", 120, 60),
}


def limit_read(request, action):
    """Per-IP quota for search and the works feed, only when Redis answers.

    A search runs a recursive CTE plus LIKE, and every gallery row truncates a
    preview, so a crawler that stays inside the nginx burst can still saturate
    the database.  Counting these in Redis is cheap; counting them in SQLite
    would write a row per request, i.e. turn a crawl into a write storm on the
    very table we are protecting.  Without Redis they stay limited by nginx
    (the starfield_expensive zone) instead of silently degrading.
    """
    if not limiter.available():
        return
    prefix, maximum, window = READ_POLICIES[action]
    limiter.enforce([(prefix + real_ip(request), maximum, window)])


def limit(request, action, name=None):
    policies = {
        "register": [("register:ip:" + real_ip(request), 5, 3600)],
        "login": [("login:ip:" + real_ip(request), 30, 900),
                  ("login:user:" + str(name), 8, 900)],
        "password": [("password:ip:" + real_ip(request), 10, 900),
                     ("password:user:" + str(name), 5, 900)],
        "save": [("save:user:" + str(name), 120, 600)],
    }
    apply_rate_limit(policies[action])


def reject_json_constant(_):
    raise ValueError("Invalid JSON constant")


def unique_json_object(pairs):
    value = {}
    for key, item in pairs:
        if key in value:
            raise ValueError("Duplicate JSON key")
        value[key] = item
    return value


def bounded_json_structure(text):
    """Reject structural amplification before Python allocates a large graph.

    HTML is one quoted JSON string, so its brackets, commas and braces do not
    count against the budget.
    """
    quoted = escaped = False
    depth = tokens = 0
    for char in text:
        if quoted:
            if escaped:
                escaped = False
            elif char == "\\":
                escaped = True
            elif char == '"':
                quoted = False
        elif char == '"':
            quoted = True
        elif char in "{}[],:":
            tokens += 1
            if char in "[{":
                depth += 1
            elif char in "]}":
                depth -= 1
            if tokens > 2048 or depth > 16 or depth < 0:
                raise ValueError("JSON structure is too large")


def bounded_json_int(value):
    if len(value) > 20:
        raise ValueError("JSON integer too long")
    return int(value)


def finite_json_float(value):
    if len(value) > 64:
        raise ValueError("JSON number too long")
    number = float(value)
    if not math.isfinite(number):
        raise ValueError("JSON number not finite")
    return number


def duplicates(request):
    """Header names the client repeated in one request.

    The legacy service read every envelope header with get_all() and rejected a
    repeated value, which is what stops a smuggled second Origin or
    Content-Length.  starfield.server records the count because WSGI collapses
    repeated headers into a single environ value.
    """
    return request.META.get("STARFIELD_DUPLICATE_HEADERS") or ()


def read_body(request, maximum=MAX_BODY, authorize=False):
    """Validate envelope, authenticate, then read and strictly parse JSON."""
    repeated = duplicates(request)
    # A bearer client has no page behind it.  An Authorization header cannot be
    # attached cross-site without a preflight this deployment never answers, so
    # the Origin rule only guards the cookie flow; a request carrying both a
    # cookie and a header still follows the cookie rules.
    raw = tokens_from_header(request) if not session_token(request) else None
    if raw is None:
        origin = request.META.get("HTTP_ORIGIN")
        if "Origin" in repeated or origin != SITE.origin:
            raise APIError(403, "origin", "请求来源无效，请从本站页面操作。")
        site = request.META.get("HTTP_SEC_FETCH_SITE")
        if site not in (None, "same-origin", "none"):
            raise APIError(403, "origin", "请求来源无效。")
    content_type = request.META.get("CONTENT_TYPE", "")
    if "Content-Type" in repeated or content_type.split(";", 1)[0].strip().lower() != "application/json":
        raise APIError(415, "content_type", "请使用 JSON 格式提交。")
    if "Transfer-Encoding" in repeated or request.META.get("HTTP_TRANSFER_ENCODING"):
        raise APIError(400, "invalid_body", "请求格式不正确。")
    lengths = request.META.get("CONTENT_LENGTH") or ""
    # str.isdigit() also accepts characters such as "\u00b2" that int() rejects;
    # the legacy service accepted ASCII digits only.
    if "Content-Length" in repeated or not re.fullmatch(r"[0-9]{1,10}", lengths):
        raise APIError(400, "invalid_body", "请求长度无效。")
    length = int(lengths)
    if length > maximum:
        message = ("请求内容最多 12 MiB，请缩小 HTML 文件后重试。"
                   if maximum == MAX_BODY else "账号请求内容过大。")
        raise APIError(413, "body_too_large", message)
    authorized = require_session(request, tokens.WRITE) if authorize else None
    try:
        raw = request.read(length)
    except TimeoutError:
        # wsgiref applies REQUEST_TIMEOUT to the connection; the legacy service
        # answered 408 instead of blocking a worker thread forever.
        raise APIError(408, "timeout", "提交超时，请重试。") from None
    if len(raw) != length:
        raise APIError(400, "invalid_body", "提交内容不完整。")
    try:
        decoded = raw.decode("utf-8")
        bounded_json_structure(decoded)
        value = json.loads(decoded, object_pairs_hook=unique_json_object,
                           parse_constant=reject_json_constant,
                           parse_int=bounded_json_int, parse_float=finite_json_float)
        if not isinstance(value, dict):
            raise ValueError()
        # JSON escapes can carry lone surrogates that are not valid UTF-8.
        json.dumps(value, ensure_ascii=False).encode("utf-8")
    except (ValueError, UnicodeError, RecursionError):
        raise APIError(400, "invalid_json", "提交的 JSON 内容无效。") from None
    return value, authorized
