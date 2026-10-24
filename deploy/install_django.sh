#!/bin/sh
# Install the Django + gunicorn deployment on a Debian/Ubuntu host.
#
# The script is idempotent: it creates the service user, the directories, the
# virtualenv, the systemd units, the timers and (with --with-redis) a private
# Redis instance, then prints the Nginx include lines.  It never starts the
# API itself -- deploy/switch_to_django.sh does that, with a backup and an
# automatic rollback -- and it never edits /etc/nginx/nginx.conf.
#
# Usage (as root, from the release directory):
#   deploy/install_django.sh [--with-redis] [--with-fail2ban] [--yes]
#
# --with-redis      install redis-server and run a private instance on 6380
# --with-fail2ban    ban clients that flood 429s or guess passwords
# --yes              do not ask for confirmation
set -eu

ROOT=$(CDPATH= cd -- "$(dirname -- "$0")/.." && pwd)
PREFIX=${STARFIELD_PREFIX:-/opt/starfield}
VENV=$PREFIX/venv
STATE=/var/lib/starfield
BACKUPS=/var/backups/starfield
ENV_FILE=/etc/starfield/starfield.env

WITH_REDIS=0
WITH_FAIL2BAN=0
ASSUME_YES=0
for arg in "$@"; do
    case $arg in
        --with-redis) WITH_REDIS=1 ;;
        --with-fail2ban) WITH_FAIL2BAN=1 ;;
        --yes|-y) ASSUME_YES=1 ;;
        -h|--help) sed -n '2,22p' "$0"; exit 0 ;;
        *) echo "unknown option: $arg" >&2; exit 2 ;;
    esac
done

if [ "$(id -u)" != 0 ]; then
    echo "run as root (sudo $0)" >&2
    exit 1
fi

if [ "$ROOT" != "$PREFIX/current" ]; then
    echo "warning: $ROOT is not $PREFIX/current; the units point at $PREFIX/current" >&2
fi

echo "release:  $ROOT"
echo "prefix:   $PREFIX"
echo "state:    $STATE"
echo "backups:  $BACKUPS"
echo "env file: $ENV_FILE"
if [ "$ASSUME_YES" != 1 ]; then
    printf 'continue? [y/N] '
    read -r answer
    case $answer in y|Y|yes|YES) ;; *) echo maybe later >&2; exit 1 ;; esac
fi

# --- service user and directories -------------------------------------
if ! getent group starfield >/dev/null 2>&1; then groupadd --system starfield; fi
if ! id starfield >/dev/null 2>&1; then
    useradd --system --gid starfield --home-dir "$PREFIX" --shell /usr/sbin/nologin starfield
fi
install -d -o starfield -g starfield -m 0750 "$STATE" "$BACKUPS"
install -d -o root -g starfield -m 0750 /etc/starfield
install -d -o root -g root -m 0755 "$PREFIX"

# --- virtualenv and dependencies --------------------------------------
if [ ! -x "$VENV/bin/python" ]; then
    python3 -m venv "$VENV"
fi
"$VENV/bin/python" -m pip install --upgrade pip >/dev/null
"$VENV/bin/python" -m pip install -r "$ROOT/requirements.txt"

# --- environment file --------------------------------------------------
REDIS_PASSWORD=
if [ -f "$ENV_FILE" ]; then
    chmod 0600 "$ENV_FILE"
    REDIS_PASSWORD=$(sed -n 's|^#\? *STARFIELD_REDIS_URL=redis://:\([^@]*\)@.*|\1|p' "$ENV_FILE" | head -n 1)
else
    umask 077
    {
        echo '# Read by deploy/starfield-django.service (EnvironmentFile).'
        echo '# STARFIELD_TOOLS_TOKEN only matters when the /tools panel is enabled;'
        echo '# Nginx denies /tools from the internet, so keep it loopback-only.'
        echo 'STARFIELD_LOG_LEVEL=info'
    } > "$ENV_FILE"
fi
chmod 0600 "$ENV_FILE"

