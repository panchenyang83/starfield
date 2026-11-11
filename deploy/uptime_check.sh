#!/bin/sh
# One request per minute against the API's readiness endpoint.
#
# The old deployment had no idea whether the API was alive: a crashed service
# looked exactly like a quiet evening.  This probe is the cheapest fix -- the
# timer runs it every minute, systemd records each failure in the journal, and
# an optional hook can forward the message somewhere a human reads (a webhook,
# an SMS gateway, mail).
#
# It probes /api/readyz rather than /api/health: liveness only says the process
# answers, while readiness also opens the database for writing, checks the
# migrations, the free disk and the upload tree.  A server that answers 200 but
# cannot commit is down for every purpose a person cares about.  "degraded"
# (Redis absent, uploads not created yet) is healthy: it exits 0 and leaves a
# line in the journal instead of waking anybody up.
#
# Environment:
#   STARFIELD_HEALTH_URL  probe target  (http://127.0.0.1:8091/api/readyz)
#   STARFIELD_PYTHON      interpreter   (/opt/starfield/venv/bin/python)
#   STARFIELD_UPTIME_HOOK optional command run through "sh -c" on failure;
#                        STARFIELD_UPTIME_MESSAGE holds the reason
set -eu

URL=${STARFIELD_HEALTH_URL:-http://127.0.0.1:8091/api/readyz}
PY=${STARFIELD_PYTHON:-/opt/starfield/venv/bin/python}
HOOK=${STARFIELD_UPTIME_HOOK:-}

alert() {
    echo "uptime: $1" >&2
    # shellcheck disable=SC2086  # the hook is a command line, not a word
    if [ -n "$HOOK" ]; then
        STARFIELD_UPTIME_MESSAGE="$1" sh -c "$HOOK" || echo "uptime: hook failed" >&2
    fi
    exit 1
}

message=$("$PY" - "$URL" <<'PY' 2>&1
import json
import sys
import urllib.error
import urllib.request

url = sys.argv[1]
request = urllib.request.Request(url, headers={"User-Agent": "starfield-uptime"})
# urlopen raises HTTPError for any 4xx/5xx, so those must be reported as a
# status -- "request failed: HTTP Error 500" hides whether the service is
# broken or simply refusing us, and readiness puts the failing checks in the
# body, which is exactly what the alert should carry.
try:
    with urllib.request.urlopen(request, timeout=5) as response:
        status = response.status
        body = response.read(4096).decode("utf-8", "replace")
except urllib.error.HTTPError as error:
    detail = ""
    try:
        detail = error.read(4096).decode("utf-8", "replace").strip()
    except Exception:
        pass
    try:
        failing = json.loads(detail).get("checks")
    except (ValueError, AttributeError):
        failing = detail[:200]
    print("status %d %s" % (error.code, failing), file=sys.stderr)
    raise SystemExit(1)
except Exception as error:
    print("request failed: %s" % (error,), file=sys.stderr)
    raise SystemExit(1)
if status != 200:
    print("status %d" % status, file=sys.stderr)
    raise SystemExit(1)
try:
    payload = json.loads(body)
except ValueError:
    print("body is not JSON: %r" % (body[:120],), file=sys.stderr)
    raise SystemExit(1)
if payload.get("ok") is not True:
    print("health payload is %r" % (payload,), file=sys.stderr)
    raise SystemExit(1)
if payload.get("status") == "degraded":
    print("degraded: %s" % (payload.get("checks"),))
else:
    print("ok")
PY
) || alert "${message:-health check failed for $URL}"

case "$message" in
    degraded*)
        # Healthy enough to serve; the journal keeps the detail.
        echo "uptime: $message $URL" >&2
        exit 0
        ;;
esac
echo "uptime: ok $URL"