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
        indexes = [
            models.Index(fields=["user"], name="sessions_user"),
            # put_session() deletes expired rows on every login.
            models.Index(fields=["expires_at"], name="sessions_expires"),
        ]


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
        indexes = [
            # list_nodes() reads the 500 newest summaries in this exact order.
            models.Index(fields=["-updated_at", "node_id"], name="nodes_recent"),
        ]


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
        indexes = [models.Index(fields=["reset_at"], name="rate_limits_reset")]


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
        indexes = [
            models.Index(fields=["parent"], name="spaces_parent"),
            # Deletion, quota checks and the node filter all list one owner's spaces.
            models.Index(fields=["owner"], name="spaces_owner"),
        ]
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
        indexes = [models.Index(fields=["owner"], name="space_files_owner")]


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
        indexes = [
            # Quota sums per owner and stale-upload cleanup per timestamp.
            models.Index(fields=["owner"], name="space_uploads_owner"),
            models.Index(fields=["space"], name="space_uploads_space"),
            models.Index(fields=["created_at"], name="space_uploads_created"),
        ]


class Edge(models.Model):
    """One space referencing another; owned by the space owner who stated it."""
    id = models.TextField(primary_key=True)
    owner = models.ForeignKey(User, on_delete=models.CASCADE, db_column="owner_id", db_index=False)
    source = models.ForeignKey(Space, on_delete=models.CASCADE, db_column="source_id",
                               db_index=False, related_name="outgoing_edges")
    target = models.ForeignKey(Space, on_delete=models.CASCADE, db_column="target_id",
                               db_index=False, related_name="incoming_edges")
    label = models.TextField(default="", db_default="")
    created_at = models.IntegerField()

    class Meta:
        db_table = "edges"
        indexes = [
            models.Index(fields=["source"], name="edges_source"),
            models.Index(fields=["target"], name="edges_target"),
        ]
        constraints = [models.UniqueConstraint(fields=["owner", "source", "target"],
                                               name="edges_unique")]


class FileGC(models.Model):
    name = models.TextField(primary_key=True)

    class Meta:
        db_table = "file_gc"