# --- private Redis -----------------------------------------------------
if [ "$WITH_REDIS" != 1 ] && [ -z "$REDIS_PASSWORD" ]; then
    echo "redis: not configured (gates stay per process; pass --with-redis to enable)"
else
    if ! command -v redis-server >/dev/null 2>&1; then
        apt-get update -qq
        DEBIAN_FRONTEND=noninteractive apt-get install -y -qq redis-server
    fi
    if [ -z "$REDIS_PASSWORD" ]; then
        REDIS_PASSWORD=$(head -c 24 /dev/urandom | base64 | tr -d '/+=' | head -c 32)
    fi
    # Not under $STATE: that tree is 0750 starfield:starfield and the redis
    # user could not traverse into it.
    install -d -o redis -g redis -m 0750 /var/lib/redis /var/lib/redis/starfield
    sed "s|__STARFIELD_REDIS_PASSWORD__|$REDIS_PASSWORD|" \
        "$ROOT/deploy/redis-starfield.conf" > /etc/redis/starfield.conf
    chown root:redis /etc/redis/starfield.conf
    chmod 0640 /etc/redis/starfield.conf
    install -m 0644 "$ROOT/deploy/redis-starfield.service" /etc/systemd/system/redis-starfield.service
    if grep -q '^STARFIELD_REDIS_URL=' "$ENV_FILE"; then
        sed -i "s|^STARFIELD_REDIS_URL=.*|STARFIELD_REDIS_URL=redis://:$REDIS_PASSWORD@127.0.0.1:6380/0|" "$ENV_FILE"
    else
        echo "STARFIELD_REDIS_URL=redis://:$REDIS_PASSWORD@127.0.0.1:6380/0" >> "$ENV_FILE"
    fi
    echo "redis: private instance on 127.0.0.1:6380 (password in $ENV_FILE)"
fi

# --- systemd units and timers -----------------------------------------
for unit in starfield-django.service starfield-backup.service starfield-backup.timer \
            starfield-maintain.service starfield-maintain.timer \
            starfield-uptime.service starfield-uptime.timer; do
    install -m 0644 "$ROOT/deploy/$unit" "/etc/systemd/system/$unit"
done
systemctl daemon-reload
# The probe only records failures in the journal; wire STARFIELD_UPTIME_HOOK in
# the env file to forward them somewhere a human already looks.
systemctl enable --now starfield-backup.timer starfield-maintain.timer starfield-uptime.timer >/dev/null
if [ "$WITH_REDIS" = 1 ]; then systemctl enable --now redis-starfield.service; fi

# --- Nginx snippets ----------------------------------------------------
install -d -m 0755 /etc/nginx/snippets
install -m 0644 "$ROOT/deploy/nginx-http.conf" /etc/nginx/snippets/starfield-limits.conf
install -m 0644 "$ROOT/deploy/nginx-proxy.conf" /etc/nginx/snippets/starfield-proxy.conf
install -m 0644 "$ROOT/deploy/nginx-api-upstream.conf" /etc/nginx/snippets/starfield-api-upstream.conf
install -m 0644 "$ROOT/deploy/nginx-api.conf" /etc/nginx/snippets/starfield-api.conf
install -m 0644 "$ROOT/deploy/nginx-static.conf" /etc/nginx/snippets/starfield-static.conf
# Optional TLS hardening (session tickets off); include it inside the HTTPS
# server{} if you want the mitigation for the 2026-10 nginx CVEs.
install -m 0644 "$ROOT/deploy/nginx-tls.conf" /etc/nginx/snippets/starfield-tls.conf

# The doctor answers "is this box's nginx patched", which is a per-host fact we
# cannot pin in the repo: the binary comes from the distribution.
install -m 0755 "$ROOT/deploy/nginx-doctor.sh" /usr/local/sbin/starfield-nginx-doctor
if ! /usr/local/sbin/starfield-nginx-doctor; then
    echo 'nginx 体检有需要确认的项；处置见 deploy/RUNBOOK.md 的「nginx 版本基线与 CVE 响应」。'
