"""Explicit references between spaces.

A reference is an edge from a space you own to another space you can see.  The
map draws relationships as proximity, which is a guess; an edge is a statement.
Edges are small, owner-scoped rows so they cannot leak a private space: both
directions are filtered by the same visibility rule the spaces themselves use.
"""
import re
import time
import uuid

from django.db import IntegrityError

from . import spaces
from .models import Edge, Space, User
from .security import APIError

SID = re.compile(r"s-[a-f0-9]{32}\Z")
EID = re.compile(r"e-[a-f0-9]{32}\Z")
LABEL_MAX = 40
PAGE = 100


def fail(status, message, code="edge"):
    raise APIError(status, code, message)


def identifier(value, message):
    if not isinstance(value, str) or not SID.fullmatch(value):
        fail(400, message)
    return value


def label_of(value):
    if value is None:
        return ""
    if not isinstance(value, str):
        fail(400, "引用说明必须是文字。")
    text = value.strip()
    if len(text) > LABEL_MAX:
        fail(400, "引用说明最多 40 个字符。")
    if any(ord(c) < 32 for c in text):
        fail(400, "引用说明包含无效字符。")
    return text


def cards(ids):
    """Titles for the spaces an edge points at, in one query."""
    rows = list(Space.objects.filter(id__in=list(ids)).values(
        "id", "title", "kind", "visibility", "owner_id"))
    if not rows:
        return {}
    names = dict(User.objects.filter(id__in={row["owner_id"] for row in rows})
                 .values_list("id", "username"))
    return {row["id"]: {"id": row["id"], "title": row["title"], "kind": row["kind"],
                        "visibility": row["visibility"],
                        "owner": names.get(row["owner_id"], "")}
            for row in rows}


def listing(sid, viewer):
    """Edges touching one space; 404 unless the viewer may see the space."""
    rows = spaces.allowed(sid, viewer)
    outgoing = list(Edge.objects.filter(source_id=sid)
                    .order_by("-created_at", "id")
                    .values("id", "label", "target_id", "created_at")[:PAGE])
    incoming = list(Edge.objects.filter(target_id=sid)
                    .order_by("-created_at", "id")
                    .values("id", "label", "source_id", "created_at")[:PAGE])
    found = cards({edge["target_id"] for edge in outgoing} | {edge["source_id"] for edge in incoming})
    own = viewer is not None and rows[0]["owner_id"] == viewer

    def item(edge, key):
        space = found.get(edge[key])
        if space is None:
            return None
        if space["visibility"] != "public" and not own:
            return None
        return {"id": edge["id"], "label": edge["label"], "createdAt": edge["created_at"],
                "space": space}

    return {"outgoing": [x for x in (item(edge, "target_id") for edge in outgoing) if x],
            "incoming": [x for x in (item(edge, "source_id") for edge in incoming) if x],
            "own": own}


def create(viewer, sid, data):
    rows = spaces.allowed(sid, viewer)
    if rows[0]["owner_id"] != viewer:
        fail(403, "只有空间主人可以添加引用。")
    target = identifier(data.get("to"), "请选择要引用的空间。")
    if target == sid:
        fail(400, "不能引用空间本身。")
    spaces.allowed(target, viewer)
    label = label_of(data.get("label"))
    now = int(time.time())
    edge_id = "e-" + uuid.uuid4().hex
    try:
        Edge.objects.create(id=edge_id, owner_id=viewer, source_id=sid, target_id=target,
                            label=label, created_at=now)
    except IntegrityError:
        fail(409, "这个引用已经存在。")
    space = cards([target]).get(target, {"id": target})
    return {"id": edge_id, "label": label, "createdAt": now, "space": space}


def remove(viewer, sid, eid):
    spaces.allowed(sid, viewer)
    found = Edge.objects.filter(id=eid, source_id=sid).values("owner_id").first()
    if found is None:
        fail(404, "引用不存在或不可访问。", "not_found")
    if found["owner_id"] != viewer:
        fail(403, "只有空间主人可以移除引用。")
    Edge.objects.filter(id=eid).delete()
    return {"ok": True}
