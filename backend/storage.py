"""SQLite persistence. Every multi-row mutation uses one immediate transaction."""
import contextlib
import hashlib
import json
import pathlib
import sqlite3
import time
import uuid

from .security import APIError, SESSION_SECONDS, new_token, token_hash
from .validation import canonical_node, summary


class Store:
    def __init__(self, database):
        self.database = str(pathlib.Path(database).resolve())
        pathlib.Path(self.database).parent.mkdir(parents=True, exist_ok=True)
        with self.connection() as db:
            db.execute("PRAGMA journal_mode=WAL")
            db.executescript("""
                CREATE TABLE IF NOT EXISTS users (
                    id TEXT PRIMARY KEY, username TEXT NOT NULL, username_key TEXT UNIQUE NOT NULL,
                    password_hash TEXT NOT NULL, created_at INTEGER NOT NULL);
                CREATE TABLE IF NOT EXISTS sessions (
                    token_hash TEXT PRIMARY KEY, user_id TEXT NOT NULL REFERENCES users(id),
                    created_at INTEGER NOT NULL, expires_at INTEGER NOT NULL);
                CREATE INDEX IF NOT EXISTS sessions_user ON sessions(user_id);
                CREATE TABLE IF NOT EXISTS nodes (
                    user_id TEXT PRIMARY KEY REFERENCES users(id), node_id TEXT UNIQUE NOT NULL,
                    revision INTEGER NOT NULL, data TEXT NOT NULL, summary_data TEXT NOT NULL,
                    updated_at INTEGER NOT NULL);
                CREATE TABLE IF NOT EXISTS deleted_nodes (
                    user_id TEXT PRIMARY KEY REFERENCES users(id), revision INTEGER NOT NULL);
                CREATE TABLE IF NOT EXISTS rate_limits (
                    bucket TEXT PRIMARY KEY, count INTEGER NOT NULL, reset_at INTEGER NOT NULL);
            """)

    @contextlib.contextmanager
    def connection(self, write=False):
        db = sqlite3.connect(self.database, timeout=5, isolation_level=None)
        db.row_factory = sqlite3.Row
        db.execute("PRAGMA foreign_keys=ON")
        try:
            if write:
                db.execute("BEGIN IMMEDIATE")
            yield db
            if write:
                db.commit()
        except BaseException:
            if write:
                db.rollback()
            raise
        finally:
            db.close()

    @staticmethod
    def public_user(row):
        return {"id": row["id"], "username": row["username"]} if row else None

    @staticmethod
    def session_user(db, hashed_token):
        return db.execute("SELECT u.* FROM sessions s JOIN users u ON u.id=s.user_id "
                          "WHERE s.token_hash=? AND s.expires_at>?", (hashed_token, int(time.time()))).fetchone()

    def user_by_name(self, key):
        with self.connection() as db:
            row = db.execute("SELECT * FROM users WHERE username_key=?", (key,)).fetchone()
            return dict(row) if row else None

    @staticmethod
    def put_session(db, user_id, token):
        now = int(time.time())
        db.execute("DELETE FROM sessions WHERE expires_at<=?", (now,))
        # The newest ten sessions cover ordinary multi-device use without unlimited growth.
        db.execute("DELETE FROM sessions WHERE user_id=? AND token_hash NOT IN "
                   "(SELECT token_hash FROM sessions WHERE user_id=? ORDER BY created_at DESC, rowid DESC LIMIT 9)",
                   (user_id, user_id))
        db.execute("INSERT INTO sessions VALUES (?,?,?,?)", (token_hash(token), user_id, now, now+SESSION_SECONDS))

    def register(self, name, key, password_hash):
        user = {"id": str(uuid.uuid4()), "username": name}
        token = new_token()
        try:
            with self.connection(write=True) as db:
                db.execute("INSERT INTO users VALUES (?,?,?,?,?)", (user["id"], name, key, password_hash, int(time.time())))
                self.put_session(db, user["id"], token)
        except sqlite3.IntegrityError:
            raise APIError(409, "duplicate", "这个用户名已被使用。") from None
        return token

    def login(self, user, verified_hash):
        token = new_token()
        with self.connection(write=True) as db:
            current = db.execute("SELECT password_hash FROM users WHERE id=?", (user["id"],)).fetchone()
            if current is None or current["password_hash"] != verified_hash:
                raise APIError(401, "credentials", "用户名或密码不正确。")
            self.put_session(db, user["id"], token)
        return token

    def session(self, hashed_token):
        with self.connection() as db:
            user = self.session_user(db, hashed_token)
            if user is None:
                return None, None
            node = db.execute("SELECT data FROM nodes WHERE user_id=?", (user["id"],)).fetchone()
            return self.public_user(user), json.loads(node["data"]) if node else None

    def current_user(self, hashed_token):
        with self.connection() as db:
            row = self.session_user(db, hashed_token)
            return dict(row) if row else None

    def logout(self, hashed_token):
        with self.connection(write=True) as db:
            db.execute("DELETE FROM sessions WHERE token_hash=?", (hashed_token,))

    def change_password(self, hashed_token, old_hash, new_hash):
        token = new_token()
        with self.connection(write=True) as db:
            user = self.session_user(db, hashed_token)
            if user is None:
                raise APIError(401, "session", "请先登录。")
            changed = db.execute("UPDATE users SET password_hash=? WHERE id=? AND password_hash=?", (new_hash, user["id"], old_hash))
            if changed.rowcount != 1:
                raise APIError(409, "conflict", "密码已经发生变化，请重新登录。")
            db.execute("DELETE FROM sessions WHERE user_id=?", (user["id"],))
            self.put_session(db, user["id"], token)
        return token

    def save_node(self, hashed_token, node, revision):
        with self.connection(write=True) as db:
            user = self.session_user(db, hashed_token)
            if user is None:
                raise APIError(401, "session", "登录已失效，请重新登录。")
            row = db.execute("SELECT revision FROM nodes WHERE user_id=?", (user["id"],)).fetchone()
            if (row and row["revision"] != revision) or (not row and revision is not None):
                raise APIError(409, "conflict", "星系已在其他页面更新，请刷新后再修改。")
            deleted = db.execute('SELECT revision FROM deleted_nodes WHERE user_id=?',(user['id'],)).fetchone()
            output = canonical_node(node, self.public_user(user), (row["revision"] if row else deleted['revision'] if deleted else 0)+1)
            db.execute("INSERT INTO nodes VALUES (?,?,?,?,?,?) ON CONFLICT(user_id) DO UPDATE SET "
                       "revision=excluded.revision,data=excluded.data,summary_data=excluded.summary_data,updated_at=excluded.updated_at",
                       (user["id"], output["id"], output["revision"], json.dumps(output, ensure_ascii=False),
                        json.dumps(summary(output), ensure_ascii=False), int(time.time())))
            return output

    def list_nodes(self):
        with self.connection() as db:
            # Stored summaries ensure listing 500 large HTML spaces cannot consume gigabytes.
            rows = db.execute("SELECT summary_data FROM nodes ORDER BY updated_at DESC, node_id ASC LIMIT 501").fetchall()
            return [json.loads(row["summary_data"]) for row in rows[:500]], len(rows) > 500

    def get_node(self, node_id):
        with self.connection() as db:
            row = db.execute("SELECT data FROM nodes WHERE node_id=?", (node_id,)).fetchone()
            return json.loads(row["data"]) if row else None

    def rate_limit(self, policies):
        """Count attempts atomically; survive restarts and use only hashed identifiers."""
        now = int(time.time())
        with self.connection(write=True) as db:
            db.execute("DELETE FROM rate_limits WHERE reset_at<=?", (now,))
            for identity, limit, seconds in policies:
                bucket = hashlib.sha256(identity.encode("utf-8")).hexdigest()
                row = db.execute("SELECT count,reset_at FROM rate_limits WHERE bucket=?", (bucket,)).fetchone()
                if row and row["count"] >= limit:
                    raise APIError(429, "ratelimit", "尝试过于频繁，请稍后再试。", row["reset_at"]-now)
            for identity, limit, seconds in policies:
                bucket = hashlib.sha256(identity.encode("utf-8")).hexdigest()
                db.execute("INSERT INTO rate_limits VALUES (?,1,?) ON CONFLICT(bucket) DO UPDATE SET count=count+1",
                           (bucket, now+seconds))
