#!/bin/sh
# One request per minute against the API's own health endpoint.
#
# The old deployment had no idea whether the API was alive: a crashed service
# looked exactly like a quiet evening.  This probe is the cheapest fix -- the
# timer runs it every minute, systemd records each failure in the journal, and
# an optional hook can forward the message somewhere a human reads (a webhook,
# an SMS gateway, mail).
#
# Environment:
#   STARFIELD_HEALTH_URL  probe target  (http://127.0.0.1:8091/api/health)
#   STARFIELD_PYTHON      interpreter   (/opt/starfield/venv/bin/python)
#   STARFIELD_UPTIME_HOOK optional command run through "sh -c" on failure;
#                        STARFIELD_UPTIME_MESSAGE holds the reason
set -eu

URL=${STARFIELD_HEALTH_URL:-http://127.0.0.1:8091/api/health}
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
# broken or simply refusing us.
try:
    with urllib.request.urlopen(request, timeout=5) as response:
        status = response.status
        body = response.read(4096).decode("utf-8", "replace")
except urllib.error.HTTPError as error:
    print("status %d" % error.code, file=sys.stderr)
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
PY
) || alert "${message:-health check failed for $URL}"

echo "uptime: ok $URL"
