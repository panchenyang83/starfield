#!/usr/bin/env python3
"""Starfield API. Run with Python 3.10+, behind Nginx, bound to loopback.

Factory: create_server(database, origin, host='127.0.0.1', port=0, secure=True).
Only --dev enables the static dist preview and non-Secure development cookie.
"""
import argparse
import contextlib
import hmac
import http.cookies
import ipaddress
import json
import math
import mimetypes
import pathlib
import re
import socket
import sqlite3
import sys
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer
from socketserver import ThreadingMixIn
from urllib.parse import unquote, urlsplit

if __package__ in (None, ""):
    sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))
    from backend.security import APIError, SESSION_SECONDS, TOKEN, csrf_token, hash_password, password, token_hash, username, verify_password
    from backend.storage import Store
    from backend.validation import NODE_ID, validate_node
    from backend.spaces import Spaces
    from backend.files import Files
    from backend.space_routes import dispatch as dispatch_spaces, viewer
else:
    from .security import APIError, SESSION_SECONDS, TOKEN, csrf_token, hash_password, password, token_hash, username, verify_password
    from .storage import Store
    from .validation import NODE_ID, validate_node
    from .spaces import Spaces
    from .files import Files
    from .space_routes import dispatch as dispatch_spaces, viewer

MAX_BODY = 12 * 1024 * 1024
DIST = pathlib.Path(__file__).resolve().parents[1] / "dist"


def reject_json_constant(_):
    raise ValueError("Invalid JSON constant")


def unique_json_object(pairs):
    value = {}
    for key, item in pairs:
        if key in value:
            raise ValueError("Duplicate JSON key")
        value[key] = item
    return value


def bounded_json_structure(value):
    """Reject structural amplification before Python allocates a large object graph.

    HTML is one quoted JSON string, so its brackets, commas and braces do not count.
    """
    quoted = escaped = False
    depth = tokens = 0
    for char in value:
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


class APIServer(ThreadingMixIn, HTTPServer):
    daemon_threads = True
    request_queue_size = 32
    allow_reuse_address = True

    def __init__(self, address, store, origin, secure):
        self.store, self.origin, self.secure = store, origin, secure
        self.spaces = Spaces(store)
        self.files = Files(store,self.spaces,pathlib.Path(store.database).parent/'files')
        self.cookie_name = "__Host-starfield_session" if secure else "starfield_session"
        self.auth_slots = threading.BoundedSemaphore(2)
        self.worker_slots = threading.BoundedSemaphore(4)
        self.heavy_slots = threading.BoundedSemaphore(1)
        self.dummy_hash = hash_password("unusable-" + __import__("secrets").token_hex(24))
        super().__init__(address, APIHandler)

    def get_request(self):
        request, address = super().get_request()
        request.settimeout(15)
        return request, address

    def process_request(self, request, client_address):
        if not self.worker_slots.acquire(blocking=False):
            try:
                body = json.dumps({"error": "服务繁忙，请稍后再试。", "code": "overloaded"}, ensure_ascii=False).encode("utf-8")
                request.sendall(b'HTTP/1.1 503 Service Unavailable\r\nContent-Type: application/json; charset=utf-8\r\nConnection: close\r\nRetry-After: 3\r\nContent-Length: ' + str(len(body)).encode("ascii") + b'\r\n\r\n' + body)
            except OSError:
                pass
            self.shutdown_request(request)
            return
        try:
            super().process_request(request, client_address)
        except BaseException:
            self.worker_slots.release()
            raise

    def process_request_thread(self, request, client_address):
        try:
            super().process_request_thread(request, client_address)
        finally:
            self.worker_slots.release()

    def handle_error(self, request, client_address):
        # Never log cookies, password bodies, or exception traceback contents.
        print("Starfield request failed.", file=sys.stderr)


