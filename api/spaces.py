"""Independent spaces, iterative ancestry and inherited privacy.

Ported from backend/spaces.py onto the ORM models; the SQL shapes (and therefore
the observable behaviour) stay the same so the HTTP contract tests run unchanged.
"""
import json
import time
import uuid

from django.db import transaction
from django.db.models import F

from .models import DeletedNode, Node, Space
from .security import APIError

KINDS = {"galaxy", "study", "writing", "drawing", "html"}

FIELDS = ("id", "owner_id", "parent_id", "kind", "title", "visibility", "revision",
          "payload", "legacy_key", "created_at")


def fail(status, message, code="space"):
    raise APIError(status, code, message)


def title(value):
    if not isinstance(value, str) or not 1 <= len(value.strip()) <= 80:
        fail(400, "名称请填写 1–80 个字符。")
    if any(ord(c) < 32 for c in value):
        fail(400, "名称包含无效字符。")
    return value.strip()


def visibility(value):
    if value not in ("public", "private"):
        fail(400, "请选择公开或私有。")
    return value


def row(sid):
    found = Space.objects.filter(id=sid).values(*FIELDS).first()
    if found is None:
        fail(404, "空间不存在或不可访问。", "not_found")
    return found


def chain(sid):
    rows, seen = [], set()
    while sid:
        if sid in seen:
            fail(500, "空间关系异常。")
        seen.add(sid)
        found = Space.objects.filter(id=sid).values(*FIELDS).first()
        if found is None:
            fail(404, "空间不存在或不可访问。", "not_found")
        rows.append(found)
        sid = found["parent_id"]
    return rows


def allowed(sid, viewer):
    rows = chain(sid)
    if rows[0]["owner_id"] != viewer and any(r["visibility"] != "public" for r in rows):
        fail(404, "空间不存在或不可访问。", "not_found")
    return rows


def brief(found):
    result = {key: found[key] for key in
              ("id", "owner_id", "parent_id", "kind", "title", "visibility", "revision")}
    if found["kind"] == "legacy":
        result["legacyId"] = found["legacy_key"]
    return result


def view(sid, viewer):
    rows = allowed(sid, viewer)
    found = rows[0]
    own = found["owner_id"] == viewer
    children = list(Space.objects.filter(parent_id=sid)
                    .order_by("created_at", "id").values(*FIELDS)[:500])
    result = brief(found)
    result.update(payload=json.loads(found["payload"]), own=own,
                  ancestors=[brief(r) for r in reversed(rows[1:])],
                  children=[brief(r) for r in children if own or r["visibility"] == "public"])
    return result


def root(node_id, viewer):
    with transaction.atomic():
        entry = Node.objects.filter(node_id=node_id).values(
            "user_id", "data", "revision", "responsible_user_id").first()
        if entry is None:
            fail(404, "请先创建主星系。", "not_found")
        owner = entry["user_id"]
        # The materialised space inherits the node's responsibility, so an
        # agent's galaxy keeps pointing at the person who answers for it.
        responsible = entry["responsible_user_id"] or owner
        node = json.loads(entry["data"])
        deleted = DeletedNode.objects.filter(user_id=owner).values_list("revision", flat=True).first()
        generation = ":" + str(deleted) if deleted is not None else ""
        sid = "s-" + uuid.uuid5(uuid.NAMESPACE_URL, "starfield-root:" + owner + generation).hex
        now = int(time.time())
        previous = Space.objects.filter(id=sid).values_list("payload", flat=True).first()
        migrate = previous is None or json.loads(previous).get("nodeRevision") != entry["revision"]
        Space.objects.get_or_create(id=sid, defaults={
            "owner_id": owner, "parent": None, "kind": "galaxy", "title": node["name"],
            "visibility": "public", "revision": 1, "payload": "{}",
            "legacy_key": "__root__", "created_at": now,
            "responsible_user_id": responsible})
        # A root materialised before 0006 (or by an agent whose node still has
        # no responsible row) heals on the next read; the alternative is a
        # galaxy that never names anyone.
        Space.objects.filter(id=sid, responsible_user_id__isnull=True).update(
            responsible_user_id=responsible)
        for child in (node.get("children", []) if migrate else []):
            cid = "s-" + uuid.uuid5(uuid.NAMESPACE_URL,
                                    owner + ":" + child["id"] + generation).hex
            existing = Space.objects.filter(owner_id=owner, legacy_key=child["id"]).first()
            if existing is None:
                Space.objects.create(id=cid, owner_id=owner, parent_id=sid, kind="legacy",
                                     title=child["title"], visibility="public", revision=1,
                                     payload=json.dumps(child, ensure_ascii=False),
                                     legacy_key=child["id"], created_at=now,
                                     responsible_user_id=responsible)
            else:
                # The legacy upsert refreshed only the payload of a known child;
                # the mirror also inherits the node's responsibility.
                Space.objects.filter(id=existing.id).update(
                    payload=json.dumps(child, ensure_ascii=False),
                    responsible_user_id=responsible)
        if migrate:
            Space.objects.filter(id=sid).update(
                payload=json.dumps({"nodeRevision": entry["revision"]}))
    return view(sid, viewer)


