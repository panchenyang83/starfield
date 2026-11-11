"""Verify an existing database before "migrate --fake-initial" adopts it.

Django's --fake-initial only checks that a table with the expected name exists
(see django/db/migrations/executor.py); it compares no column, type, index or
constraint.  A drifted legacy database would therefore be adopted silently and
fail later at request time.  This command compares the real schema with
api/models.py so the operator hears about drift before the service switches.
"""
from django.apps import apps
from django.core.management.base import BaseCommand, CommandError
from django.db import connection


def _quote(name):
    return '"' + name.replace('"', '""') + '"'


def columns(cursor, table):
    cursor.execute("PRAGMA table_info(" + _quote(table) + ")")
    return {row[1]: (row[2] or "").lower() for row in cursor.fetchall()}


def indexes(cursor, table):
    """Return (unique, columns) for every non-partial index of one table."""
    cursor.execute("PRAGMA index_list(" + _quote(table) + ")")
    found = []
    for _seq, name, unique, _origin, partial in cursor.fetchall():
        if partial:
            continue
        cursor.execute("PRAGMA index_info(" + _quote(name) + ")")
        found.append((bool(unique), tuple(row[2] for row in cursor.fetchall())))
    return found


# Indexes the legacy backend created itself.  A database that predates the
# Django port has to have them; everything else in Meta.indexes is a later
# performance index that migrations 0002/0003 add after adoption, so a missing
# one is only a warning here.
# Tables that did not exist in the legacy DDL: the migrations create them when
# the database is adopted, so a missing one is not drift.
LATER_TABLES = {"edges", "account_bindings", "api_tokens", "moderation_events", "reports"}

# Columns that migrations add to legacy tables after adoption (0006).  A
# database that has not been migrated yet legitimately lacks them, so they are
# notices rather than drift -- the operator still hears about every one.
LATER_COLUMNS = {
    "users": {"role", "primary_user_id", "account_kind", "status",
              "policy_version", "policy_accepted_at"},
    "nodes": {"responsible_user_id", "ai_generated", "ai_label_version"},
    "spaces": {"responsible_user_id", "ai_generated", "ai_label_version"},
}

LEGACY_INDEXES = {
    ("sessions", False, ("user_id",)),
    ("spaces", False, ("parent_id",)),
    ("spaces", True, ("owner_id", "legacy_key")),
}


def expected_indexes(model):
    for index in model._meta.indexes:
        # "-updated_at" is an ordering prefix, not part of the column name.
        yield False, tuple(model._meta.get_field(name.lstrip("-")).column
                           for name in index.fields)
    for constraint in model._meta.constraints:
        if constraint.__class__.__name__ == "UniqueConstraint" and constraint.fields:
            yield True, tuple(model._meta.get_field(name).column for name in constraint.fields)


def inspect(cursor):
    """Return (blocking problems, non-blocking warnings) as human readable text."""
    problems = []
    warnings = []
    cursor.execute("SELECT name FROM sqlite_master WHERE type='table'")
    tables = {row[0] for row in cursor.fetchall()}
    for model in apps.get_models():
        table = model._meta.db_table
        if table not in tables:
            if table in LATER_TABLES:
                warnings.append("表 " + table + " 尚不存在，migrate 时会创建")
            else:
                problems.append("缺少表 " + table)
            continue
        actual = columns(cursor, table)
        expected = {field.column: (field.db_type(connection) or "").lower()
                    for field in model._meta.concrete_fields}
        for name in sorted(set(expected) - set(actual)):
            if name in LATER_COLUMNS.get(table, ()):
                warnings.append(table + " 缺少列 " + name + "，migrate 之后会由 0006 补上")
            else:
                problems.append(table + " 缺少列 " + name)
        for name in sorted(set(actual) - set(expected)):
            problems.append(table + " 多出列 " + name)
        for name in sorted(set(expected) & set(actual)):
            if expected[name] and actual[name] and expected[name] != actual[name]:
                problems.append(table + "." + name + " 类型为 " + actual[name] +
                                "，models 期望 " + expected[name])
        found = indexes(cursor, table)
        for unique, cols in expected_indexes(model):
            if (unique, cols) in found:
                continue
            text = table + " 缺少索引 (" + ", ".join(cols) + ")" + (" 唯一" if unique else "")
            if (table, unique, cols) in LEGACY_INDEXES:
                problems.append(text)
            else:
                warnings.append(text + "，migrate 之后会由 0002/0003 补建")
    return problems, warnings


class Command(BaseCommand):
    help = "Compare an existing Starfield database with api/models.py before --fake-initial."

    def add_arguments(self, parser):
        parser.add_argument("--database", default="default", help="Database alias to inspect.")

    def handle(self, *args, **options):
        if options["database"] != "default":
            raise CommandError("只支持 default 数据库别名。")
        with connection.cursor() as cursor:
            problems, warnings = inspect(cursor)
        if problems:
            raise CommandError("旧库结构与 models 不一致，不要执行 --fake-initial：\n  " +
                               "\n  ".join(problems))
        for warning in warnings:
            self.stdout.write(self.style.WARNING("警告：" + warning))
        self.stdout.write("旧库结构与 models 一致，可以执行 migrate --fake-initial 接管。")
