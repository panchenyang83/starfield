"""The /api contract served by Django.

Each view keeps the legacy ordering: transport envelope, then authentication,
then body parsing, then revision/validation, then the store.  tests/test_accounts.py
runs unchanged against this module to prove the contract still holds.
"""
import contextlib
import mimetypes
import re
import sys
import sqlite3

from pathlib import Path
from urllib.parse import quote

from django.conf import settings
from django.db import Error as DjangoDatabaseError
from django.http import FileResponse, HttpResponse

from . import deletion as deletion_service
from . import edges as edge_service
from . import files as file_service
from . import gallery as gallery_service
from . import readiness
from . import reports as report_service
from . import responsibility
from . import search as search_service
from . import service
from . import spaces as spaces_service
from . import tokens
from .http import (AUTH_BODY, MAX_BODY, SITE, duplicates, error_response,
                   json_response, limit, limit_read, optional_identity, read_body,
                   require_session, session_body, session_cookie, session_token)
from .security import APIError, hash_password, password, username, verify_password

from starfield import gate
from .validation import NODE_ID, validate_node

# Verifying against a throwaway hash keeps unknown usernames as slow as known
# ones, so login latency does not disclose which accounts exist.
_DUMMY_HASH = hash_password("unusable-account-" + "x" * 32)

# scrypt is deliberately expensive (32 MiB per hash), so the legacy server ran
# at most two hashes at once.  That cap is a shared gate now: in-process it was
# two per gunicorn worker, which is two times the memory the cap exists to
# bound.  Without Redis it degrades to this process's semaphore.

# The legacy service serialised one "heavy" request per process: full renders,
# uploads, logins and single-node reads waited up to five seconds for the slot
# and then answered 503 busy.  Without it a burst of 12 MiB saves would parse
# and allocate concurrently.  The slot lives in starfield/gate.py so that
# gunicorn's workers share it (Redis) instead of each allowing one.
HEAVY_TIMEOUT = 5

BAD_PERCENT = re.compile(r"%(?![0-9a-fA-F]{2})")
MAX_REVISION = 2**53 - 1

# Spaces, uploads and files share one dispatch table because their identifiers
# are opaque and their routes are positional; the legacy router did the same.
SID = re.compile(r"s-[a-f0-9]{32}\Z")
FID = re.compile(r"f-[a-f0-9]{32}\Z")
SPACE_PREFIXES = ("spaces/", "uploads/", "files/")
SPACES_BODY = 1024 * 1024
UPLOAD_LENGTH = re.compile(r"\d{1,8}\Z")
UPLOAD_OFFSET = re.compile(r"\d{1,10}\Z")
CSP = ("sandbox; default-src 'none'; img-src https: data:; "
       "style-src 'unsafe-inline' https:; font-src https: data:; media-src https: data:")
DIST = Path(settings.BASE_DIR) / "dist"
_FILES = {}


def files_service():
    """One Files per database directory; the root moves when tests switch DBs."""
    root = file_service.database_files_root()
    found = _FILES.get(str(root))
    if found is None:
        found = _FILES[str(root)] = file_service.Files(root)
    return found


@contextlib.contextmanager
def authenticate():
    handle = gate.AUTH.acquire(timeout=0)
    if handle is None:
        raise APIError(503, "busy", "正在处理其他登录请求，请稍后重试。", 3)
    try:
        yield
    finally:
        gate.AUTH.release(handle)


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
    if token is None:
        raise APIError(403, "session", "该操作需要浏览器会话。")
    service.logout(token)
    return json_response(200, {"ok": True}, cookie=session_cookie(""))


def change_password(request):
    data, (token, user) = read_body(request, AUTH_BODY, authorize=True)
    if token is None:
        raise APIError(403, "session", "该操作需要浏览器会话。")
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
    # A suspension blocks writes only; reading the map stays available.
    responsibility.ensure_writer(user)
    revision = data.get("revision")
    if ("revision" not in data or
            (revision is not None and
             (isinstance(revision, bool) or not isinstance(revision, int)
              or not 1 <= revision <= MAX_REVISION))):
        raise APIError(400, "invalid_revision", "星系版本无效，请刷新后重试。")
    node = validate_node(data.get("node"))
    limit(request, "save", user["id"])
    return json_response(200, {"node": service.save_node(user, node, revision)})


