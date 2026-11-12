"""Persistence for accounts, sessions, nodes and the public listing.

Every multi-row mutation runs in one IMMEDIATE transaction (see the SQLite
transaction_mode in settings), which is what makes the revision check in
save_node race-free: the second writer waits, then observes the new revision.
"""
import hashlib
import itertools
import json
import time
import uuid

from django.db import IntegrityError, transaction
from django.db.models import Case, F, Value, When

from starfield import cache

from . import limits
from .models import (ApiToken, DeletedNode, ModerationEvent, Node, RateLimit,
                     Report, Session, Space, User)
from .responsibility import responsible_id as responsible_user_id
from .security import APIError, SESSION_SECONDS, new_token
from .validation import canonical_node, summary


def public_user(user):
    """The public shape, for a session User or the dictionary the token path returns."""
    if not user:
        return None
    if isinstance(user, dict):
        return {"id": user["id"], "username": user["username"]}
    return {"id": user.id, "username": user.username}


def user_dict(user):
    """The dictionary shape the request layer and the session cache speak."""
    return {"id": user.id, "username": user.username,
            "password_hash": user.password_hash,
            "primary_user_id": user.primary_user_id,
            "status": user.status, "account_kind": user.account_kind}


# Bumped when the cached session grew responsibility fields: an entry written
# by the previous release must read as a miss, not as a user without them.
SESSION_KEY = "sess2:"


def session_user(token):
    from .security import token_hash

    if not token:
        return None
    digest = token_hash(token)
    now = int(time.time())
    # A tombstone outlives the entry it masks, so a logout wins over a reader
    # that cached the row a moment before the delete committed.
    if cache.is_dead(digest):
        return None
    entry = cache.load(SESSION_KEY + digest)
    if entry and entry.get("expires", 0) > now:
        # Detached instance: callers read these attributes and nothing else.
        return User(id=entry["id"], username=entry["username"],
                    password_hash=entry["password_hash"],
                    primary_user_id=entry.get("primary_user_id"),
                    status=entry.get("status", "active"),
                    account_kind=entry.get("account_kind", "human"))
    row = (Session.objects.filter(token_hash=digest, expires_at__gt=now)
           .select_related("user").first())
    if row is None:
        return None
    user = row.user
    if not cache.is_dead(digest):
        cache.store(SESSION_KEY + digest,
                    {"id": user.id, "username": user.username,
                     "password_hash": user.password_hash,
                     "primary_user_id": user.primary_user_id,
                     "status": user.status, "account_kind": user.account_kind,
                     "expires": row.expires_at},
                    ttl=cache.SESSION_TTL)
    return user


def current_user(token):
    user = session_user(token)
    return user_dict(user) if user is not None else None


def node_data(user_id):
    """The stored star graph, cached against the owner's generation counter.

    The generation is read *before* the row so an entry can only claim a
    generation that predates the data it stores: a writer that bumps after
    committing therefore turns a racing entry into a miss, never a stale hit.
    """
    key = "node:" + str(user_id)
    generation = cache.generation(key)
    entry = cache.load(key)
    if entry and entry.get("generation") == generation:
        return entry.get("data")
    row = Node.objects.filter(user_id=user_id).values_list("data", flat=True).first()
    data = json.loads(row) if row else None
    if cache.enabled():
        cache.store(key, {"generation": generation, "data": data}, ttl=cache.TTL)
    return data


def session_state(token):
    user = current_user(token)
    if user is None:
        return None, None
    return {"id": user["id"], "username": user["username"]}, node_data(user["id"])


def _retire(digests):
    # Tombstone before the row goes away: a concurrent reader must not cache
    # what it is about to lose.
    for digest in digests:
        cache.mark_dead(digest)


def put_session(user_id, token):
    from .security import token_hash

    now = int(time.time())
    Session.objects.filter(expires_at__lte=now).delete()
    # The newest ten sessions cover ordinary multi-device use without unbounded growth.
    keep = list(Session.objects.filter(user_id=user_id)
                .order_by("-created_at", "-token_hash")
                .values_list("token_hash", flat=True)[:9])
    doomed = Session.objects.filter(user_id=user_id).exclude(token_hash__in=keep)
    if cache.enabled():
        _retire(list(doomed.values_list("token_hash", flat=True)))
    doomed.delete()
    Session.objects.create(token_hash=token_hash(token), user_id=user_id,
                           created_at=now, expires_at=now + SESSION_SECONDS)


def register(name, key, password_hash):
    token = new_token()
    try:
        with transaction.atomic():
            user = User.objects.create(id=str(uuid.uuid4()), username=name, username_key=key,
                                       password_hash=password_hash, created_at=int(time.time()))
            put_session(user.id, token)
    except IntegrityError:
        raise APIError(409, "duplicate", "这个用户名已被使用。") from None
    return token


