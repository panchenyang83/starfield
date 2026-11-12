"""actor / principal: every write names the person responsible for it.

An actor is whoever is logged in, which may be a person or an AI agent
account.  A principal is the person answerable for what the actor does:
always a primary account, never an agent.  For an ordinary account the two
are the same, so nothing about the existing product changes.

The suspension gate deliberately reads the row instead of trusting the
session cache: a moderation decision must take effect on the next request,
not up to fifteen seconds later when the cached session expires.
"""
from .models import User
from .security import APIError

SUSPENDED_MESSAGE = "该账号已被限制，请联系站点维护者。"


def _field(user, name):
    """Session users are dicts; service helpers hand out User instances."""
    if user is None:
        return None
    if isinstance(user, dict):
        return user.get(name)
    return getattr(user, name, None)


def principal_of(user):
    """The primary account behind this actor, or None for an anonymous one."""
    if user is None:
        return None
    return _field(user, "primary_user_id") or _field(user, "id")


def responsible_id(user):
    """The value a write stores in responsible_user_id."""
    return principal_of(user)


def _status_of(user_id):
    return (User.objects.filter(id=user_id).values_list("status", flat=True).first()
            if user_id else None)


def is_suspended(user):
    """True when the actor, or the principal behind it, is suspended."""
    if user is None:
        return False
    primary = _field(user, "primary_user_id")
    if _status_of(_field(user, "id")) == "suspended":
        return True
    # Suspending the person also stops the agents working for them: the
    # responsibility for what an agent publishes rests on that person.
    return bool(primary) and _status_of(primary) == "suspended"


def ensure_writer(user):
    """Reject writes from a suspended account; reads stay available."""
    if is_suspended(user):
        raise APIError(403, "suspended", SUSPENDED_MESSAGE)
