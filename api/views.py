"""The /api contract served by Django.

Each view keeps the legacy ordering: transport envelope, then authentication,
then body parsing, then revision/validation, then the store.  tests/test_accounts.py
runs unchanged against this module to prove the contract still holds.
"""
import contextlib
import re
import sys
import sqlite3
import threading

from . import service
from .http import (AUTH_BODY, MAX_BODY, bearer, error_response, json_response,
                   limit, read_body, session_body, session_cookie)
from .security import APIError, hash_password, password, username, verify_password
from .validation import NODE_ID, validate_node

# Verifying against a throwaway hash keeps unknown usernames as slow as known
# ones, so login latency does not disclose which accounts exist.
_DUMMY_HASH = hash_password("unusable-account-" + "x" * 32)

# scrypt is deliberately expensive; cap concurrent hashing per process the way
# the legacy server did, so a burst of logins cannot exhaust memory.
AUTH_SLOTS = threading.BoundedSemaphore(2)

BAD_PERCENT = re.compile(r"%(?![0-9a-fA-F]{2})")
MAX_REVISION = 2**53 - 1


@contextlib.contextmanager
def authenticate():
    if not AUTH_SLOTS.acquire(blocking=False):
        raise APIError(503, "busy", "正在处理其他登录请求，请稍后重试。", 3)
    try:
        yield
    finally:
        AUTH_SLOTS.release()


def register(request):
    data, _ = read_body(request, AUTH_BODY)
    name, key = username(data.get("username"))
    secret = password(data.get("password"))
    limit(request, "register")
    with authenticate():
        token = service.register(name, key, hash_password(secret))
    return json_response(201, session_body(token), cookie=session_cookie(token))


def login(request):
    data, _ = read_body(request, AUTH_BODY)
    name, key = username(data.get("username"))
    secret = password(data.get("password"))
    limit(request, "login", key)
    with authenticate():
        user = (service.User.objects.filter(username_key=key)
                .values("id", "username", "password_hash").first())
        stored = user["password_hash"] if user else _DUMMY_HASH
        if not verify_password(secret, stored) or user is None:
            raise APIError(401, "credentials", "用户名或密码不正确。")
        token = service.login(user, stored)
    return json_response(200, session_body(token), cookie=session_cookie(token))


def logout(request):
    data, (token, _user) = read_body(request, AUTH_BODY, authorize=True)
    service.logout(token)
    return json_response(200, {"ok": True}, cookie=session_cookie(""))


def change_password(request):
    data, (token, user) = read_body(request, AUTH_BODY, authorize=True)
    old = password(data.get("currentPassword"))
    new = password(data.get("newPassword"))
    limit(request, "password", user["id"])
    with authenticate():
        if not verify_password(old, user["password_hash"]):
            raise APIError(401, "credentials", "当前密码不正确。")
        fresh = service.change_password(token, user["password_hash"], hash_password(new))
    return json_response(200, session_body(fresh), cookie=session_cookie(fresh))


def save_node(request):
    data, (token, user) = read_body(request, MAX_BODY, authorize=True)
    revision = data.get("revision")
    if ("revision" not in data or
            (revision is not None and
             (isinstance(revision, bool) or not isinstance(revision, int)
              or not 1 <= revision <= MAX_REVISION))):
        raise APIError(400, "invalid_revision", "星系版本无效，请刷新后重试。")
    node = validate_node(data.get("node"))
    limit(request, "save", user["id"])
    return json_response(200, {"node": service.save_node(token, node, revision)})


def health(request):
    return json_response(200, {"ok": True})


def session(request):
    return json_response(200, session_body(bearer(request)))


def _viewer(request):
    token = bearer(request)
    user = service.current_user(token) if token else None
    return user["id"] if user else None


def nodes(request):
    published, truncated = service.list_nodes()
    viewer = _viewer(request)
    return json_response(200, {"nodes": [service.filter_node(node, viewer) for node in published],
                               "truncated": truncated})


def node(request, node_id):
    if not NODE_ID.fullmatch(node_id):
        raise APIError(404, "not_found", "没有找到这个星系。")
    published = service.get_node(node_id)
    if published is None:
        raise APIError(404, "not_found", "没有找到这个星系。")
    return json_response(200, {"node": service.filter_node(published, _viewer(request))})


WRITES = {("POST", "auth/register"): register, ("POST", "auth/login"): login,
          ("POST", "auth/logout"): logout, ("POST", "auth/password"): change_password,
          ("PUT", "me/node"): save_node}


def route_path(path):
    """Reject ambiguous request targets before routing."""
    if "\x00" in path or "\\" in path or BAD_PERCENT.search(path):
        raise APIError(400, "invalid_path", "请求地址无效。")
    return path.strip("/")


def api(request, path=""):
    """Single dispatch point so every failure keeps the legacy JSON envelope."""
    try:
        target = route_path(path)
        if request.method == "GET":
            if target == "health":
                return health(request)
            if target == "session":
                return session(request)
            if target == "nodes":
                return nodes(request)
            if target.startswith("nodes/"):
                return node(request, target[len("nodes/"):])
            raise APIError(404, "not_found", "没有找到这个星系。")
        handler = WRITES.get((request.method, target))
        if handler is None:
            raise APIError(405, "method", "不支持这个操作。")
        return handler(request)
    except APIError as error:
        return error_response(error)
    except sqlite3.Error:
        return json_response(503, {"error": "数据服务暂时不可用，请稍后再试。", "code": "storage"})
    except Exception:  # noqa: BLE001 - the contract forbids leaking tracebacks
        print("Starfield internal request error.", file=sys.stderr)
        return json_response(500, {"error": "服务暂时出错，请稍后再试。", "code": "internal"})

def fallback(request, path=""):
    """Non-API targets: JSON, exactly like the legacy service."""
    return error_response(APIError(404, "not_found", "没有找到这个页面。"))
