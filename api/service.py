"""Persistence for accounts, sessions, nodes and the public listing.

Every multi-row mutation runs in one IMMEDIATE transaction (see the SQLite
transaction_mode in settings), which is what makes the revision check in
save_node race-free: the second writer waits, then observes the new revision.
"""
import hashlib
import json
import time
import uuid

from django.db import IntegrityError, transaction
from django.db.models import F

from .models import DeletedNode, Node, RateLimit, Session, Space, User
from .security import APIError, SESSION_SECONDS, new_token
from .validation import canonical_node, summary


def public_user(user):
    return {"id": user.id, "username": user.username} if user else None


def session_user(token):
    from .security import token_hash

    if not token:
        return None
    row = (Session.objects.filter(token_hash=token_hash(token),
                                  expires_at__gt=int(time.time()))
           .select_related("user").first())
    return row.user if row else None


def current_user(token):
    user = session_user(token)
    if user is None:
        return None
    return {"id": user.id, "username": user.username, "password_hash": user.password_hash}


def session_state(token):
    user = current_user(token)
    if user is None:
        return None, None
    row = Node.objects.filter(user_id=user["id"]).values_list("data", flat=True).first()
    return {"id": user["id"], "username": user["username"]}, json.loads(row) if row else None


def put_session(user_id, token):
    from .security import token_hash

    now = int(time.time())
    Session.objects.filter(expires_at__lte=now).delete()
    # The newest ten sessions cover ordinary multi-device use without unbounded growth.
    keep = list(Session.objects.filter(user_id=user_id)
                .order_by("-created_at", "-token_hash")
                .values_list("token_hash", flat=True)[:9])
    Session.objects.filter(user_id=user_id).exclude(token_hash__in=keep).delete()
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

    Session.objects.filter(token_hash=token_hash(token)).delete()


def change_password(token, old_hash, new_hash):
    new = new_token()
    with transaction.atomic():
        user = session_user(token)
        if user is None:
            raise APIError(401, "session", "请先登录。")
        changed = User.objects.filter(id=user.id, password_hash=old_hash).update(password_hash=new_hash)
        if changed != 1:
            raise APIError(409, "conflict", "密码已经发生变化，请重新登录。")
        Session.objects.filter(user_id=user.id).delete()
        put_session(user.id, new)
    return new


def save_node(token, node, revision):
    with transaction.atomic():
        user = session_user(token)
        if user is None:
            raise APIError(401, "session", "登录已失效，请重新登录。")
        row = Node.objects.filter(user_id=user.id).values_list("revision", flat=True).first()
        if (row is not None and row != revision) or (row is None and revision is not None):
            raise APIError(409, "conflict", "星系已在其他页面更新，请刷新后再修改。")
        deleted = DeletedNode.objects.filter(user_id=user.id).values_list("revision", flat=True).first()
        base = row if row is not None else (deleted if deleted is not None else 0)
        output = canonical_node(node, {"id": user.id, "username": user.username}, base + 1)
        Node.objects.update_or_create(
            user_id=user.id,
            defaults={"node_id": output["id"], "revision": output["revision"],
                      "data": json.dumps(output, ensure_ascii=False),
                      "summary_data": json.dumps(summary(output), ensure_ascii=False),
                      "updated_at": int(time.time())})
        return output


def list_nodes():
    # Stored summaries keep a 500-node listing from loading gigabytes of HTML.
    rows = list(Node.objects.order_by("-updated_at", "node_id")
                .values_list("summary_data", flat=True)[:501])
    return [json.loads(row) for row in rows[:500]], len(rows) > 500


def get_node(node_id):
    data = Node.objects.filter(node_id=node_id).values_list("data", flat=True).first()
    return json.loads(data) if data else None


def apply_rate_limit(policies):
    """Count attempts atomically; survive restarts and store only hashed identities."""
    now = int(time.time())
    with transaction.atomic():
        RateLimit.objects.filter(reset_at__lte=now).delete()
        checked = []
        for identity, limit, seconds in policies:
            bucket = hashlib.sha256(identity.encode("utf-8")).hexdigest()
            row = RateLimit.objects.filter(bucket=bucket).values_list("count", "reset_at").first()
            if row and row[0] >= limit:
                raise APIError(429, "ratelimit", "尝试过于频繁，请稍后再试。", row[1] - now)
            checked.append((bucket, seconds))
        for bucket, seconds in checked:
            _, created = RateLimit.objects.get_or_create(
                bucket=bucket, defaults={"count": 1, "reset_at": now + seconds})
            if not created:
                RateLimit.objects.filter(bucket=bucket).update(count=F("count") + 1)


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


def filter_node(node, viewer):
    """Public node endpoints must respect the privacy of migrated spaces."""
    if node is None or (viewer is not None and node.get("ownerId") == viewer):
        return node
    result = {key: value for key, value in node.items() if key != "html"}
    owner = Node.objects.filter(node_id=node["id"]).values_list("user_id", flat=True).first()
    if owner is None:
        return result
    root = (Space.objects.filter(owner_id=owner, legacy_key="__root__")
            .values_list("id", flat=True).first())
    if root:
        try:
            _allowed(root, viewer)
        except APIError:
            result["children"] = []
            return result
    filtered = []
    for child in node.get("children", []):
        entry = (Space.objects.filter(owner_id=owner, legacy_key=child["id"])
                 .values_list("id", flat=True).first())
        if entry:
            try:
                _allowed(entry, viewer)
            except APIError:
                continue
        filtered.append(child)
    result["children"] = filtered
    return result
