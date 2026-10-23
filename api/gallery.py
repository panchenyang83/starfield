"""Recent public works: the content side of the community, without the map.

A guest can already open any public space once they reach one, but reaching one
required flying to the right galaxy first.  This listing is the reverse order:
newest public 书房 / 文案 / 画稿 / 互动页面 first, with everything private
filtered out by the same ancestry rule as search.
"""
from django.db import connection

from .security import APIError
from .search import KINDS, VISIBLE

# Kinds that are works rather than containers: a galaxy is a node, not a read.
CONTENT_KINDS = ("writing", "drawing", "html", "book")
DEFAULT_LIMIT = 12
MAX_LIMIT = 20

# The preview is the first characters of a readable work; HTML pages and
# drawings carry no text payload worth excerpting.
PREVIEW_SQL = (
    "CASE WHEN space.kind IN ('writing', 'book') AND json_valid(space.payload) "
    "THEN substr(json_extract(space.payload, '$.text'), 1, 160) ELSE '' END"
)


def fail(message):
    raise APIError(400, "gallery", message)


def parse_kind(raw):
    kind = (raw or "").strip()
    if not kind:
        return None
    if kind not in CONTENT_KINDS:
        fail("只支持文案、画稿、互动页面与笔记。")
    return kind


def parse_limit(raw):
    text = (raw or "").strip()
    if not text:
        return DEFAULT_LIMIT
    if not text.isdigit() or not 1 <= int(text) <= MAX_LIMIT:
        fail("数量必须是 1 到 %d 之间的整数。" % MAX_LIMIT)
    return int(text)


def recent(raw_kind=None, raw_limit=None):
    """Newest public works, capped, oldest ancestry rule included."""
    kind = parse_kind(raw_kind)
    limit = parse_limit(raw_limit)
    parameters = list(CONTENT_KINDS)
    where = "space.kind IN (" + ", ".join(["%s"] * len(CONTENT_KINDS)) + ")"
    if kind is not None:
        where += " AND space.kind = %s"
        parameters.append(kind)
    parameters.append(limit + 1)
    statement = (VISIBLE + """
        SELECT space.id, space.owner_id, user.username, space.kind, space.title,
               space.created_at, """ + PREVIEW_SQL + """
        FROM spaces AS space
        JOIN visible ON visible.id = space.id
        JOIN users AS user ON user.id = space.owner_id
        WHERE """ + where + """
        ORDER BY space.created_at DESC, space.id
        LIMIT %s
    """)
    with connection.cursor() as cursor:
        cursor.execute(statement, parameters)
        rows = cursor.fetchall()
    spaces = [{"id": space_id, "ownerId": owner_id, "owner": username,
               "kind": found, "kindLabel": KINDS.get(found, "空间"),
               "title": title, "createdAt": created_at,
               "preview": (text or "").strip()[:160]}
              for space_id, owner_id, username, found, title, created_at, text
              in rows[:limit]]
    return {"spaces": spaces, "truncated": len(rows) > limit, "kind": kind}
