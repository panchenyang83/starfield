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
    # Responsibility columns (migration 0006).  Plain TextField rather than a
    # ForeignKey: SQLite can ADD COLUMN in place, while adding a constraint
    # rebuilds the whole table and replays every index and FTS trigger.
    role = models.TextField(default="primary", db_default="primary")
    primary_user_id = models.TextField(null=True)
    account_kind = models.TextField(default="human", db_default="human")
    status = models.TextField(default="active", db_default="active")
    policy_version = models.TextField(null=True)
    policy_accepted_at = models.IntegerField(null=True)

    class Meta:
        db_table = "users"
        indexes = [
            # principal_of() follows this column on every authenticated write.
            models.Index(fields=["primary_user_id"], name="users_primary"),
        ]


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
    responsible_user_id = models.TextField(null=True)
    ai_generated = models.IntegerField(default=0, db_default=0)
    ai_label_version = models.TextField(null=True)

    class Meta:
        db_table = "nodes"
        indexes = [
            # list_nodes() reads the 500 newest summaries in this exact order.
            models.Index(fields=["-updated_at", "node_id"], name="nodes_recent"),
            # Administration groups and exports content by responsible account.
            models.Index(fields=["responsible_user_id"], name="nodes_responsible"),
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
    responsible_user_id = models.TextField(null=True)
    ai_generated = models.IntegerField(default=0, db_default=0)
    ai_label_version = models.TextField(null=True)

    class Meta:
        db_table = "spaces"
        indexes = [
            models.Index(fields=["parent"], name="spaces_parent"),
            # Deletion, quota checks and the node filter all list one owner's spaces.
            models.Index(fields=["owner"], name="spaces_owner"),
            models.Index(fields=["responsible_user_id"], name="spaces_responsible"),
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


class AccountBinding(models.Model):
    """One AI agent account operating under one accountable human account.

    UNIQUE(sub_user_id) is what enforces "one agent belongs to one principal";
    allowing several agents per principal later only needs this constraint
    dropped, not a table rewrite.
    """
    id = models.TextField(primary_key=True)
    primary_user = models.ForeignKey(User, on_delete=models.CASCADE,
                                     db_column="primary_user_id", db_index=False,
                                     related_name="agent_bindings")
    sub_user = models.OneToOneField(User, on_delete=models.CASCADE,
                                    db_column="sub_user_id", db_index=False,
                                    related_name="agent_binding")
    scopes = models.TextField(default="", db_default="")
    quota = models.TextField(default="{}", db_default="{}")
    state = models.TextField(default="pending", db_default="pending")
    created_at = models.IntegerField()
    accepted_at = models.IntegerField(null=True)
    revoked_at = models.IntegerField(null=True)
    revoke_reason = models.TextField(null=True)

    class Meta:
        db_table = "account_bindings"
        indexes = [models.Index(fields=["primary_user"], name="bindings_primary")]


class ApiToken(models.Model):
    """A scoped bearer token; only the SHA-256 digest is stored."""
    id = models.TextField(primary_key=True)
    user = models.ForeignKey(User, on_delete=models.CASCADE, db_column="user_id",
                             db_index=False, related_name="api_tokens")
    token_hash = models.TextField(unique=True)
    scopes = models.TextField(default="", db_default="")
    provider = models.TextField(default="", db_default="")
    state = models.TextField(default="active", db_default="active")
    expires_at = models.IntegerField(null=True)
    last_used_at = models.IntegerField(null=True)
    created_at = models.IntegerField()

    class Meta:
        db_table = "api_tokens"
        indexes = [models.Index(fields=["user"], name="tokens_user")]


class ModerationEvent(models.Model):
    """Append-only record of every responsibility-bearing action."""
    id = models.TextField(primary_key=True)
    actor_user_id = models.TextField(null=True)
    principal_user_id = models.TextField(null=True)
    action = models.TextField()
    target = models.TextField(default="", db_default="")
    reason = models.TextField(default="", db_default="")
    operator_user_id = models.TextField(null=True)
    created_at = models.IntegerField()

    class Meta:
        db_table = "moderation_events"
        indexes = [
            models.Index(fields=["principal_user_id"], name="moderation_principal"),
            models.Index(fields=["created_at"], name="moderation_created"),
        ]


class Report(models.Model):
    id = models.TextField(primary_key=True)
    target_type = models.TextField()
    target_id = models.TextField()
    reporter_user_id = models.TextField(null=True)
    reason = models.TextField(default="", db_default="")
    state = models.TextField(default="open", db_default="open")
    sla_due_at = models.IntegerField(null=True)
    resolution = models.TextField(null=True)
    created_at = models.IntegerField()
    resolved_at = models.IntegerField(null=True)

    class Meta:
        db_table = "reports"
        indexes = [
            models.Index(fields=["state", "created_at"], name="reports_open"),
            models.Index(fields=["target_type", "target_id"], name="reports_target"),
        ]

