"""Mint a scoped bearer token for a script or an agent.

The plaintext is printed once and never stored: api_tokens keeps only its
SHA-256 digest, so a database dump cannot be replayed as a credential.
"""
import time

from django.core.management.base import BaseCommand, CommandError

from api import tokens
from api.models import User

KNOWN_SCOPES = (tokens.READ, tokens.WRITE)


class Command(BaseCommand):
    help = "Issue a bearer token; the plaintext is printed once and not stored."

    def add_arguments(self, parser):
        parser.add_argument("username", help="account the token acts for")
        parser.add_argument("--scopes", default=",".join(KNOWN_SCOPES),
                            help="comma separated (default: read,write)")
        parser.add_argument("--provider", default="cli",
                            help="label of the client that holds it (default: cli)")
        parser.add_argument("--days", type=int, default=90,
                            help="lifetime in days; 0 issues a token without expiry")

    def handle(self, *args, **options):
        user = User.objects.filter(username_key=options["username"].strip().lower()).first()
        if user is None:
            raise CommandError("no account named %r" % options["username"])
        scopes = tuple(part.strip() for part in options["scopes"].split(",") if part.strip())
        unknown = sorted(set(scopes) - set(KNOWN_SCOPES))
        if unknown:
            raise CommandError("unknown scope(s): " + ", ".join(unknown))
        if not scopes:
            raise CommandError("at least one scope is required")
        expires = (int(time.time()) + options["days"] * 86400
                   if options["days"] > 0 else None)
        raw, row = tokens.issue(user, scopes, options["provider"], expires)
        self.stdout.write("token   " + raw)
        self.stdout.write("id      " + row.id)
        self.stdout.write("scopes  " + row.scopes)
        self.stdout.write("expires " + ("never" if expires is None else str(expires)))
        self.stderr.write("Store it now: only the SHA-256 digest is kept.")
