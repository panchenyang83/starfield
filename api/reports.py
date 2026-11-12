"""Community reports: one person flagging a space, a node or an account.

Report intake is deliberately small: it authenticates, checks that the target is
one the reporter can see, rate limits the reporter and stores one row with a
72 hour service level.  Moderation answers the row out of band: list_reports
reads the queue, and suspending an account closes every open report against the
person and the agents that answer to them.  There is no review API here.
"""
import re
import time
import uuid

from django.db import transaction

from . import responsibility, spaces
from .http import apply_rate_limit, json_response, read_body
from .models import Node, Report, User
from .security import APIError
from .validation import NODE_ID

# A reason is free text up to 1000 characters.  16 KiB is enough for that even
# when astral characters arrive JSON-escaped, and keeps one report from
# allocating like a 12 MiB galaxy save.
BODY_LIMIT = 16 * 1024
SLA_SECONDS = 72 * 3600
REASON_MAX = 1000
TARGET_TYPES = ("space", "user", "node")
SPACE_ID = re.compile(r"s-[a-f0-9]{32}\Z", re.ASCII)
USER_ID = re.compile(r"[a-f0-9]{8}-[a-f0-9]{4}-[a-f0-9]{4}-[a-f0-9]{4}-[a-f0-9]{12}\Z", re.ASCII)
PATTERNS = {"space": SPACE_ID, "user": USER_ID, "node": NODE_ID}


def public(record):
    """The camelCase shape the browser reads; nothing about the reporter leaks."""
    return {"id": record.id, "targetType": record.target_type, "targetId": record.target_id,
            "state": record.state, "createdAt": record.created_at}


def _target(data):
    kind = data.get("targetType")
    if not isinstance(kind, str) or kind not in TARGET_TYPES:
        raise APIError(400, "invalid_body", "举报类型无效。")
    target_id = data.get("targetId")
    if not isinstance(target_id, str) or not PATTERNS[kind].fullmatch(target_id):
        raise APIError(400, "invalid_body", "举报目标无效。")
    return kind, target_id


def _reason(data):
    reason = data.get("reason")
    if not isinstance(reason, str):
        raise APIError(400, "invalid_body", "举报原因请填写 1–1000 个字符。")
    reason = reason.strip()
    if not 1 <= len(reason) <= REASON_MAX:
        raise APIError(400, "invalid_body", "举报原因请填写 1–1000 个字符。")
    return reason


def _visible(kind, target_id, viewer):
    """A report may only name a target this viewer could already see."""
    if kind == "space":
        # The space rules already answer 404 for a private chain, so a reporter
        # cannot use this route to probe spaces they are not allowed to know.
        spaces.allowed(target_id, viewer)
        return
    found = (Node.objects.filter(node_id=target_id).exists() if kind == "node"
             else User.objects.filter(id=target_id).exists())
    if not found:
        raise APIError(404, "not_found", "举报的目标不存在。")


def create(request):
    data, (_token, user) = read_body(request, BODY_LIMIT, authorize=True)
    # Reading stays available to a suspended account; reporting is a write.
    responsibility.ensure_writer(user)
    kind, target_id = _target(data)
    reason = _reason(data)
    apply_rate_limit([("report:" + user["id"], 5, 3600)])
    _visible(kind, target_id, user["id"])
    now = int(time.time())
    with transaction.atomic():
        # No unique index exists on (reporter, target, state): a reporter may
        # report the same target again after the first report was resolved.
        duplicate = Report.objects.filter(
            reporter_user_id=user["id"], target_type=kind, target_id=target_id,
            state="open").exists()
        if duplicate:
            raise APIError(409, "duplicate", "你已举报过这个目标，请等待处理。")
        record = Report.objects.create(
            id=str(uuid.uuid4()), target_type=kind, target_id=target_id,
            reporter_user_id=user["id"], reason=reason, state="open",
            sla_due_at=now + SLA_SECONDS, created_at=now)
    return json_response(201, {"report": public(record)})
