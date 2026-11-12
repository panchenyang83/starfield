"""Stop (or restore) an account together with every agent under it.

There is deliberately no web console: an operator reaches this through a shell
on the server, and every call leaves a row in moderation_events.
"""
from django.core.management.base import BaseCommand, CommandError

from api import responsibility, service
from api.models import User


class Command(BaseCommand):
    help = "Suspend (or --reinstate) an account and the agents that answer to it."

    def add_arguments(self, parser):
        parser.add_argument("username", help="account to act on")
        parser.add_argument("--reason", default="", help="why; kept in moderation_events")
        parser.add_argument("--operator", default="system",
                            help="account performing the action (default: system)")
        parser.add_argument("--reinstate", action="store_true", help="lift a suspension")

    def handle(self, *args, **options):
        user = User.objects.filter(username_key=options["username"].strip().lower()).first()
        if user is None:
            raise CommandError("no account named %r" % options["username"])
        operator = (User.objects.filter(username_key=options["operator"].strip().lower()).first()
                    if options["operator"] != "system" else None)
        suspended = not options["reinstate"]
        try:
            accounts, revoked = service.suspend_principal(
                responsibility.principal_of(user), options["reason"],
                operator.id if operator else None, suspend=suspended)
        except ValueError as error:
            raise CommandError(str(error)) from None
        self.stdout.write("%s %d account(s); %d token(s) revoked"
                          % ("suspended" if suspended else "reinstated",
                             len(accounts), revoked))
        for account_id in accounts:
            self.stdout.write("  " + account_id)