class APIHandler(BaseHTTPRequestHandler):
    server_version = "StarfieldAPI"
    sys_version = ""
    protocol_version = "HTTP/1.1"

    def log_message(self, format, *args):
        pass  # Nginx records request metadata without duplicating sensitive bodies here.

    def send_error(self, code, message=None, explain=None):
        self.respond(code, {"error": "请求格式不正确。", "code": "http_error"})

    def respond(self, status, body, cookie=None, headers=None):
        encoded = json.dumps(body, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
        self.send_bytes(status, encoded, "application/json; charset=utf-8", cookie, headers)

    def send_bytes(self, status, content, content_type, cookie=None, headers=None):
        self.close_connection = True
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(content)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Connection", "close")
        if cookie is not None:
            self.send_header("Set-Cookie", cookie)
        for name, value in (headers or {}).items():
            self.send_header(name, value)
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(content)

    def session_cookie(self, token):
        value = f"{self.server.cookie_name}={token}; Path=/; HttpOnly; SameSite=Lax; Max-Age={SESSION_SECONDS if token else 0}"
        return value + ("; Secure" if self.server.secure else "")

    def bearer(self):
        cookie = http.cookies.SimpleCookie()
        try:
            cookie.load(self.headers.get("Cookie", ""))
        except http.cookies.CookieError:
            return None
        value = cookie.get(self.server.cookie_name)
        token = value.value if value else None
        return token if token and TOKEN.fullmatch(token) else None

    def require_session(self):
        token = self.bearer()
        user = self.server.store.current_user(token_hash(token)) if token else None
        if user is None:
            raise APIError(401, "session", "请先登录。")
        csrf = self.headers.get("X-CSRF-Token", "")
        if not csrf.isascii() or not hmac.compare_digest(csrf_token(token), csrf):
            raise APIError(403, "csrf", "页面验证已失效，请刷新后重试。")
        return token, user

    def session_body(self, token):
        user, node = self.server.store.session(token_hash(token)) if token else (None, None)
        return {"user": user, "csrfToken": csrf_token(token) if user else None, "node": node}

    def body(self, maximum=MAX_BODY, authorize=False):
        if self.headers.get_all("Origin") != [self.server.origin]:
            raise APIError(403, "origin", "请求来源无效，请从本站页面操作。")
        if self.headers.get("Sec-Fetch-Site") not in (None, "same-origin", "none"):
            raise APIError(403, "origin", "请求来源无效。")
        types = self.headers.get_all("Content-Type") or []
        if len(types) != 1 or types[0].split(";", 1)[0].strip().lower() != "application/json":
            raise APIError(415, "content_type", "请使用 JSON 格式提交。")
        if self.headers.get("Transfer-Encoding"):
            raise APIError(400, "invalid_body", "请求格式不正确。")
        lengths = self.headers.get_all("Content-Length") or []
        if len(lengths) != 1 or not re.fullmatch(r"[0-9]{1,10}", lengths[0]):
            raise APIError(400, "invalid_body", "请求长度无效。")
        length = int(lengths[0])
        if length > maximum:
            message = "请求内容最多 12 MiB，请缩小 HTML 文件后重试。" if maximum == MAX_BODY else "账号请求内容过大。"
            raise APIError(413, "body_too_large", message)
        if authorize:
            self.authorized_session = self.require_session()
        try:
            raw = self.rfile.read(length)
        except (TimeoutError, socket.timeout):
            raise APIError(408, "timeout", "提交超时，请重试。") from None
        if len(raw) != length:
            raise APIError(400, "invalid_body", "提交内容不完整。")
        try:
            decoded = raw.decode("utf-8")
            bounded_json_structure(decoded)
            value = json.loads(decoded, object_pairs_hook=unique_json_object, parse_constant=reject_json_constant,
                               parse_int=bounded_json_int, parse_float=finite_json_float)
            if not isinstance(value, dict):
                raise ValueError()
            # JSON escape syntax can contain lone surrogate characters that are not valid UTF-8.
            json.dumps(value, ensure_ascii=False).encode("utf-8")
            return value
        except (ValueError, UnicodeError, RecursionError):
            raise APIError(400, "invalid_json", "提交的 JSON 内容无效。") from None

    def real_ip(self):
        peer = ipaddress.ip_address(self.client_address[0])
        # Production Nginx must overwrite X-Real-IP with $remote_addr, never append client input.
        forwarded = self.headers.get("X-Real-IP") if peer.is_loopback and self.server.secure else None
        try:
            return str(ipaddress.ip_address(forwarded)) if forwarded else str(peer)
        except ValueError:
            return str(peer)

    def limit(self, action, name=None):
        policies = {
            "register": [(f"register:ip:{self.real_ip()}", 5, 3600)],
            "login": [(f"login:ip:{self.real_ip()}", 30, 900), (f"login:user:{name}", 8, 900)],
            "password": [(f"password:ip:{self.real_ip()}", 10, 900), (f"password:user:{name}", 5, 900)],
            "save": [(f"save:user:{name}", 120, 600)],
        }
        self.server.store.rate_limit(policies[action])

    @contextlib.contextmanager
    def authenticate(self):
        if not self.server.auth_slots.acquire(blocking=False):
            raise APIError(503, "busy", "正在处理其他登录请求，请稍后重试。", 3)
        try:
            yield
        finally:
            self.server.auth_slots.release()

    def route_path(self):
        try:
            if re.search(r"%(?![0-9a-fA-F]{2})", self.path):
                raise ValueError()
            path = unquote(urlsplit(self.path).path, errors="strict")
            if "\x00" in path or "\\" in path:
                raise ValueError()
        except (ValueError, UnicodeError):
            raise APIError(400, "invalid_path", "请求地址无效。") from None
        return path

    def dispatch(self):
        path = self.route_path()
        if dispatch_spaces(self,path):
            return
        if not path.startswith("/api/"):
            return self.static(path)
        if self.command == "GET":
            if path == "/api/health":
                return self.respond(200, {"ok": True})
            if path == "/api/session":
                return self.respond(200, self.session_body(self.bearer()))
            if path == "/api/nodes":
                nodes, truncated = self.server.store.list_nodes()
                nodes = [self.server.spaces.filter_node(n) for n in nodes]
                return self.respond(200, {"nodes": nodes, "truncated": truncated})
            if path.startswith("/api/nodes/") and NODE_ID.fullmatch(path[len("/api/nodes/"):]):
                node = self.server.store.get_node(path[len("/api/nodes/"):])
                node = self.server.spaces.filter_node(node,viewer(self))
                if node:
                    return self.respond(200, {"node": node})
            raise APIError(404, "not_found", "没有找到这个星系。")
        routes = {("POST", "/api/auth/register"), ("POST", "/api/auth/login"),
                  ("POST", "/api/auth/logout"), ("POST", "/api/auth/password"), ("PUT", "/api/me/node")}
        if (self.command, path) not in routes:
            raise APIError(405, "method", "不支持这个操作。")
        data = self.body(MAX_BODY if path == "/api/me/node" else 4096,
                         authorize=path not in ("/api/auth/register", "/api/auth/login"))
        if path in ("/api/auth/register", "/api/auth/login"):
            name, key = username(data.get("username"))
            secret = password(data.get("password"))
            action = path.rsplit("/", 1)[1]
            self.limit(action, key)
            with self.authenticate():
                if action == "register":
                    token = self.server.store.register(name, key, hash_password(secret))
                else:
                    user = self.server.store.user_by_name(key)
                    valid = verify_password(secret, user["password_hash"] if user else self.server.dummy_hash)
                    if not valid or user is None:
                        raise APIError(401, "credentials", "用户名或密码不正确。")
                    token = self.server.store.login(user, user["password_hash"])
            return self.respond(201 if action == "register" else 200, self.session_body(token), self.session_cookie(token))
        token, user = self.authorized_session
        if path == "/api/auth/logout":
            self.server.store.logout(token_hash(token))
            return self.respond(200, {"ok": True}, self.session_cookie(""))
        if path == "/api/auth/password":
            old = password(data.get("currentPassword"))
            new = password(data.get("newPassword"))
            self.limit("password", user["id"])
            with self.authenticate():
                if not verify_password(old, user["password_hash"]):
                    raise APIError(401, "credentials", "当前密码不正确。")
                token = self.server.store.change_password(token_hash(token), user["password_hash"], hash_password(new))
            return self.respond(200, self.session_body(token), self.session_cookie(token))
        revision = data.get("revision")
        if "revision" not in data or (revision is not None and (type(revision) is not int or not 1 <= revision <= 2**53-1)):
            raise APIError(400, "invalid_revision", "星系版本无效，请刷新后重试。")
        node = validate_node(data.get("node"))
        self.limit("save", user["id"])
        return self.respond(200, {"node": self.server.store.save_node(token_hash(token), node, revision)})

    def static(self, path):
        if self.server.secure or self.command not in ("GET", "HEAD"):
            raise APIError(404, "not_found", "没有找到这个页面。")
        if any(part in ("..", ".") for part in path.split("/")):
            raise APIError(404, "not_found", "没有找到这个页面。")
        target = (DIST / (path.lstrip("/") or "index.html")).resolve()
        if not target.is_relative_to(DIST.resolve()) or not target.is_file():
            raise APIError(404, "not_found", "没有找到这个页面。")
        content_type = mimetypes.guess_type(target.name)[0] or "application/octet-stream"
        if target.suffix == ".js":
            content_type = "text/javascript"
        self.send_bytes(200, target.read_bytes(), content_type)

    def handle_api(self):
        acquired = False
        try:
            # Full HTML trees and large JSON parse/save operations share one memory budget.
            path = self.route_path()
            if (self.command == "PUT" or path == "/api/session" or
                    path.startswith(("/api/spaces/", "/api/uploads/")) or
                    path in ("/api/auth/login", "/api/auth/password") or
                    (self.command == "GET" and path.startswith("/api/nodes/"))):
                acquired = self.server.heavy_slots.acquire(timeout=5)
                if not acquired:
                    raise APIError(503, "busy", "服务正在处理较大的星系，请稍后重试。", 3)
            self.dispatch()
        except APIError as error:
            self.respond(error.status, {"error": error.message, "code": error.code},
                         headers={"Retry-After": str(max(1, error.retry_after))} if error.retry_after else None)
        except sqlite3.Error:
            self.respond(503, {"error": "数据服务暂时不可用，请稍后再试。", "code": "storage"})
        except (BrokenPipeError, ConnectionResetError, TimeoutError):
            self.close_connection = True
        except Exception:
            # Keep internal failures out of responses and logs; systemd still records this signal.
            print("Starfield internal request error.", file=sys.stderr)
            self.respond(500, {"error": "服务暂时出错，请稍后再试。", "code": "internal"})
        finally:
            if acquired:
                self.server.heavy_slots.release()

    do_GET = do_POST = do_PUT = do_DELETE = do_PATCH = do_HEAD = do_OPTIONS = handle_api


def create_server(database, origin, host="127.0.0.1", port=0, secure=True):
    parsed = urlsplit(origin)
    if (parsed.scheme != ("https" if secure else "http") or not parsed.hostname or parsed.path or
            parsed.query or parsed.fragment or parsed.username or parsed.password or origin.endswith("/")):
        raise ValueError("origin must be an exact HTTPS origin without a trailing slash (HTTP in dev)")
    if not ipaddress.ip_address(host).is_loopback:
        raise ValueError("API must bind to a loopback address behind Nginx")
    if not secure and parsed.hostname not in ("localhost", "127.0.0.1", "::1"):
        raise ValueError("Development origin must be loopback")
    return APIServer((host, port), Store(database), origin, secure)


def main():
    parser = argparse.ArgumentParser(description="Starfield account API")
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", default=8091, type=int)
    parser.add_argument("--database", required=True)
    parser.add_argument("--origin", default="https://star.wmmath.xin")
    parser.add_argument("--dev", action="store_true", help="Local static preview with an insecure dev cookie")
    args = parser.parse_args()
    server = create_server(args.database, args.origin, args.host, args.port, not args.dev)
    print(f"Starfield listening at {args.host}:{server.server_port}", flush=True)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()


if __name__ == "__main__":
    main()
