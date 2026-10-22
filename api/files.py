"""Disk-backed uploads, transactional quota reservations and authorized reads.

Ported from backend/files.py: the same length checks, the same single source of
truth (space_uploads rows) and the same "copy on commit, unlink after commit"
ordering that keeps a retried complete() from creating a second book.
"""
import json
import os
import shutil
import time
import uuid
from pathlib import Path

from django.db import DatabaseError, connection, transaction
from django.db.models import F, Sum

from . import spaces as spaces_service
from .models import Space, SpaceFile, SpaceUpload, FileGC
from .security import APIError
from .spaces import fail, title, visibility

MIB = 1024 * 1024
PART = ".part"


def database_files_root():
    """Files live beside the database, exactly like the legacy service."""
    database = connection.settings_dict["NAME"]
    return Path(database).resolve().parent / "files"


def _space_ids_with_file(fid, owner=None):
    sql = "SELECT id FROM spaces WHERE json_extract(payload,'$.fileId')=%s"
    params = [fid]
    if owner is not None:
        sql += " AND owner_id=%s"
        params.append(owner)
    with connection.cursor() as cursor:
        cursor.execute(sql, params)
        return [row[0] for row in cursor.fetchall()]


class Files:
    chunk_size = MIB
    file_limit = 50 * MIB
    account_limit = 500 * MIB

    def __init__(self, directory, reserve_free=1024 * MIB):
        self.directory = Path(directory).resolve()
        self.directory.mkdir(parents=True, exist_ok=True, mode=0o700)
        self.reserve_free = reserve_free

    def cleanup_deleted(self):
        with transaction.atomic():
            names = list(FileGC.objects.values_list("name", flat=True))
            for name in names:
                try:
                    (self.directory / name).unlink(missing_ok=True)
                except OSError:
                    continue
                FileGC.objects.filter(name=name).delete()

    def disk(self, additional=0):
        if shutil.disk_usage(self.directory).free < self.reserve_free + additional:
            fail(507, "服务器剩余磁盘不足，请先清理文件或扩容。", "disk_full")

    def upload(self, owner, uid):
        found = (SpaceUpload.objects.filter(id=uid, owner_id=owner)
                 .values("id", "owner_id", "space_id", "filename", "size", "offset",
                         "mime", "visibility", "revision", "created_at").first())
        if found is None:
            fail(404, "上传任务不存在或已过期，请重新上传。", "not_found")
        return found

    def start(self, owner, sid, data):
        self.cleanup_deleted()
        name = data.get("filename")
        if (not isinstance(name, str) or len(name) > 200 or "/" in name or "\\" in name
                or any(ord(c) < 32 for c in name)):
            fail(400, "文件名无效。")
        size = data.get("size")
        if isinstance(size, bool) or not isinstance(size, int) or not 1 <= size <= self.file_limit:
            fail(413, "单个文件需为 1 字节到 50 MiB。")
        access = visibility(data.get("visibility", "private"))
        now = int(time.time())
        with transaction.atomic():
            stale = list(SpaceUpload.objects.filter(created_at__lt=now - 86400)
                         .values_list("id", flat=True))
            for row_id in stale:
                (self.directory / (row_id + PART)).unlink(missing_ok=True)
                if not SpaceFile.objects.filter(id=row_id).exists():
                    (self.directory / row_id).unlink(missing_ok=True)
            SpaceUpload.objects.filter(created_at__lt=now - 86400).delete()
            space = spaces_service.row(sid)
            if space["owner_id"] != owner:
                fail(403, "只能上传到自己的空间。")
            revision = data.get("revision")
            if space["kind"] in ("study", "html") and name.lower().endswith((".html", ".htm")):
                mime = "text/html; charset=utf-8"
                if space["kind"] == "html" and (isinstance(revision, bool)
                                                or not isinstance(revision, int)
                                                or revision != space["revision"]):
                    fail(409, "HTML 空间已在其他页面更新，请重新进入后再上传。", "conflict")
                if (space["kind"] == "study" and
                        Space.objects.filter(parent_id=sid).count() >= 500):
                    fail(400, "当前书房最多 500 本书，请新建书房。")
            elif space["kind"] == "study" and name.lower().endswith(".pdf"):
                mime = "application/pdf"
                if Space.objects.filter(parent_id=sid).count() >= 500:
                    fail(400, "当前书房最多 500 本书，请新建书房。")
            elif space["kind"] == "drawing" and name.lower().endswith(".png"):
                mime = "image/png"
                if (isinstance(revision, bool) or not isinstance(revision, int)
                        or revision != space["revision"]):
                    fail(409, "画稿已在其他页面更新，请先导出再重新打开。", "conflict")
            else:
                fail(400, "书房支持 HTML 或 PDF；自定义空间支持 HTML；画稿支持 PNG。")
            used = SpaceFile.objects.filter(owner_id=owner).aggregate(total=Sum("size"))["total"] or 0
            reserved = (SpaceUpload.objects.filter(owner_id=owner)
                        .aggregate(total=Sum("size"))["total"] or 0)
            if used + reserved + size > self.account_limit:
                fail(413, "账号文件空间已满（500 MiB），请删除不需要的书或画稿。", "quota")
            pending = (SpaceUpload.objects
                       .aggregate(total=Sum(F("size") - F("offset")))["total"] or 0)
            self.disk(size + pending)
            uid = "f-" + uuid.uuid4().hex
            (self.directory / (uid + PART)).touch(mode=0o600)
            SpaceUpload.objects.create(id=uid, owner_id=owner, space_id=sid, filename=name,
                                       size=size, offset=0, mime=mime, visibility=access,
                                       revision=space["revision"], created_at=now)
            return {"id": uid, "offset": 0, "size": size, "chunkSize": self.chunk_size}

    def status(self, owner, uid):
        found = self.upload(owner, uid)
        return {"id": found["id"], "size": found["size"], "offset": found["offset"],
                "chunkSize": self.chunk_size}

    def chunk(self, owner, uid, offset, stream, length):
        with transaction.atomic():
            found = self.upload(owner, uid)
            if isinstance(offset, bool) or not isinstance(offset, int) or offset != found["offset"]:
                fail(409, "上传进度已改变，请恢复上传。", "offset")
            if not 1 <= length <= self.chunk_size or offset + length > found["size"]:
                fail(400, "上传分片大小无效。")
            self.disk(length)
            path = self.directory / (uid + PART)
            try:
                with path.open("r+b") as target:
                    target.seek(offset)
                    remaining = length
                    while remaining:
                        data = stream.read(min(65536, remaining))
                        if not data:
                            fail(400, "分片不完整，请重试。", "incomplete")
                        target.write(data)
                        remaining -= len(data)
                    target.truncate(offset + length)
                    target.flush()
                    os.fsync(target.fileno())
                SpaceUpload.objects.filter(id=uid).update(offset=offset + length)
            except BaseException:
                with path.open("r+b") as target:
                    target.truncate(offset)
                raise
            return {"id": uid, "size": found["size"], "offset": offset + length,
                    "chunkSize": self.chunk_size}

    def complete(self, owner, uid):
        with transaction.atomic():
            # Retrying after a lost success response must not create a second book.
            completed = SpaceFile.objects.filter(id=uid, owner_id=owner).exists()
            if completed:
                references = _space_ids_with_file(uid, owner)
                if references:
                    return {"space": spaces_service.view(references[0], owner), "fileId": uid}
            found = self.upload(owner, uid)
            path = self.directory / (uid + PART)
            if (found["offset"] != found["size"] or not path.is_file()
                    or path.stat().st_size != found["size"]):
                fail(409, "文件尚未上传完整。", "incomplete")
            space = spaces_service.row(found["space_id"])
            if space["kind"] in ("drawing", "html") and space["revision"] != found["revision"]:
                fail(409, "空间已被其他页面更新，请重新打开后再上传。", "conflict")
            if found["mime"] == "image/png":
                with path.open("rb") as source:
                    if source.read(8) != b"\x89PNG\r\n\x1a\n":
                        fail(400, "画稿不是有效的 PNG 文件。")
            if found["mime"] == "application/pdf":
                with path.open("rb") as source:
                    if not source.read(8).startswith(b"%PDF-"):
                        fail(400, "文件不是有效的 PDF，请选择原始 PDF 文件。")
            final = self.directory / uid
            self.disk(found["size"])
            shutil.copyfile(path, final)
            SpaceFile.objects.create(id=uid, owner_id=owner, filename=found["filename"],
                                     size=found["size"], mime=found["mime"],
                                     created_at=int(time.time()))
            old_file = None
            if space["kind"] == "study":
                if Space.objects.filter(parent_id=space["id"]).count() >= 500:
                    fail(400, "当前书房已满，请在其他书房上传。")
                sid = "s-" + uuid.uuid4().hex
                payload = {"fileId": uid}
                if found["mime"] == "application/pdf":
                    payload["format"] = "pdf"
                Space.objects.create(id=sid, owner_id=owner, parent_id=space["id"], kind="book",
                                     title=title(Path(found["filename"]).stem[:80] or "笔记"),
                                     visibility=found["visibility"], revision=1,
                                     payload=json.dumps(payload), legacy_key=None,
                                     created_at=int(time.time()))
            else:
                sid = space["id"]
                old_file = json.loads(space["payload"]).get("fileId")
                Space.objects.filter(id=sid).update(
                    payload=json.dumps({"fileId": uid}), revision=F("revision") + 1)
            SpaceUpload.objects.filter(id=uid).delete()
            if old_file:
                SpaceFile.objects.filter(id=old_file, owner_id=owner).delete()
            result = {"space": spaces_service.view(sid, owner), "fileId": uid}
        path.unlink(missing_ok=True)
        if old_file:
            (self.directory / old_file).unlink(missing_ok=True)
        return result

    def read(self, fid, viewer):
        found = (SpaceFile.objects.filter(id=fid)
                 .values("id", "owner_id", "filename", "size", "mime", "created_at").first())
        if found is None:
            fail(404, "文件不存在或不可访问。", "not_found")
        if found["owner_id"] != viewer:
            for reference in _space_ids_with_file(fid):
                try:
                    spaces_service.allowed(reference, viewer)
                    break
                except (APIError, DatabaseError):
                    # Legacy caught every exception here: an unreadable or
                    # damaged reference space must not turn a 404 into a 500.
                    continue
            else:
                fail(404, "文件不存在或不可访问。", "not_found")
        path = self.directory / fid
        if not path.is_file():
            fail(404, "文件尚未恢复，请联系站点维护者。", "not_found")
        return path, found

    def remove_book(self, owner, sid):
        found = spaces_service.row(sid)
        if found["owner_id"] != owner or found["kind"] != "book":
            fail(403, "只能删除自己的书。")
        fid = json.loads(found["payload"]).get("fileId")
        with transaction.atomic():
            Space.objects.filter(id=sid).delete()
            SpaceFile.objects.filter(id=fid, owner_id=owner).delete()
        if fid:
            (self.directory / fid).unlink(missing_ok=True)

    def cancel(self, owner, uid):
        with transaction.atomic():
            self.upload(owner, uid)
            SpaceUpload.objects.filter(id=uid).delete()
        (self.directory / (uid + PART)).unlink(missing_ok=True)