fi

# --- runtime CVEs ------------------------------------------------------
# The interpreter and the tooling on a box drift away from what we tested
# with; the baseline table is the one place that says which patch level is
# the minimum known-good, and the doctor compares them.
install -d -m 0755 /usr/local/share/starfield
install -m 0644 "$ROOT/deploy/runtime-baselines.tsv" /usr/local/share/starfield/runtime-baselines.tsv
install -m 0755 "$ROOT/deploy/runtime-doctor.py" /usr/local/sbin/starfield-runtime-doctor
if ! /usr/local/sbin/starfield-runtime-doctor; then
    echo '运行环境体检有需要确认的项；处置见 deploy/RUNBOOK.md 的「运行时版本基线」。'
fi

# --- fail2ban ----------------------------------------------------------
# Optional: the edge answers 429 long before Django sees the request, so a
# ban has to be driven from the nginx access log.  The jails only touch
# http/https, so a ban can never lock you out of SSH.
if [ "$WITH_FAIL2BAN" = 1 ]; then
    if ! command -v fail2ban-client >/dev/null 2>&1; then
        apt-get update -qq
        DEBIAN_FRONTEND=noninteractive apt-get install -y -qq fail2ban
    fi
    install -d -m 0755 /etc/fail2ban/filter.d /etc/fail2ban/jail.d
    install -m 0644 "$ROOT/deploy/fail2ban/filter.d/starfield-ratelimit.conf" \
        /etc/fail2ban/filter.d/starfield-ratelimit.conf
    install -m 0644 "$ROOT/deploy/fail2ban/filter.d/starfield-auth.conf" \
        /etc/fail2ban/filter.d/starfield-auth.conf
    install -m 0644 "$ROOT/deploy/fail2ban/jail.d/starfield.conf" \
        /etc/fail2ban/jail.d/starfield.conf
    # logpath points at the distribution default; if the site writes elsewhere,
    # edit /etc/fail2ban/jail.d/starfield.conf (RUNBOOK, section 9).
    systemctl enable --now fail2ban || echo 'fail2ban 已安装但未能启动；请检查 /etc/fail2ban/jail.d/starfield.conf 的 logpath'
    echo "fail2ban: jails starfield-ratelimit (429 flood) and starfield-auth (401 guessing)"
else
    echo "fail2ban: not installed (pass --with-fail2ban to ban floods and guessing)"
fi

# --- journald cap ------------------------------------------------------# The access log is one line per request; without a cap it can fill the data
# disk, which is the resource the readiness probe also watches.
install -d -m 0755 /etc/systemd/journald.conf.d
install -m 0644 "$ROOT/deploy/journald-starfield.conf" /etc/systemd/journald.conf.d/starfield.conf
systemctl restart systemd-journald || echo 'journald 配置已安装，但重启失败；请手工执行 systemctl restart systemd-journald'

cat <<'DONE'

installed.  Remaining manual steps:

1. /etc/nginx/nginx.conf: inside http{} add
       include /etc/nginx/snippets/starfield-limits.conf;
   and inside the star.wmmath.xin server{} add
       include /etc/nginx/snippets/starfield-proxy.conf;   # 429 + body limits
       include /etc/nginx/snippets/starfield-api.conf;
       include /etc/nginx/snippets/starfield-static.conf;   # the static frontend
       include /etc/nginx/snippets/starfield-tls.conf;      # optional TLS hardening
       (if that server{} already has a "location /" block for /var/www/starfield,
        remove it first: two location / blocks in one server is a config error)
2. nginx -t && systemctl reload nginx
3. sudo starfield-nginx-doctor   (version baseline + the 2026-10 nginx CVEs)
4. deploy/switch_to_django.sh   (backup, stop the old unit, start the new one)
5. deploy/rollback_to_legacy.sh if you ever need to go back (see deploy/RUNBOOK.md)
6. fail2ban-client status starfield-ratelimit   (only with --with-fail2ban)
DONE
