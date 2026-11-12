"""Bearer tokens and the suspension skeleton (P1a PR 3).

The token is a second way in, not a replacement: a browser keeps using the
cookie and its CSRF header, while a script or an agent sends
`Authorization: Bearer sf_...`.  These tests pin what the deployment promises:
only a digest is stored, scopes are enforced, revocation is immediate,
suspension stops a person and their agents, and every decision leaves a row in
moderation_events.
"""
import atexit
import contextlib
import io
import json
import os
import pathlib
import shutil
import tempfile
import time
import unittest
import uuid

try:
    import django
except ImportError:  # pragma: no cover - the legacy CI job runs without Django
    raise unittest.SkipTest("Django is not installed; the Django CI job runs this file")

ROOT = pathlib.Path(__file__).resolve().parents[1]
_workdir = pathlib.Path(tempfile.mkdtemp(dir=ROOT / "tests", prefix=".django-tokens-"))
atexit.register(lambda: shutil.rmtree(_workdir, ignore_errors=True))
os.environ.setdefault("DJANGO_SETTINGS_MODULE", "starfield.settings")
os.environ["STARFIELD_DATABASE"] = str(_workdir / "tokens.sqlite3")
os.environ.pop("STARFIELD_REDIS_URL", None)

django.setup()

from django.core.management import call_command  # noqa: E402
from django.core.management.base import CommandError  # noqa: E402
from django.db import connections  # noqa: E402

from api import responsibility, service, tokens  # noqa: E402
from api.models import (ApiToken, DeletedNode, ModerationEvent, Node, RateLimit,  # noqa: E402
                        Session, Space, User)
from api.security import APIError, hash_password  # noqa: E402
from starfield.testing import configure_database  # noqa: E402

PASSWORD = "correct horse battery staple"


