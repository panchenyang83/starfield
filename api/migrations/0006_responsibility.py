"""Responsibility skeleton: principal columns, agent bindings, tokens, audit.

New columns on existing tables are plain TextField on purpose: SQLite can
ADD COLUMN in place, while adding a foreign key rebuilds the table and
replays every index and FTS trigger.  The four new tables are created from
scratch, so they keep real foreign keys.

Columns that carry a default go through SeparateDatabaseAndState: Django's
SQLite backend cannot express "ADD COLUMN ... NOT NULL DEFAULT x" through
AddField (ALTER TABLE cannot drop the default again, so the schema editor
rebuilds the whole table instead -- schema.py, add_field).  A rebuild would
copy every row of users/nodes/spaces, replay their indexes and the six FTS
triggers, and on a live database it is exactly the kind of migration that
turns a one-second upgrade into a lock.  The hand-written ALTER TABLE keeps
it O(1); the state operations keep Django's model history identical to a
plain AddField, so "makemigrations --check" stays clean.

The backfill is one UPDATE per table (SET responsible_user_id = <owner>):
SQLite rewrites it page by page, so even a ten-thousand-row database stays
inside the same second, and batching would only add statements to the single
transaction the migration already owns.
"""
import django.db.models.deletion
from django.db import migrations, models
from django.db.models import F


def backfill_responsibility(apps, schema_editor):
    """Existing rows belong to their owner; later writes set this column themselves."""
    Node = apps.get_model("api", "Node")
    Space = apps.get_model("api", "Space")
    Node.objects.filter(responsible_user_id__isnull=True).update(
        responsible_user_id=F("user_id"))
    Space.objects.filter(responsible_user_id__isnull=True).update(
        responsible_user_id=F("owner_id"))


def noop(apps, schema_editor):
    """The reverse AddField operations drop the columns again."""


def add_column(table, name, definition, model_name, field):
    """ADD COLUMN in place, with AddField state so makemigrations stays clean."""
    return migrations.SeparateDatabaseAndState(
        database_operations=[
            migrations.RunSQL(
                'ALTER TABLE "%s" ADD COLUMN "%s" %s' % (table, name, definition),
                reverse_sql='ALTER TABLE "%s" DROP COLUMN "%s"' % (table, name),
            ),
        ],
        state_operations=[
            migrations.AddField(model_name=model_name, name=name, field=field),
        ],
    )


