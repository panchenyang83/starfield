"""Read the report queue from a server shell.

Reports arrive through POST /api/reports and wait for a person to act on them.
There is deliberately no web console: an operator reads the queue here, then
suspends an account with manage.py suspend_account.  Reporter names are masked
because the queue is often pasted into an issue or a chat.
"""
import datetime

from django.core.management.base import BaseCommand, CommandError

from api.models import Report, User


STATES = ("open", "resolved", "all")


def mask(name):
    """Keep the first two characters, hide the rest: ab***."""
    name = name or ""
    return name[:2] + "*" * max(1, len(name) - 2)


def stamp(seconds):
    when = datetime.datetime.fromtimestamp(seconds, tz=datetime.timezone.utc)
    return when.strftime("%Y-%m-%dT%H:%M:%SZ")


def summarise(reason, limit=60):
    """One flat line: the column layout must survive a pasted newline."""
    text = " ".join((reason or "").split())
    return text if len(text) <= limit else text[:limit] + "..."


class Command(BaseCommand):
    help = "List reports, newest first (default: open ones only)."

    def add_arguments(self, parser):
        parser.add_argument("--state", choices=STATES, default="open",
                            help="open, resolved or all (default: open)")
        parser.add_argument("--limit", type=int, default=50,
                            help="maximum rows to print (default: 50)")

    def handle(self, *args, **options):
        if options["limit"] < 1:
            raise CommandError("--limit must be positive")
        rows = Report.objects.order_by("-created_at", "-id")
        if options["state"] != "all":
            rows = rows.filter(state=options["state"])
        rows = list(rows[:options["limit"]])
        if not rows:
            self.stdout.write("no %s reports" % options["state"])
            return
        reporters = dict(User.objects.filter(
            id__in=[row.reporter_user_id for row in rows if row.reporter_user_id]
        ).values_list("id", "username"))
        for report in rows:
            name = reporters.get(report.reporter_user_id)
            reporter = mask(name) if name else mask(report.reporter_user_id or "anonymous")
            self.stdout.write("%s  %s  %s:%s  %s  %s" % (
                report.id, stamp(report.created_at), report.target_type,
                report.target_id, reporter, summarise(report.reason)))
