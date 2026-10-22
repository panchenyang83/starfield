"""Canonical public node schema; client-supplied ownership is never used."""
import hashlib
import math
import re
import unicodedata

from .security import APIError

MIB = 1024 * 1024
CLUSTERS = {
    "math": ([-23, 8, -9], "#99caff"),
    "art": ([-10, -14, 13], "#d4adff"),
    "music": ([15, 13, 5], "#f0b69b"),
    "tech": ([25, -9, -17], "#91d8c4"),
    "literature": ([0, 23, -22], "#e6c58a"),
}
TEMPLATES = {"journal", "math", "gallery", "music"}
CHILD_ID = re.compile(r"[A-Za-z0-9][A-Za-z0-9_-]{0,95}\Z", re.ASCII)
NODE_ID = re.compile(r"user-[a-f0-9]{8}-[a-f0-9]{4}-[a-f0-9]{4}-[a-f0-9]{4}-[a-f0-9]{12}\Z", re.ASCII)


def invalid(message="星系内容格式不正确。"):
    raise APIError(400, "invalid_node", message)


def text(value, maximum, required=False):
    if not isinstance(value, str):
        invalid()
    value = value.strip()
    if len(value) > maximum or (required and not value):
        invalid("文字长度超出限制（最多 " + str(maximum) + " 个字符）。")
    try:
        value.encode("utf-8")
    except UnicodeEncodeError:
        invalid()
    if any(unicodedata.category(char) == "Cc" for char in value):
        invalid("文字不能包含控制字符。")
    return value


def validate_node(value):
    if not isinstance(value, dict):
        invalid()
    name = text(value.get("name"), 30, True)
    bio = text(value.get("bio", ""), 160)
    cluster = value.get("cluster")
    if not isinstance(cluster, str) or cluster not in CLUSTERS:
        invalid("请选择有效的社群。")
    tags = value.get("tags", [])
    if not isinstance(tags, list) or len(tags) > 6:
        invalid("最多填写 6 个标签。")
    clean_tags = []
    for tag in tags:
        tag = text(tag, 12, True)
        tag = unicodedata.normalize("NFKC", tag)
        if len(tag) > 12:
            invalid("每个标签最多 12 个字符。")
        if tag not in clean_tags:
            clean_tags.append(tag)
    children = value.get("children")
    if not isinstance(children, list) or len(children) > 12:
        invalid("每个星系最多有 12 个旧版子节点。")
    cleaned, ids, total = [], set(), 0
    for child in children:
        if not isinstance(child, dict):
            invalid()
        child_id = child.get("id")
        if not isinstance(child_id, str) or not CHILD_ID.fullmatch(child_id) or child_id in ids:
            invalid("子节点 ID 格式错误或重复。")
        ids.add(child_id)
        template = child.get("template")
        if not isinstance(template, str) or template not in TEMPLATES:
            invalid("空间模板无效。")
        output = {"id": child_id, "title": text(child.get("title"), 30, True),
                  "description": text(child.get("description", ""), 160), "template": template}
        if "html" in child:
            html = child["html"]
            if not isinstance(html, str):
                invalid("HTML 内容应为文字。")
            try:
                size = len(html.encode("utf-8"))
            except UnicodeEncodeError:
                invalid("HTML 包含无效字符。")
            if size > 2 * MIB:
                invalid("每个 HTML 文件最多 2 MiB。")
            total += size
            if total > 8 * MIB:
                invalid("每个星系的 HTML 总量最多 8 MiB。")
            if html:
                output["html"] = html
        cleaned.append(output)
    return {"name": name, "bio": bio, "cluster": cluster, "tags": clean_tags, "children": cleaned}


def canonical_node(node, user, revision):
    center, color = CLUSTERS[node["cluster"]]
    digest = hashlib.sha256(user["id"].encode("ascii")).digest()
    angle = int.from_bytes(digest[:4], "big") / (2**32) * math.tau
    radius = 4 + digest[4] / 255 * 7
    position = [center[0] + math.cos(angle)*radius, center[1] + math.sin(angle)*radius*.7,
                center[2] + (digest[5]/255 - .5)*14]
    return {**node, "id": "user-" + user["id"], "ownerId": user["id"], "owner": user["username"],
            "color": color, "position": position, "revision": revision, "source": "community"}


def summary(node):
    return {**node, "children": [{key: value for key, value in child.items() if key != "html"}
                                  | {"hasHtml": bool(child.get("html"))} for child in node["children"]]}