class Migration(migrations.Migration):

    dependencies = [
        ('api', '0005_search_indexes'),
    ]

    operations = [
        migrations.CreateModel(
            name='AccountBinding',
            fields=[
                ('id', models.TextField(primary_key=True, serialize=False)),
                ('scopes', models.TextField(db_default='', default='')),
                ('quota', models.TextField(db_default='{}', default='{}')),
                ('state', models.TextField(db_default='pending', default='pending')),
                ('created_at', models.IntegerField()),
                ('accepted_at', models.IntegerField(null=True)),
                ('revoked_at', models.IntegerField(null=True)),
                ('revoke_reason', models.TextField(null=True)),
            ],
            options={
                'db_table': 'account_bindings',
            },
        ),
        migrations.CreateModel(
            name='ApiToken',
            fields=[
                ('id', models.TextField(primary_key=True, serialize=False)),
                ('token_hash', models.TextField(unique=True)),
                ('scopes', models.TextField(db_default='', default='')),
                ('provider', models.TextField(db_default='', default='')),
                ('state', models.TextField(db_default='active', default='active')),
                ('expires_at', models.IntegerField(null=True)),
                ('last_used_at', models.IntegerField(null=True)),
                ('created_at', models.IntegerField()),
            ],
            options={
                'db_table': 'api_tokens',
            },
        ),
        migrations.CreateModel(
            name='ModerationEvent',
            fields=[
                ('id', models.TextField(primary_key=True, serialize=False)),
                ('actor_user_id', models.TextField(null=True)),
                ('principal_user_id', models.TextField(null=True)),
                ('action', models.TextField()),
                ('target', models.TextField(db_default='', default='')),
                ('reason', models.TextField(db_default='', default='')),
                ('operator_user_id', models.TextField(null=True)),
                ('created_at', models.IntegerField()),
            ],
            options={
                'db_table': 'moderation_events',
            },
        ),
        migrations.CreateModel(
            name='Report',
            fields=[
                ('id', models.TextField(primary_key=True, serialize=False)),
                ('target_type', models.TextField()),
                ('target_id', models.TextField()),
                ('reporter_user_id', models.TextField(null=True)),
                ('reason', models.TextField(db_default='', default='')),
                ('state', models.TextField(db_default='open', default='open')),
                ('sla_due_at', models.IntegerField(null=True)),
                ('resolution', models.TextField(null=True)),
                ('created_at', models.IntegerField()),
                ('resolved_at', models.IntegerField(null=True)),
            ],
            options={
                'db_table': 'reports',
            },
        ),
        add_column('nodes', 'ai_generated', 'integer NOT NULL DEFAULT 0', 'node',
                   models.IntegerField(db_default=0, default=0)),
        migrations.AddField(
            model_name='node',
            name='ai_label_version',
            field=models.TextField(null=True),
        ),
        migrations.AddField(
            model_name='node',
            name='responsible_user_id',
            field=models.TextField(null=True),
        ),
        add_column('spaces', 'ai_generated', 'integer NOT NULL DEFAULT 0', 'space',
                   models.IntegerField(db_default=0, default=0)),
        migrations.AddField(
            model_name='space',
            name='ai_label_version',
            field=models.TextField(null=True),
        ),
        migrations.AddField(
            model_name='space',
            name='responsible_user_id',
            field=models.TextField(null=True),
        ),
        add_column('users', 'account_kind', "text NOT NULL DEFAULT 'human'", 'user',
                   models.TextField(db_default='human', default='human')),
        migrations.AddField(
            model_name='user',
            name='policy_accepted_at',
            field=models.IntegerField(null=True),
        ),
        migrations.AddField(
            model_name='user',
            name='policy_version',
            field=models.TextField(null=True),
        ),
        migrations.AddField(
            model_name='user',
            name='primary_user_id',
            field=models.TextField(null=True),
        ),
        add_column('users', 'role', "text NOT NULL DEFAULT 'primary'", 'user',
                   models.TextField(db_default='primary', default='primary')),
        add_column('users', 'status', "text NOT NULL DEFAULT 'active'", 'user',
                   models.TextField(db_default='active', default='active')),
        migrations.AddIndex(
            model_name='node',
            index=models.Index(fields=['responsible_user_id'], name='nodes_responsible'),
        ),
        migrations.AddIndex(
            model_name='space',
            index=models.Index(fields=['responsible_user_id'], name='spaces_responsible'),
        ),
        migrations.AddIndex(
            model_name='user',
            index=models.Index(fields=['primary_user_id'], name='users_primary'),
        ),
        migrations.RunPython(backfill_responsibility, noop),
        migrations.AddField(
            model_name='accountbinding',
            name='primary_user',
            field=models.ForeignKey(db_column='primary_user_id', db_index=False, on_delete=django.db.models.deletion.CASCADE, related_name='agent_bindings', to='api.user'),
        ),
        migrations.AddField(
            model_name='accountbinding',
            name='sub_user',
            field=models.OneToOneField(db_column='sub_user_id', db_index=False, on_delete=django.db.models.deletion.CASCADE, related_name='agent_binding', to='api.user'),
        ),
        migrations.AddField(
            model_name='apitoken',
            name='user',
            field=models.ForeignKey(db_column='user_id', db_index=False, on_delete=django.db.models.deletion.CASCADE, related_name='api_tokens', to='api.user'),
        ),
        migrations.AddIndex(
            model_name='moderationevent',
            index=models.Index(fields=['principal_user_id'], name='moderation_principal'),
        ),
        migrations.AddIndex(
            model_name='moderationevent',
            index=models.Index(fields=['created_at'], name='moderation_created'),
        ),
        migrations.AddIndex(
            model_name='report',
            index=models.Index(fields=['state', 'created_at'], name='reports_open'),
        ),
        migrations.AddIndex(
            model_name='report',
            index=models.Index(fields=['target_type', 'target_id'], name='reports_target'),
        ),
        migrations.AddIndex(
            model_name='accountbinding',
            index=models.Index(fields=['primary_user'], name='bindings_primary'),
        ),
        migrations.AddIndex(
            model_name='apitoken',
            index=models.Index(fields=['user'], name='tokens_user'),
        ),
    ]