"""Text search over galaxies and the spaces a visitor can already open.

The map answers "what is next to this"; nothing answered "I know what I want".
This endpoint is deliberately narrow: it only returns what an anonymous
listing would already show, it caps both result sets, and it never touches a
private ancestry chain.
"""
import json

from django.db import connection

from .models import Node
from .security import APIError

MAX_QUERY = 60
NODE_LIMIT = 10
SPACE_LIMIT = 10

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


def galaxies(query):
    # summary_data is the anonymous public summary (children lose their HTML),
    # so a hit here can never reveal more than GET /api/nodes already does.
    rows = (Node.objects.filter(summary_data__contains=query)
            .order_by("-updated_at", "node_id")
            .values_list("summary_data", flat=True)[:NODE_LIMIT + 1])
    results = []
    for row in rows[:NODE_LIMIT]:
        node = json.loads(row)
        results.append({"id": node.get("id"), "name": node.get("name", ""),
                        "owner": node.get("owner", ""), "ownerId": node.get("ownerId"),
                        "cluster": node.get("cluster"), "tags": node.get("tags", []),
                        "bio": (node.get("bio") or "")[:120],
                        "spaces": len(node.get("children") or [])})
    return results, len(rows) > NODE_LIMIT


def rooms(query):
    pattern = "%" + escape_like(query) + "%"
    statement = VISIBLE + """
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
    with connection.cursor() as cursor:
        cursor.execute(statement, [pattern, pattern, pattern, SPACE_LIMIT + 1])
        rows = cursor.fetchall()
    return [{"id": space_id, "ownerId": owner_id, "owner": username, "kind": kind,
             "kindLabel": KINDS.get(kind, "空间"), "title": title, "match": match}
            for space_id, owner_id, username, kind, title, match in rows[:SPACE_LIMIT]], \
        len(rows) > SPACE_LIMIT


def find(raw):
    query = clean(raw)
    found, nodes_truncated = galaxies(query)
    spaces, spaces_truncated = rooms(query)
    return {"query": query, "nodes": found, "spaces": spaces,
            "truncated": nodes_truncated or spaces_truncated}
