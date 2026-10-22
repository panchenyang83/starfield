"""Maintenance for the SQLite file the API keeps under var/.

The systemd timer runs "optimize_database" weekly and "optimize_database
--vacuum" monthly.  The checkpoint part is safe while the service is running;
--vacuum takes the write lock and needs free disk space, so it is opt-in.
"""
from django.core.management.base import BaseCommand, CommandError
from django.db import connection


class Command(BaseCommand):
    help = "Checkpoint the WAL, refresh the query planner statistics and optionally VACUUM."

    def add_arguments(self, parser):
        parser.add_argument("--vacuum", action="store_true",
                            help="Also rebuild the file; takes the write lock for a while.")
        parser.add_argument("--database", default="default", help="Database alias to optimize.")

    def handle(self, *args, **options):
        if options["database"] != "default":
            raise CommandError("只支持 default 数据库别名。")
        with connection.cursor() as cursor:
            # Let SQLite look at the query patterns it has seen and refresh the
            # statistics the planner uses for the listing and quota queries.
            cursor.execute("PRAGMA optimize")
            # Fold the WAL back into the main file; TRUNCATE also releases the
            # space so a read-only backup copy does not grow forever.
            cursor.execute("PRAGMA wal_checkpoint(TRUNCATE)")
            row = cursor.fetchone()
            busy = bool(row[0]) if row else False
        if busy:
            self.stderr.write("WAL 检查点被其他连接占用，稍后重试。")
        if options["vacuum"]:
            # VACUUM cannot run inside a transaction; autocommit is on here.
            with connection.cursor() as cursor:
                cursor.execute("VACUUM")
        self.stdout.write("数据库维护完成。")