class TokenCase(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        configure_database(os.environ["STARFIELD_DATABASE"])

    @classmethod
    def tearDownClass(cls):
        connections.close_all()

    def setUp(self):
        for model in (ApiToken, ModerationEvent, Session, Node, DeletedNode, RateLimit,
                      Space, User):
            model.objects.all().delete()

    def account(self, kind="human", primary=None, name=None):
        name = name or "tok_" + uuid.uuid4().hex[:8]
        return User.objects.create(
            id=str(uuid.uuid4()), username=name, username_key=name.lower(),
            password_hash=hash_password(PASSWORD), created_at=int(time.time()),
            role="primary" if primary is None else "sub", primary_user_id=primary,
            account_kind=kind)


class TokenFormatTests(TokenCase):
    def test_issue_stores_only_the_digest(self):
        user = self.account()
        raw, row = tokens.issue(user, ("read", "write"), provider="test")
        self.assertTrue(raw.startswith("sf_"))
        self.assertRegex(raw, tokens.FORMAT)
        self.assertNotEqual(row.token_hash, raw)
        self.assertEqual(row.token_hash, tokens.digest(raw))
        # Nothing in the row can reproduce the plaintext.
        self.assertNotIn(raw, json.dumps(dict(ApiToken.objects.values().get(id=row.id))))

    def test_authenticate_accepts_a_live_token_and_reports_its_scopes(self):
        user = self.account()
        raw, _row = tokens.issue(user, ("read",), provider="test")
        found, scopes = tokens.authenticate(raw)
        self.assertEqual(found.id, user.id)
        self.assertEqual(scopes, ("read",))
        # last_used_at is a hint, not a requirement, but it should be set.
        self.assertIsNotNone(ApiToken.objects.get(token_hash=tokens.digest(raw)).last_used_at)

    def test_authenticate_rejects_unknown_malformed_revoked_and_expired(self):
        user = self.account()
        self.assertEqual(tokens.authenticate(None), (None, ()))
        self.assertEqual(tokens.authenticate("not-a-token"), (None, ()))
        self.assertEqual(tokens.authenticate("sf_" + "a" * 43), (None, ()))
        raw, _row = tokens.issue(user)
        self.assertIsNotNone(tokens.authenticate(raw)[0])
        tokens.revoke(token=raw)
        self.assertEqual(tokens.authenticate(raw), (None, ()))
        expired, _row = tokens.issue(user, expires_at=int(time.time()) - 1)
        self.assertEqual(tokens.authenticate(expired), (None, ()))

    def test_revoke_can_target_one_token_or_a_whole_account(self):
        user = self.account()
        first, _row = tokens.issue(user)
        second, _row = tokens.issue(user)
        self.assertEqual(tokens.revoke(token=first), 1)
        self.assertIsNone(tokens.authenticate(first)[0])
        self.assertIsNotNone(tokens.authenticate(second)[0])
        self.assertEqual(tokens.revoke(user_id=user.id), 1)
        self.assertIsNone(tokens.authenticate(second)[0])

    def test_parse_authorization_requires_the_bearer_scheme(self):
        self.assertEqual(tokens.parse_authorization("Bearer sf_abc"), "sf_abc")
        self.assertEqual(tokens.parse_authorization("bearer sf_abc"), "sf_abc")
        for header in ("", "Basic abc", "Bearer", "Bearer two words", None):
            with self.assertRaises(APIError) as caught:
                tokens.parse_authorization(header)
            self.assertEqual(caught.exception.status, 401)
            self.assertEqual(caught.exception.code, "token")


class TokenCommandTests(TokenCase):
    def run_command(self, *args):
        out = io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(io.StringIO()):
            call_command(*args)
        return out.getvalue()

    def test_issue_token_prints_the_plaintext_once(self):
        user = self.account(name="token_cli")
        printed = self.run_command("issue_token", "token_cli", "--scopes", "read",
                                   "--provider", "agent", "--days", "0")
        raw = printed.split("token   ", 1)[1].split()[0]
        found, scopes = tokens.authenticate(raw)
        self.assertEqual(found.id, user.id)
        self.assertEqual(scopes, ("read",))
        row = ApiToken.objects.get(token_hash=tokens.digest(raw))
        self.assertEqual(row.provider, "agent")
        self.assertIsNone(row.expires_at)
        # A second run mints a different secret.
        second = self.run_command("issue_token", "token_cli").split("token   ", 1)[1].split()[0]
        self.assertNotEqual(raw, second)

    def test_issue_token_rejects_unknown_scopes_and_accounts(self):
        self.account(name="token_cli")
        with self.assertRaises(CommandError):
            self.run_command("issue_token", "token_cli", "--scopes", "admin")
        with self.assertRaises(CommandError):
            self.run_command("issue_token", "nobody_here")

    def test_revoke_token_command_accepts_a_value_or_an_account(self):
        user = self.account(name="token_cli")
        raw, _row = tokens.issue(user)
        printed = self.run_command("revoke_token", "--token", raw)
        self.assertIn("revoked 1 token(s)", printed)
        with self.assertRaises(CommandError):
            self.run_command("revoke_token", "--token", raw)
        tokens.issue(user)
        self.assertIn("revoked 1 token(s)",
                      self.run_command("revoke_token", "--username", "token_cli",
                                       "--reason", "rotated"))
        self.assertEqual(ModerationEvent.objects.filter(action="revoke-token").count(), 1)


class SuspensionTests(TokenCase):
    def test_suspension_stops_the_person_and_every_agent_under_them(self):
        owner = self.account(name="owner_acc")
        worker = self.account(kind="agent", primary=owner.id, name="agent_acc")
        owner_raw, _row = tokens.issue(owner)
        worker_raw, _row = tokens.issue(worker)

        accounts, revoked = service.suspend_principal(owner.id, "spam", operator=None)
        self.assertEqual(set(accounts), {owner.id, worker.id})
        self.assertEqual(revoked, 2)
        self.assertEqual(User.objects.filter(status="suspended").count(), 2)
        self.assertEqual(tokens.authenticate(owner_raw), (None, ()))
        self.assertEqual(tokens.authenticate(worker_raw), (None, ()))
        event = ModerationEvent.objects.get()
        self.assertEqual(event.action, "suspend")
        self.assertEqual(event.principal_user_id, owner.id)
        self.assertEqual(event.reason, "spam")
        # The cached session cannot resurrect a suspended identity: the gate
        # asks the row, and the row says suspended for both accounts.
        self.assertTrue(responsibility.is_suspended({"id": owner.id,
                                                     "primary_user_id": None}))
        self.assertTrue(responsibility.is_suspended({"id": worker.id,
                                                     "primary_user_id": owner.id}))

    def test_reinstatement_restores_writes_and_keeps_the_history(self):
        owner = self.account(name="owner_acc")
        service.suspend_principal(owner.id, "spam")
        service.suspend_principal(owner.id, "appeal accepted", suspend=False)
        self.assertEqual(User.objects.get(id=owner.id).status, "active")
        self.assertEqual(list(ModerationEvent.objects.order_by("created_at")
                              .values_list("action", flat=True)), ["suspend", "reinstate"])

    def test_the_command_resolves_the_principal_behind_an_agent(self):
        owner = self.account(name="owner_acc")
        worker = self.account(kind="agent", primary=owner.id, name="agent_acc")
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            call_command("suspend_account", "agent_acc", "--reason", "test")
        self.assertIn("suspended 2 account(s)", out.getvalue())
        self.assertEqual(User.objects.filter(status="suspended").count(), 2)
        self.assertEqual(ModerationEvent.objects.get().principal_user_id, owner.id)
        with contextlib.redirect_stdout(io.StringIO()):
            call_command("suspend_account", "owner_acc", "--reinstate")
        self.assertEqual(User.objects.filter(status="active").count(), 2)

    def test_an_unknown_account_is_a_command_error(self):
        with self.assertRaises(CommandError):
            call_command("suspend_account", "nobody_here")


if __name__ == "__main__":
    unittest.main()