def create(owner, parent_id, data, responsible=None):
    """Create a child space; responsible names who answers for it.

    The argument defaults to the owner so the existing callers (and the old
    contract) keep working; the HTTP layer passes the principal explicitly.
    """
    kind = data.get("kind")
    if kind not in KINDS:
        fail(400, "请选择有效模板。")
    name, access = title(data.get("title")), visibility(data.get("visibility", "private"))
    with transaction.atomic():
        parent = row(parent_id)
        if parent["owner_id"] != owner:
            fail(403, "只能在自己的星系内创建空间。")
        if parent["kind"] != "galaxy":
            fail(400, "请在星系空间内创建子空间。")
        if Space.objects.filter(parent_id=parent_id).count() >= 500:
            fail(400, "当前层最多 500 个空间，请另建一层星系。")
        if Space.objects.filter(owner_id=owner).count() >= 10000:
            fail(400, "账号空间数量已达上限。")
        sid = "s-" + uuid.uuid4().hex
        payload = {"text": ""} if kind == "writing" else {}
        Space.objects.create(id=sid, owner_id=owner, parent_id=parent_id, kind=kind,
                             title=name, visibility=access, revision=1,
                             payload=json.dumps(payload), legacy_key=None,
                             created_at=int(time.time()),
                             responsible_user_id=responsible or owner)
        return view(sid, owner)


def update(owner, sid, data, responsible=None):
    with transaction.atomic():
        found = row(sid)
        if found["owner_id"] != owner:
            fail(403, "只能修改自己的空间。")
        revision = data.get("revision")
        if isinstance(revision, bool) or not isinstance(revision, int) or revision != found["revision"]:
            fail(409, "此空间已在其他页面更新。请保留草稿，重新打开后再保存。", "conflict")
        name = title(data.get("title", found["title"]))
        access = visibility(data.get("visibility", found["visibility"]))
        payload = json.loads(found["payload"])
        if "payload" in data:
            incoming = data["payload"]
            if (found["kind"] != "writing" or not isinstance(incoming, dict)
                    or not isinstance(incoming.get("text"), str)):
                fail(400, "此空间内容格式无效。")
            if len(incoming["text"].encode("utf-8")) > 256 * 1024:
                fail(413, "文案最多 256 KiB；更大的笔记请上传至书房。")
            payload = {"text": incoming["text"]}
        changes = {"title": name, "visibility": access,
                   "payload": json.dumps(payload, ensure_ascii=False),
                   "revision": F("revision") + 1}
        if responsible:
            # Re-asserting it also repairs rows written before 0006 was adopted.
            changes["responsible_user_id"] = responsible
        Space.objects.filter(id=sid).update(**changes)
        return view(sid, owner)
