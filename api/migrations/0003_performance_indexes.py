"""Add the indexes the hot read paths need.

Unlike 0002 this migration is never skipped by --fake-initial: the adoption
only fakes 0001, so a database taken over with "migrate --fake-initial" really
executes these AddIndex operations.  The list mirrors api/models.py; the
sessions expires_at index feeds put_session's cleanup, nodes_recent feeds the
500-node public listing, spaces_owner/space_files_owner/space_uploads_* feed
deletion and quota sums, and rate_limits_reset feeds the sweep.
"""
from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ('api', '0002_space_indexes'),
    ]

    operations = [
        migrations.AddIndex(
            model_name='node',
            index=models.Index(fields=['-updated_at', 'node_id'], name='nodes_recent'),
        ),
        migrations.AddIndex(
            model_name='ratelimit',
            index=models.Index(fields=['reset_at'], name='rate_limits_reset'),
        ),
        migrations.AddIndex(
            model_name='session',
            index=models.Index(fields=['expires_at'], name='sessions_expires'),
        ),
        migrations.AddIndex(
            model_name='space',
            index=models.Index(fields=['owner'], name='spaces_owner'),
        ),
        migrations.AddIndex(
            model_name='spacefile',
            index=models.Index(fields=['owner'], name='space_files_owner'),
        ),
        migrations.AddIndex(
            model_name='spaceupload',
            index=models.Index(fields=['owner'], name='space_uploads_owner'),
        ),
        migrations.AddIndex(
            model_name='spaceupload',
            index=models.Index(fields=['space'], name='space_uploads_space'),
        ),
        migrations.AddIndex(
            model_name='spaceupload',
            index=models.Index(fields=['created_at'], name='space_uploads_created'),
        ),
    ]
