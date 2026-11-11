"""Reference edges between spaces.

New in stage 7 (C2): the map draws guessed relationships, an edge is a stated
one.  The unique constraint keeps one owner from citing the same pair twice;
both indexes feed the two listing directions.
"""
import django.db.models.deletion
from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ('api', '0003_performance_indexes'),
    ]

    operations = [
        migrations.CreateModel(
            name='Edge',
            fields=[
                ('id', models.TextField(primary_key=True, serialize=False)),
                ('label', models.TextField(db_default='', default='')),
                ('created_at', models.IntegerField()),
                ('owner', models.ForeignKey(db_column='owner_id', db_index=False, on_delete=django.db.models.deletion.CASCADE, to='api.user')),
                ('source', models.ForeignKey(db_column='source_id', db_index=False, on_delete=django.db.models.deletion.CASCADE, related_name='outgoing_edges', to='api.space')),
                ('target', models.ForeignKey(db_column='target_id', db_index=False, on_delete=django.db.models.deletion.CASCADE, related_name='incoming_edges', to='api.space')),
            ],
            options={
                'db_table': 'edges',
                'indexes': [models.Index(fields=['source'], name='edges_source'), models.Index(fields=['target'], name='edges_target')],
                'constraints': [models.UniqueConstraint(fields=('owner', 'source', 'target'), name='edges_unique')],
            },
        ),
    ]