def health(request):
    return json_response(200, {"ok": True})


def readyz(request):
    """Readiness: 503 when the database or its disk is unusable.

    The host-level detail (paths, free bytes, pending migrations) is only
    attached when the request reached the loopback socket directly; a proxied
    public request gets the verdict and the per-check states, nothing more.
    """
    report = readiness.inspect()
    body = {"ok": report["ok"], "status": report["status"], "checks": report["checks"]}
    if readiness.is_local(request):
        body["detail"] = report["detail"]
    return json_response(200 if report["ok"] else 503, body)


def session(request):
    token = session_token(request)
    if token:
        return json_response(200, session_body(token))
    user = optional_identity(request)
    if user is None:
        return json_response(200, {"user": None, "csrfToken": None, "node": None})
    # A token client has no CSRF secret: it never sends one, and the header it
    # does send cannot be forged by a cross-site page.
    return json_response(200, {"user": service.public_user(user), "csrfToken": None,
                               "node": service.node_data(user["id"])})


def _viewer(request):
    user = optional_identity(request)
    return user["id"] if user else None


def nodes(request):
    published, truncated = service.list_nodes()
    # The legacy list is always the anonymous public summary: it passes no
    # viewer, so an owner does not see private children here (the detail route
    # is where ownership applies).
    return json_response(200, {"nodes": service.filter_nodes(published, None),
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
          ("PUT", "me/node"): save_node, ("POST", "reports"): report_service.create}


def file_download(target, record):
    """Stream a committed upload with the isolation headers the contract needs."""
    actual = target.stat().st_size
    if actual != record["size"]:
        # The row is authoritative for the browser's progress: advertising a
        # size the file does not have makes the client hang on a short read.
        raise APIError(404, "not_found", "文件尚未恢复，请联系站点维护者。")
    response = FileResponse(target.open("rb"), content_type=record["mime"])
    response["Content-Length"] = str(actual)
    response["Cache-Control"] = "no-store"
    response["X-Content-Type-Options"] = "nosniff"
    response["Referrer-Policy"] = "no-referrer"
    response["Content-Disposition"] = "inline; filename*=UTF-8''" + quote(record["filename"])
    response["Content-Security-Policy"] = CSP
    return response


def chunk_request(request):
    """Validate a raw upload slice before any byte is appended to the file."""
    repeated = duplicates(request)
    if "Origin" in repeated or request.META.get("HTTP_ORIGIN") != SITE.origin:
        raise APIError(403, "origin", "请求来源无效。")
    token, user = require_session(request, tokens.WRITE)
    if request.META.get("HTTP_SEC_FETCH_SITE") not in (None, "same-origin", "none"):
        raise APIError(403, "origin", "请求来源无效。")
    if "Content-Type" in repeated or request.META.get("CONTENT_TYPE") != "application/octet-stream":
        raise APIError(415, "space", "分片格式无效。")
    length = request.META.get("CONTENT_LENGTH") or ""
    offset = request.META.get("HTTP_X_UPLOAD_OFFSET") or ""
    if ("Content-Length" in repeated or not UPLOAD_LENGTH.fullmatch(length)
            or not UPLOAD_OFFSET.fullmatch(offset)
            or "Transfer-Encoding" in repeated or request.META.get("HTTP_TRANSFER_ENCODING")):
        raise APIError(400, "space", "上传长度无效。")
    return token, user, int(offset), int(length)


def spaces_dispatch(request, target):
    """Spaces, uploads and files, in the same precedence as the legacy router."""
    parts = [part for part in target.split("/") if part]
    method = request.method
    files = files_service()
    if method == "GET":
        viewer = _viewer(request)
        if len(parts) == 3 and parts[:2] == ["spaces", "root"]:
            return json_response(200, {"space": spaces_service.root(parts[2], viewer)})
        if len(parts) == 2 and parts[0] == "spaces" and SID.fullmatch(parts[1]):
            return json_response(200, {"space": spaces_service.view(parts[1], viewer)})
        if (len(parts) == 3 and parts[0] == "spaces" and SID.fullmatch(parts[1])
                and parts[2] == "edges"):
            return json_response(200, edge_service.listing(parts[1], viewer))
        if (len(parts) == 3 and parts[0] == "spaces" and SID.fullmatch(parts[1])
                and parts[2] == "delete-preview"):
            if viewer is None:
                raise APIError(401, "session", "请先登录。")
            return json_response(200, deletion_service.NodeDeletion(files).preview(viewer, parts[1]))
        if len(parts) == 2 and parts[0] == "uploads" and FID.fullmatch(parts[1]):
            if viewer is None:
                raise APIError(401, "session", "请先登录。")
            return json_response(200, {"upload": files.status(viewer, parts[1])})
        if len(parts) == 2 and parts[0] == "files" and FID.fullmatch(parts[1]):
            target_path, record = files.read(parts[1], viewer)
            return file_download(target_path, record)
        raise APIError(404, "not_found", "空间地址无效。")
    if method == "PUT" and len(parts) == 2 and parts[0] == "uploads" and FID.fullmatch(parts[1]):
        _token, user, offset, length = chunk_request(request)
        return json_response(200, {"upload": files.chunk(user["id"], parts[1], offset,
                                                         request, length)})
    if method not in ("POST", "PUT", "DELETE"):
        raise APIError(405, "space", "不支持此操作。")
    data, _authorized = read_body(request, SPACES_BODY, authorize=True)
    token, user = _authorized
    responsibility.ensure_writer(user)
    owner = user["id"]
    # What the row records as answerable: the principal, not the actor.
    answerable = responsibility.responsible_id(user)
    limit(request, "save", owner)
    if (len(parts) == 3 and parts[0] == "spaces" and SID.fullmatch(parts[1])
            and parts[2] == "children" and method == "POST"):
        return json_response(201, {"space": spaces_service.create(owner, parts[1], data,
                                                                    answerable)})
    if len(parts) == 2 and parts[0] == "spaces" and SID.fullmatch(parts[1]) and method == "PUT":
        return json_response(200, {"space": spaces_service.update(owner, parts[1], data,
                                                                    answerable)})
    if (len(parts) == 3 and parts[0] == "spaces" and SID.fullmatch(parts[1])
            and parts[2] == "uploads" and method == "POST"):
        return json_response(201, {"upload": files.start(owner, parts[1], data)})
    if (len(parts) == 3 and parts[0] == "uploads" and FID.fullmatch(parts[1])
            and parts[2] == "complete" and method == "POST"):
        return json_response(200, files.complete(owner, parts[1]))
    if len(parts) == 2 and parts[0] == "uploads" and FID.fullmatch(parts[1]) and method == "DELETE":
        files.cancel(owner, parts[1])
        return json_response(200, {"ok": True})
    if (len(parts) == 3 and parts[0] == "spaces" and SID.fullmatch(parts[1])
            and parts[2] == "edges" and method == "POST"):
        return json_response(201, {"edge": edge_service.create(owner, parts[1], data)})
    if (len(parts) == 4 and parts[0] == "spaces" and SID.fullmatch(parts[1])
            and parts[2] == "edges" and edge_service.EID.fullmatch(parts[3])
            and method == "DELETE"):
        return json_response(200, edge_service.remove(owner, parts[1], parts[3]))
    if len(parts) == 2 and parts[0] == "spaces" and SID.fullmatch(parts[1]) and method == "DELETE":
        return json_response(200, deletion_service.NodeDeletion(files).delete(
            owner, parts[1], data.get("deleteToken")))
    raise APIError(404, "not_found", "空间地址无效。")


def serve_static(request, path):
    """The --dev static preview; production serves dist from Nginx."""
    if SITE.secure or request.method not in ("GET", "HEAD"):
        raise APIError(404, "not_found", "没有找到这个页面。")
    if any(part in ("..", ".") for part in path.split("/")):
        raise APIError(404, "not_found", "没有找到这个页面。")
    # lstrip, not strip: the legacy preview only dropped leading slashes, so a
    # trailing one stayed part of the target (pathlib still normalises it).
    target = (DIST / (path.lstrip("/") or "index.html")).resolve()
    if not target.is_relative_to(DIST.resolve()) or not target.is_file():
        raise APIError(404, "not_found", "没有找到这个页面。")
    content_type = mimetypes.guess_type(target.name)[0] or "application/octet-stream"
    if target.suffix == ".js":
        content_type = "text/javascript"
    if request.method == "HEAD":
        response = HttpResponse(content_type=content_type)
        response["Content-Length"] = str(target.stat().st_size)
        return response
    response = FileResponse(target.open("rb"), content_type=content_type)
    if "Content-Disposition" in response:
        del response["Content-Disposition"]
    return response


def route_path(path):
    """Reject ambiguous request targets before routing."""
    if "\x00" in path or "\\" in path or BAD_PERCENT.search(path):
        raise APIError(400, "invalid_path", "请求地址无效。")
    # The legacy router compared the decoded path verbatim, so /api/health/
    # was a 404 rather than an alias.  Keep the same strictness here.
    return path


def heavy(method, target):
    """The routes the legacy service ran one at a time."""
    return (method == "PUT" or target in ("session", "auth/login", "auth/password")
            or target.startswith(("spaces/", "uploads/"))
            or (method == "GET" and target.startswith("nodes/")))


def drain_request(request):
    """Discard an unread request body before an early error answer.

    Closing a socket that still holds request bytes makes Windows send a TCP
    reset, and the client then reports ConnectionAbortedError instead of the
    405/400/403 the service actually sent.  Bounded so a slow or huge body is
    never drained here.
    """
    try:
        length = int(request.META.get("CONTENT_LENGTH") or 0)
    except (TypeError, ValueError):
        return
    if length <= 0 or length > 65536:
        return
    try:
        request.read(length)
    except Exception:  # noqa: BLE001 - draining must never mask the real error
        pass


def api(request, path=""):
    """Single dispatch point so every failure keeps the legacy JSON envelope."""
    slot = None
    try:
        target = route_path(path)
        if heavy(request.method, target):
            slot = gate.HEAVY.acquire(timeout=HEAVY_TIMEOUT)
            if slot is None:
                raise APIError(503, "busy", "服务正在处理较大的星系，请稍后重试。", 3)
        if target.startswith(SPACE_PREFIXES):
            return spaces_dispatch(request, target)
        if request.method == "GET":
            if target == "health":
                return health(request)
            if target == "readyz":
                return readyz(request)
            if target == "gallery":
                # The content side of the community: newest public works,
                # no session, no map.  Bounded by limit (1-20).
                limit_read(request, "gallery")
                return json_response(200, gallery_service.recent(request.GET.get("kind"),
                                                                 request.GET.get("limit")))
            if target == "search":
                # Public, read-only and bounded: the same envelope as every
                # other /api route, with no session required.
                limit_read(request, "search")
                return json_response(200, search_service.find(request.GET.get("q")))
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
        drain_request(request)
        return error_response(error)
    except (sqlite3.Error, DjangoDatabaseError):
        # Django wraps sqlite3 failures in django.db.utils.OperationalError,
        # which does not inherit sqlite3.Error; both must answer 503 storage.
        return json_response(503, {"error": "数据服务暂时不可用，请稍后再试。", "code": "storage"})
    except Exception:  # noqa: BLE001 - the contract forbids leaking tracebacks
        print("Starfield internal request error.", file=sys.stderr)
        return json_response(500, {"error": "服务暂时出错，请稍后再试。", "code": "internal"})
    finally:
        if slot is not None:
            gate.HEAVY.release(slot)


def fallback(request, path=""):
    """Non-API targets: the dev static preview, otherwise the legacy JSON 404."""
    try:
        route_path(path)
        return serve_static(request, path)
    except APIError as error:
        drain_request(request)
        return error_response(error)
    except (sqlite3.Error, DjangoDatabaseError):
        return json_response(503, {"error": "数据服务暂时不可用，请稍后再试。", "code": "storage"})
    except Exception:  # noqa: BLE001
        print("Starfield internal request error.", file=sys.stderr)
        return json_response(500, {"error": "服务暂时出错，请稍后再试。", "code": "internal"})

