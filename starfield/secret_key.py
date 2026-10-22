"""Load STARFIELD_DJANGO_SECRET without a public fallback.

Django insists on SECRET_KEY even though this service signs nothing with it:
sessions and CSRF are implemented by api.http and api.views.  A hard-coded
default would turn into a real vulnerability the day a later change starts
using django.core.signing, so the value comes from the environment or from a
generated owner-only file.  Only a read-only filesystem (CI, a wheel, a
read-only checkout) falls back to an ephemeral per-process key.
"""
import os
import pathlib
import secrets

FILENAME = "django-secret.key"


def load(base_dir):
    """Return a secret key, generating and persisting one when needed."""
    configured = os.environ.get("STARFIELD_DJANGO_SECRET")
    if configured:
        return configured
    path = pathlib.Path(os.environ.get("STARFIELD_SECRET_FILE")
                        or pathlib.Path(base_dir) / "var" / FILENAME)
    try:
        stored = path.read_text(encoding="ascii").strip()
    except FileNotFoundError:
        stored = ""
    if stored:
        return stored
    value = secrets.token_urlsafe(48)
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        descriptor = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    except FileExistsError:
        # Another process won the race; use its value so all workers agree.
        try:
            return path.read_text(encoding="ascii").strip() or value
        except OSError:
            return value
    except OSError:
        return value
    with os.fdopen(descriptor, "w", encoding="ascii") as handle:
        handle.write(value + "\n")
    return value