def login(user, verified_hash):
    token = new_token()
    with transaction.atomic():
        current = User.objects.filter(id=user["id"]).values_list("password_hash", flat=True).first()
        if current is None or current != verified_hash:
            raise APIError(401, "credentials", "用户名或密码不正确。")
        put_session(user["id"], token)
    return token


def logout(token):
    from .security import token_hash

    digest = token_hash(token)
    if cache.enabled():
        _retire([digest])
    Session.objects.filter(token_hash=digest).delete()


def change_password(token, old_hash, new_hash):
    new = new_token()
    with transaction.atomic():
        user = session_user(token)
        if user is None:
            raise APIError(401, "session", "请先登录。")
        changed = User.objects.filter(id=user.id, password_hash=old_hash).update(password_hash=new_hash)
        if changed != 1:
            raise APIError(409, "conflict", "密码已经发生变化，请重新登录。")
        sessions = Session.objects.filter(user_id=user.id)
        if cache.enabled():
            _retire(list(sessions.values_list("token_hash", flat=True)))
        sessions.delete()
        put_session(user.id, new)
    return new


def _actor(actor):
    """A verified identity: a user dict, or a session token for older callers."""
    if isinstance(actor, dict):
        return actor
    user = session_user(actor)
    return None if user is None else user_dict(user)


def save_node(actor, node, revision):
    with transaction.atomic():
        user = _actor(actor)
        if user is None:
            raise APIError(401, "session", "登录已失效，请重新登录。")
        row = Node.objects.filter(user_id=user["id"]).values_list("revision", flat=True).first()
        if (row is not None and row != revision) or (row is None and revision is not None):
            raise APIError(409, "conflict", "星系已在其他页面更新，请刷新后再修改。")
        deleted = DeletedNode.objects.filter(user_id=user["id"]).values_list("revision", flat=True).first()
        base = row if row is not None else (deleted if deleted is not None else 0)
        output = canonical_node(node, {"id": user["id"], "username": user["username"]}, base + 1)
        # The row records who answers for the content, which is the principal
        # rather than the actor: an agent's writes belong to its owner.
        Node.objects.update_or_create(
            user_id=user["id"],
            defaults={"node_id": output["id"], "revision": output["revision"],
                      "data": json.dumps(output, ensure_ascii=False),
                      "summary_data": json.dumps(summary(output), ensure_ascii=False),
                      "responsible_user_id": responsible_user_id(user),
                      "updated_at": int(time.time())})
    # Bump after the commit: a reader that saw the old row must not be able to
    # publish it under the new generation.
    cache.bump("node:" + str(user["id"]))
    return output


def list_nodes():
    # Stored summaries keep a 500-node listing from loading gigabytes of HTML.
    rows = list(Node.objects.order_by("-updated_at", "node_id")
                .values_list("summary_data", flat=True)[:501])
    return [json.loads(row) for row in rows[:500]], len(rows) > 500


def get_node(node_id):
    data = Node.objects.filter(node_id=node_id).values_list("data", flat=True).first()
    return json.loads(data) if data else None


# Every request used to DELETE the expired rows before counting; with one
# request per page view that delete dominated the write transaction.  Counting
# now refreshes expired rows in place and sweeps only once every N requests.
CLEANUP_EVERY = 128
_requests = itertools.count(1)


def apply_rate_limit(policies):
    """Count attempts atomically; survive restarts and store only hashed identities."""
    if limits.enforce(policies):
        return
    _apply_sqlite_rate_limit(policies)


def _apply_sqlite_rate_limit(policies):
    now = int(time.time())
    buckets = [(hashlib.sha256(identity.encode("utf-8")).hexdigest(), limit, seconds)
               for identity, limit, seconds in policies]
    with transaction.atomic():
        stored = {bucket: (count, reset_at) for bucket, count, reset_at in
                  RateLimit.objects.filter(bucket__in=[bucket for bucket, _, _ in buckets])
                  .values_list("bucket", "count", "reset_at")}
        for bucket, limit, _seconds in buckets:
            row = stored.get(bucket)
            if row and row[1] > now and row[0] >= limit:
                raise APIError(429, "ratelimit", "尝试过于频繁，请稍后再试。",
                               max(row[1] - now, 0))
        for bucket, _limit, seconds in buckets:
            expired = Case(When(reset_at__lte=now, then=Value(1)), default=F("count") + 1)
            restart = Case(When(reset_at__lte=now, then=Value(now + seconds)),
                           default=F("reset_at"))
            updated = RateLimit.objects.filter(bucket=bucket).update(count=expired,
                                                                    reset_at=restart)
            if updated:
                continue
            try:
                RateLimit.objects.create(bucket=bucket, count=1, reset_at=now + seconds)
            except IntegrityError:
                # Another worker created the row between the update and the insert.
                RateLimit.objects.filter(bucket=bucket).update(count=F("count") + 1)
        if next(_requests) % CLEANUP_EVERY == 0:
            RateLimit.objects.filter(reset_at__lte=now).delete()


