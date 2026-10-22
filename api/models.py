"""ORM models mirroring the existing SQLite schema column for column.

Every table keeps the name and columns of the legacy backend/ service, so an
existing database is adopted with "manage.py migrate --fake-initial" and no
data movement.  Changing a column here therefore also needs a migration plan
for live databases.
"""
from django.db import models


class User(models.Model):
    id = models.TextField(primary_key=True)
    username = models.TextField()
    username_key = models.TextField(unique=True)
    password_hash = models.TextField()
    created_at = models.IntegerField()

    class Meta:
        db_table = "users"


class Session(models.Model):
    token_hash = models.TextField(primary_key=True)
    user = models.ForeignKey(User, on_delete=models.CASCADE, db_column="user_id", db_index=False)
    created_at = models.IntegerField()
    expires_at = models.IntegerField()

    class Meta:
        db_table = "sessions"
        indexes = [models.Index(fields=["user"], name="sessions_user")]


class Node(models.Model):
    user = models.OneToOneField(User, on_delete=models.CASCADE, primary_key=True,
                                db_column="user_id", related_name="node")
    node_id = models.TextField(unique=True)
    revision = models.IntegerField()
    data = models.TextField()
    summary_data = models.TextField()
    updated_at = models.IntegerField()

    class Meta:
        db_table = "nodes"


class DeletedNode(models.Model):
    user = models.OneToOneField(User, on_delete=models.CASCADE, primary_key=True,
                                db_column="user_id", related_name="deleted_node")
    revision = models.IntegerField()

    class Meta:
        db_table = "deleted_nodes"


class RateLimit(models.Model):
    bucket = models.TextField(primary_key=True)
    count = models.IntegerField()
    reset_at = models.IntegerField()

    class Meta:
        db_table = "rate_limits"


class Space(models.Model):
    id = models.TextField(primary_key=True)
    owner = models.ForeignKey(User, on_delete=models.CASCADE, db_column="owner_id", db_index=False)
    parent = models.ForeignKey("self", null=True, on_delete=models.CASCADE,
                               db_column="parent_id", db_index=False, related_name="children")
    kind = models.TextField()
    title = models.TextField()
    visibility = models.TextField()
    revision = models.IntegerField()
    payload = models.TextField(default="{}", db_default="{}")
    legacy_key = models.TextField(null=True)
    created_at = models.IntegerField()

    class Meta:
        db_table = "spaces"
        indexes = [models.Index(fields=["parent"], name="spaces_parent")]
        constraints = [models.UniqueConstraint(fields=["owner", "legacy_key"], name="spaces_owner_legacy_key")]


class SpaceFile(models.Model):
    id = models.TextField(primary_key=True)
    owner = models.ForeignKey(User, on_delete=models.CASCADE, db_column="owner_id", db_index=False)
    filename = models.TextField()
    size = models.IntegerField()
    mime = models.TextField()
    created_at = models.IntegerField()

    class Meta:
        db_table = "space_files"


class SpaceUpload(models.Model):
    id = models.TextField(primary_key=True)
    owner = models.ForeignKey(User, on_delete=models.CASCADE, db_column="owner_id",
                              db_index=False, related_name="uploads")
    space = models.ForeignKey(Space, on_delete=models.CASCADE, db_column="space_id", db_index=False)
    filename = models.TextField()
    size = models.IntegerField()
    offset = models.IntegerField()
    mime = models.TextField()
    visibility = models.TextField()
    revision = models.IntegerField()
    created_at = models.IntegerField()

    class Meta:
        db_table = "space_uploads"


class FileGC(models.Model):
    name = models.TextField(primary_key=True)

    class Meta:
        db_table = "file_gc"
