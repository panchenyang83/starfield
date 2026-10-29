"""Text search over galaxies and the spaces a visitor can already open.

The map answers "what is next to this"; nothing answered "I know what I want".
This endpoint is deliberately narrow: it only returns what an anonymous
listing would already show, it caps both result sets, and it never touches a
private ancestry chain.

The scan itself goes through the trigram FTS5 tables created by migration 0004
when they exist.  A trigram is three characters, so a shorter query cannot use
the index at all, and an older SQLite has no index: both cases keep the LIKE
path, which is the behaviour every contract test was written against.
"""
import json

from django.db import DatabaseError, connection

from .models import Node
from .security import APIError

MAX_QUERY = 60
NODE_LIMIT = 10
SPACE_LIMIT = 10
FTS_MIN = 3

# A space is visible when every space on its ancestry chain is public.  This is
# the same rule as spaces_service.allowed(), expressed as one recursive CTE so
# a search does not walk the chain once per hit.
VISIBLE = """
WITH RECURSIVE visible(id) AS (
    SELECT id FROM spaces WHERE parent_id IS NULL AND visibility = 'public'
    UNION ALL
    SELECT child.id FROM spaces AS child
    JOIN visible ON child.parent_id = visible.id
    WHERE child.visibility = 'public'
)
"""

GALAXY_SQL = """
    SELECT nodes.summary_data
    FROM node_search
    JOIN nodes ON nodes.rowid = node_search.rowid
    WHERE node_search MATCH %s
    ORDER BY nodes.updated_at DESC, nodes.node_id
    LIMIT %s
"""

GALAXY_SCAN = """
    SELECT summary_data FROM nodes
    WHERE summary_data LIKE %s ESCAPE '\\'
    ORDER BY updated_at DESC, node_id
    LIMIT %s
"""

ROOM_SQL = """
    SELECT space.id, space.owner_id, user.username, space.kind, space.title,
           CASE WHEN space.title LIKE %s ESCAPE '\\' THEN 'title' ELSE 'text' END
    FROM space_search
    JOIN spaces AS space ON space.rowid = space_search.rowid
    JOIN visible ON visible.id = space.id
    JOIN users AS user ON user.id = space.owner_id
    WHERE space_search MATCH %s
    ORDER BY space.created_at DESC, space.id
    LIMIT %s
"""

ROOM_SCAN = """
    SELECT space.id, space.owner_id, user.username, space.kind, space.title,
           CASE WHEN space.title LIKE %s ESCAPE '\\' THEN 'title' ELSE 'text' END
    FROM spaces AS space
    JOIN visible ON visible.id = space.id
    JOIN users AS user ON user.id = space.owner_id
    WHERE space.title LIKE %s ESCAPE '\\'
       OR (space.kind = 'writing' AND space.payload LIKE %s ESCAPE '\\')
    ORDER BY space.created_at DESC, space.id
    LIMIT %s
"""

KINDS = {"galaxy": "星系", "study": "书房", "writing": "文案", "drawing": "画稿",
         "html": "互动页面", "book": "笔记", "legacy": "子星系"}


def fail(message):
    raise APIError(400, "search", message)


def clean(raw):
    query = (raw or "").strip()
    if not query:
        fail("请输入要搜索的内容。")
    if len(query) > MAX_QUERY:
        fail("搜索内容最多 %d 个字符。" % MAX_QUERY)
    return query


def escape_like(value):
    return value.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")


def phrase(query):
    # A quoted string is a phrase to FTS5, which for the trigram tokenizer means
    # "these characters occur in this order" - exactly LIKE %q%.  A doubled quote
    # is how FTS5 escapes a quote inside a phrase.
    return '"' + query.replace('"', '""') + '"'


def indexed(cursor, table):
    cursor.execute("SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = %s",
                   [table])
    return cursor.fetchone() is not None


def shape_nodes(rows):
    results = []
    for row in rows[:NODE_LIMIT]:
        node = json.loads(row)
        results.append({"id": node.get("id"), "name": node.get("name", ""),
                        "owner": node.get("owner", ""), "ownerId": node.get("ownerId"),
                        "cluster": node.get("cluster"), "tags": node.get("tags", []),
                        "bio": (node.get("bio") or "")[:120],
                        "spaces": len(node.get("children") or [])})
    return results, len(rows) > NODE_LIMIT


def galaxies(query):
    # summary_data is the anonymous public summary (children lose their HTML),
    # so a hit here can never reveal more than GET /api/nodes already does.
    if len(query) >= FTS_MIN:
        with connection.cursor() as cursor:
            if indexed(cursor, "node_search"):
                try:
                    cursor.execute(GALAXY_SQL, [phrase(query), NODE_LIMIT + 1])
                    return shape_nodes([row[0] for row in cursor.fetchall()])
                except DatabaseError:
                    # A damaged or contentless index must not take search down.
                    pass
    rows = list(Node.objects.filter(summary_data__contains=query)
                .order_by("-updated_at", "node_id")
                .values_list("summary_data", flat=True)[:NODE_LIMIT + 1])
    return shape_nodes(rows)


def shape_rooms(rows):
    return [{"id": space_id, "ownerId": owner_id, "owner": username, "kind": kind,
             "kindLabel": KINDS.get(kind, "空间"), "title": title, "match": match}
            for space_id, owner_id, username, kind, title, match in rows[:SPACE_LIMIT]], \
        len(rows) > SPACE_LIMIT


def rooms(query):
    pattern = "%" + escape_like(query) + "%"
    if len(query) >= FTS_MIN:
        with connection.cursor() as cursor:
            if indexed(cursor, "space_search"):
                try:
                    cursor.execute(VISIBLE + ROOM_SQL,
                                   [pattern, phrase(query), SPACE_LIMIT + 1])
                    return shape_rooms(cursor.fetchall())
                except DatabaseError:
                    pass
    with connection.cursor() as cursor:
        cursor.execute(VISIBLE + ROOM_SCAN,
                       [pattern, pattern, pattern, SPACE_LIMIT + 1])
        return shape_rooms(cursor.fetchall())


def find(raw):
    query = clean(raw)
    found, nodes_truncated = galaxies(query)
    spaces, spaces_truncated = rooms(query)
    return {"query": query, "nodes": found, "spaces": spaces,
            "truncated": nodes_truncated or spaces_truncated}
