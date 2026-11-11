"""Seed a demo account with one readable 书房 and a few public notes.

A brand-new deployment is an empty map: there is nothing to read, so a first
visitor has no way to judge whether the place is for them.  The pilot fixes that
with content rather than features — a single narrow use case (reading notes kept
in a 书房) that can be read end to end in a few minutes.

Everything is created through the same services the HTTP API uses, so the seeds
are ordinary rows: searchable, listed in the gallery, visible under the same
public/private rules, and deletable by the owner like any other space.
"""
import io
import secrets
import time
import uuid

from django.core.management.base import BaseCommand, CommandError
from django.db import transaction

from api import demo_notes, service, spaces
from api.files import Files, database_files_root
from api.models import DeletedNode, FileGC, Node, Space, SpaceFile, SpaceUpload, User
from api.security import APIError, hash_password, new_token, username

DEFAULT_OWNER = "starfield_demo"
STUDY_TITLE = "夜读书房 · 阅读笔记"
WRITING_TITLE = "读完一章之后只留一句话"
PRIVATE_TITLE = "私人的书架（示例）"

DEMO_BIO = "示例星系：几间书房、几页读完的笔记。可以照着做一份自己的。"
DEMO_TEXT = "\n".join([
    "# 读完一章之后只留一句话",
    "",
    "每章结束，用一句话概括它改变了你什么。不是概括内容，而是概括变化。",
    "",
    "可以借用这个句式：我以前以为……，现在我认为……，因为……。三个空都填上，才算读完。",
    "",
    "- 句子会随着重读改变，保留旧版本，你会看到自己的理解在移动。",
    "- 如果写不出来，通常不是记性不好，而是这一章还没有和已有的东西接上。",
])


class Command(BaseCommand):
    help = "Create a demo account, one public 书房 with reading notes, and a private shelf."

    def add_arguments(self, parser):
        parser.add_argument("--owner", default=DEFAULT_OWNER,
                            help="username of the demo account (default: %s)" % DEFAULT_OWNER)
        parser.add_argument("--password", default=None,
                            help="password for the demo account; generated and printed if omitted")
        parser.add_argument("--reset", action="store_true",
                            help="delete the demo account's spaces and node, then seed again")
        parser.add_argument("--notes", type=int, default=len(demo_notes.NOTES),
                            help="how many of the bundled notes to publish (default: all)")

    def handle(self, *args, **options):
        try:
            name, key = username(options["owner"])
        except APIError as error:
            raise CommandError(error.message)
        limit = max(1, min(options["notes"], len(demo_notes.NOTES)))
        password = options["password"] or secrets.token_urlsafe(12)
        generated = options["password"] is None

        user = User.objects.filter(username_key=key).first()
        if user is not None and options["reset"]:
            # purge() keeps the account row, so refresh its secret instead of
            # creating a second row (users.username_key is UNIQUE).
            self.purge(user)
            user.password_hash = hash_password(password)
            user.save(update_fields=["password_hash"])
        if user is not None:
            if Space.objects.filter(owner_id=user.id, kind="study").exists():
                self.stdout.write("演示内容已存在（%s）。要重建请加 --reset。" % name)
                return
        if user is None:
            user = User.objects.create(id=str(uuid.uuid4()), username=name, username_key=key,
                                       password_hash=hash_password(password),
                                       created_at=int(time.time()))

        root_id = self.seed_node(user)
        study_id, books = self.seed_library(user, root_id, limit)
        writing_id = self.seed_writing(user, root_id)
        private_id, private_books = self.seed_private(user, root_id)

        self.stdout.write("演示账号：%s" % name)
        if generated or options["reset"]:
            self.stdout.write("密码（只显示这一次）：%s" % password)
        self.stdout.write("主星系空间：%s" % root_id)
        self.stdout.write("公开书房：%s（%d 本书）" % (study_id, books))
        self.stdout.write("公开文案：%s" % writing_id)
        self.stdout.write("私有书房：%s（%d 本书，访客看不到）" % (private_id, private_books))
        self.stdout.write("打开首页列表的「作品」范围即可读到这些笔记。")

    # -- pieces -------------------------------------------------------------

    def purge(self, user):
        """Remove the demo account's spaces, files and node, keeping the account."""
        files = Files(database_files_root())
        with transaction.atomic():
            for fid in SpaceFile.objects.filter(owner_id=user.id).values_list("id", flat=True):
                (files.directory / fid).unlink(missing_ok=True)
            SpaceFile.objects.filter(owner_id=user.id).delete()
            SpaceUpload.objects.filter(owner_id=user.id).delete()
            Space.objects.filter(owner_id=user.id).delete()
            Node.objects.filter(user_id=user.id).delete()
            DeletedNode.objects.filter(user_id=user.id).delete()
            FileGC.objects.all().delete()

    def seed_node(self, user):
        node = Node.objects.filter(user_id=user.id).values_list("node_id", flat=True).first()
        if node is not None:
            return spaces.root(node, user.id)["id"]
        payload = {"name": "夜读的星图", "bio": DEMO_BIO, "cluster": "literature",
                   "tags": ["阅读", "笔记", "书房"], "children": []}
        token = new_token()
        service.put_session(user.id, token)
        output = service.save_node(token, payload, None)
        service.logout(token)
        return spaces.root(output["id"], user.id)["id"]

    def seed_library(self, user, root_id, limit):
        existing = Space.objects.filter(owner_id=user.id, kind="study",
                                        title=STUDY_TITLE).values("id").first()
        if existing is not None:
            count = Space.objects.filter(parent_id=existing["id"]).count()
            return existing["id"], count
        study = spaces.create(user.id, root_id,
                              {"kind": "study", "title": STUDY_TITLE, "visibility": "public"})
        books = 0
        for stem, html in demo_notes.pages()[:limit]:
            self.add_book(user, study["id"], stem + ".html", html, "public")
            books += 1
        return study["id"], books

    def seed_writing(self, user, root_id):
        existing = Space.objects.filter(owner_id=user.id, kind="writing",
                                        title=WRITING_TITLE).values("id").first()
        if existing is not None:
            return existing["id"]
        space = spaces.create(user.id, root_id,
                              {"kind": "writing", "title": WRITING_TITLE, "visibility": "public"})
        spaces.update(user.id, space["id"],
                      {"revision": space["revision"], "payload": {"text": DEMO_TEXT}})
        return space["id"]

    def seed_private(self, user, root_id):
        existing = Space.objects.filter(owner_id=user.id, kind="study",
                                        title=PRIVATE_TITLE).values("id").first()
        if existing is not None:
            count = Space.objects.filter(parent_id=existing["id"]).count()
            return existing["id"], count
        study = spaces.create(user.id, root_id,
                              {"kind": "study", "title": PRIVATE_TITLE, "visibility": "private"})
        stem, html = demo_notes.pages()[0]
        self.add_book(user, study["id"], "草稿：" + stem + ".html", html, "private")
        return study["id"], 1

    def add_book(self, user, study_id, filename, html, access):
        data = html.encode("utf-8")
        files = Files(database_files_root())
        started = files.start(user.id, study_id,
                              {"filename": filename, "size": len(data), "visibility": access})
        files.chunk(user.id, started["id"], 0, io.BytesIO(data), len(data))
        return files.complete(user.id, started["id"])