def _chain(sid):
    rows, seen = [], set()
    while sid:
        if sid in seen:
            raise APIError(500, "space", "空间关系异常。")
        seen.add(sid)
        row = (Space.objects.filter(id=sid)
               .values("id", "owner_id", "parent_id", "visibility").first())
        if row is None:
            raise APIError(404, "not_found", "空间不存在或不可访问。")
        rows.append(row)
        sid = row["parent_id"]
    return rows


def _allowed(sid, viewer):
    chain = _chain(sid)
    if chain[0]["owner_id"] != viewer and any(row["visibility"] != "public" for row in chain):
        raise APIError(404, "not_found", "空间不存在或不可访问。")
    return chain


def _space_index(rows):
    by_id = {row["id"]: row for row in rows}
    by_key = {row["legacy_key"]: row["id"] for row in rows if row["legacy_key"]}
    return by_id, by_key


def _allowed_in(row_id, by_id, viewer):
    """The in-memory form of _allowed(): owner first, then every ancestor public."""
    seen, rows, sid = set(), [], row_id
    while sid:
        if sid in seen:
            raise APIError(500, "space", "空间关系异常。")
        seen.add(sid)
        row = by_id.get(sid)
        if row is None:
            # A missing ancestor is exactly the legacy 404: never allowed.
            return False
        rows.append(row)
        sid = row["parent_id"]
    return rows[0]["owner_id"] == viewer or all(row["visibility"] == "public" for row in rows)


def _filter_one(node, viewer, owned, indexes):
    if node is None or (viewer is not None and node.get("ownerId") == viewer):
        return node
    result = {key: value for key, value in node.items() if key != "html"}
    owner = owned.get(node["id"])
    if owner is None:
        return result
    by_id, by_key = indexes.get(owner, ({}, {}))
    root = by_key.get("__root__")
    if root and not _allowed_in(root, by_id, viewer):
        result["children"] = []
        return result
    filtered = []
    for child in node.get("children", []):
        entry = by_key.get(child["id"])
        if entry and not _allowed_in(entry, by_id, viewer):
            continue
        filtered.append(child)
    result["children"] = filtered
    return result


def filter_nodes(nodes, viewer):
    """Filter a whole listing with two queries instead of a few per node.

    The old filter_node() looked up the owner and one space row per child, so a
    500-node anonymous page issued thousands of queries.  Owners and spaces are
    now fetched once for the batch and the ancestry walk happens in memory.
    """
    if not nodes:
        return []
    ids = [node["id"] for node in nodes
           if not (viewer is not None and node.get("ownerId") == viewer)]
    owned = (dict(Node.objects.filter(node_id__in=ids).values_list("node_id", "user_id"))
             if ids else {})
    rows = {}
    if owned:
        for row in (Space.objects.filter(owner_id__in=set(owned.values()))
                    .values("id", "owner_id", "parent_id", "visibility", "legacy_key")):
            rows.setdefault(row["owner_id"], []).append(row)
    indexes = {owner: _space_index(group) for owner, group in rows.items()}
    return [_filter_one(node, viewer, owned, indexes) for node in nodes]


def filter_node(node, viewer):
    """Public node endpoints must respect the privacy of migrated spaces."""
    if node is None or (viewer is not None and node.get("ownerId") == viewer):
        return node
    return filter_nodes([node], viewer)[0]

def suspend_principal(principal_id, reason="", operator=None, suspend=True):
    """Stop (or restore) one person and every agent working under them.

    Reads keep working: only writes are gated, so a person can still look at
    their own content and ask for a review.  Tokens are revoked on suspension
    because a script has no browser session to expire; sessions are kept so
    reinstatement needs no re-login.
    """
    if not principal_id:
        raise ValueError("suspend_principal() needs a principal id")
    now = int(time.time())
    with transaction.atomic():
        accounts = list(User.objects.filter(primary_user_id=principal_id)
                        .values_list("id", flat=True))
        if User.objects.filter(id=principal_id).exists():
            accounts.append(principal_id)
        if not accounts:
            raise ValueError("no such account")
        User.objects.filter(id__in=accounts).update(
            status="suspended" if suspend else "active")
        revoked = 0
        if suspend:
            revoked = ApiToken.objects.filter(user_id__in=accounts, state="active").update(
                state="revoked")
        ModerationEvent.objects.create(
            id=str(uuid.uuid4()), actor_user_id=principal_id,
            principal_user_id=principal_id,
            action="suspend" if suspend else "reinstate",
            target="user:" + principal_id, reason=str(reason or ""),
            operator_user_id=operator, created_at=now)
        if suspend:
            # Reports about the suspended accounts are settled by the action
            # itself: the queue keeps no duplicates for an already-handled case.
            Report.objects.filter(target_type="user", target_id__in=accounts,
                                  state="open").update(
                state="resolved", resolution="suspended", resolved_at=now)
    return accounts, revoked
