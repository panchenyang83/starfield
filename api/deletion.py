"""Owner-only subtree deletion with a checked preview and transactional file GC.

Ported from backend/deletion.py.  The confirmation token is a SHA-256 of the
exact rows a deletion would touch, so any edit between preview and confirm is
rejected with 409 instead of silently deleting newer content.
"""
import hashlib
import hmac
import json
import re
import time

from django.db import transaction
from django.db.models import F
from starfield import cache

from . import spaces as spaces_service
from .models import DeletedNode, Node, Space, SpaceFile, SpaceUpload, FileGC
from .spaces import fail
from .validation import summary

TOKEN = re.compile(r"[a-f0-9]{64}\Z")
NAME = re.compile(r"f-[a-f0-9]{32}(?:\.part)?\Z")
SPACE_FIELDS = ("id", "owner_id", "parent_id", "kind", "title", "visibility", "revision",
                "legacy_key", "created_at", "payload")


class NodeDeletion:
    def __init__(self, files):
        self.files = files

    def collect(self, owner, sid):
        target = spaces_service.row(sid)
        if not owner or target["owner_id"] != owner:
            fail(403, "只能删除自己创建的节点。")
        # Revision covers writing edits; don't load every potentially large note.
        owned = list(Space.objects.filter(owner_id=owner).order_by("id").values(*SPACE_FIELDS))
        for found in owned:
            if found["kind"] in ("writing", "legacy"):
                found["payload"] = "{}"
        children = {}
        for found in owned:
            children.setdefault(found["parent_id"], []).append(found)
        order, pending, seen = [], [target], set()
        while pending:
            found = pending.pop()
            if found["id"] in seen:
                fail(500, "空间关系异常，无法删除。")
            seen.add(found["id"])
            order.append(found)
            pending.extend(children.get(found["id"], []))
        root = target["legacy_key"] == "__root__"
        if root and len(order) != len(owned):
            fail(409, "账号存在未关联空间，请联系维护者后再删除根节点。")
        ids = {r["id"] for r in order}
        file_ids = {json.loads(r["payload"]).get("fileId") for r in order}
        # Preserve a file if another surviving space references it.
        for found in owned:
            if found["id"] not in ids:
                file_ids.discard(json.loads(found["payload"]).get("fileId"))
        file_rows = list(SpaceFile.objects.filter(owner_id=owner).order_by("id")
                         .values("id", "owner_id", "filename", "size", "mime", "created_at"))
        files = [r for r in file_rows if root or r["id"] in file_ids]
        upload_rows = list(SpaceUpload.objects.filter(owner_id=owner).order_by("id")
                           .values("id", "owner_id", "space_id", "filename", "size", "offset",
                                   "mime", "visibility", "revision", "created_at"))
        uploads = [r for r in upload_rows if r["space_id"] in ids]
        entry = (Node.objects.filter(user_id=owner)
                 .values("user_id", "node_id", "revision", "data", "summary_data",
                         "updated_at").first())
        fingerprint = json.dumps([sorted(order, key=lambda r: r["id"]), files, uploads, entry],
                                 sort_keys=True, separators=(",", ":")).encode()
        token = hashlib.sha256(fingerprint).hexdigest()
        return target, order, files, uploads, entry, root, token

    def preview(self, owner, sid):
        target, rows, files, uploads, _, root, token = self.collect(owner, sid)
        return {"title": target["title"], "spaces": len(rows), "files": len(files),
                "bytes": sum(r["size"] for r in files), "uploads": len(uploads),
                "root": root, "token": token}

    def delete(self, owner, sid, token):
        with transaction.atomic():
            target, rows, files, uploads, entry, root, expected = self.collect(owner, sid)
            if (not isinstance(token, str) or not TOKEN.fullmatch(token)
                    or not hmac.compare_digest(token, expected)):
                fail(409, "删除范围已变化，请重新查看范围并确认。", "conflict")
            names = {r["id"] for r in files}
            for upload in uploads:
                names.update((upload["id"], upload["id"] + ".part"))
                SpaceUpload.objects.filter(id=upload["id"], owner_id=owner).delete()
            for record in files:
                SpaceFile.objects.filter(id=record["id"], owner_id=owner).delete()
            for found in reversed(rows):
                Space.objects.filter(id=found["id"], owner_id=owner).delete()
            for name in names:
                if not NAME.fullmatch(name):
                    fail(500, "文件标识异常，无法删除。")
                FileGC.objects.get_or_create(name=name)
            node = json.loads(entry["data"]) if entry else None
            if root:
                if entry:
                    # Legacy: ON CONFLICT DO UPDATE SET revision=max(revision,
                    # excluded.revision).  A tombstone must never move back, or
                    # the root sid (derived from the generation) would repeat.
                    stored = (DeletedNode.objects.filter(user_id=owner)
                              .values_list("revision", flat=True).first())
                    DeletedNode.objects.update_or_create(
                        user_id=owner,
                        defaults={"revision": max(entry["revision"], stored or 0)})
                Node.objects.filter(user_id=owner).delete()
                node = None
            elif entry:
                removed = {r["legacy_key"] for r in rows if r["kind"] == "legacy"}
                if removed:
                    node["children"] = [c for c in node["children"] if c["id"] not in removed]
                    node["revision"] = entry["revision"] + 1
                    Node.objects.filter(user_id=owner).update(
                        data=json.dumps(node, ensure_ascii=False),
                        summary_data=json.dumps(summary(node), ensure_ascii=False),
                        revision=F("revision") + 1, updated_at=int(time.time()))
            if target["parent_id"]:
                Space.objects.filter(id=target["parent_id"]).update(revision=F("revision") + 1)
        # After the commit: a reader that loaded the graph must observe a miss.
        if entry:
            cache.bump("node:" + str(owner))
        self.files.cleanup_deleted()
        return {"ok": True, "root": root, "parentId": target["parent_id"], "node": node}
