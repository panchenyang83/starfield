"""Revoke one bearer token, or every token an account holds."""
import time
import uuid

from django.core.management.base import BaseCommand, CommandError

from api import tokens
from api.models import ModerationEvent, User


class Command(BaseCommand):
    help = "Revoke a bearer token by value, or all tokens of an account."

    def add_arguments(self, parser):
        parser.add_argument("--token", default="", help="the plaintext token to revoke")
        parser.add_argument("--username", default="", help="revoke every token of this account")
        parser.add_argument("--reason", default="", help="kept in moderation_events")
        parser.add_argument("--operator", default="system",
                            help="account performing the action (default: system)")

    def handle(self, *args, **options):
        raw, name = options["token"].strip(), options["username"].strip()
        if bool(raw) == bool(name):
            raise CommandError("pass exactly one of --token or --username")
        operator = (User.objects.filter(username_key=options["operator"].strip().lower()).first()
                    if options["operator"] != "system" else None)
        if raw:
            count = tokens.revoke(token=raw)
            if not count:
                raise CommandError("no token matches that value")
        else:
            user = User.objects.filter(username_key=name.lower()).first()
            if user is None:
                raise CommandError("no account named %r" % name)
            count = tokens.revoke(user_id=user.id)
            ModerationEvent.objects.create(
                id=str(uuid.uuid4()), actor_user_id=user.id, principal_user_id=user.id,
                action="revoke-token", target="user:" + user.id,
                reason=options["reason"], operator_user_id=operator.id if operator else None,
                created_at=int(time.time()))
        self.stdout.write("revoked %d token(s)" % count)
