#!/bin/sh
# Read-only self-check for a host that runs the Django deployment.
#
# This answers one question: is this box still deployed the way RUNBOOK.md
# describes it?  Every step only reads -- systemd state, the loopback HTTP
# API, nginx's effective configuration, "manage.py showmigrations --plan",
# the newest backup's mtime and (optionally) "backup.sh --verify".  The
# script never writes a file, never changes a unit and never leaves the
# loopback interface, so it is safe on a live box.  Some probes still need
# root (systemctl is-active works unprivileged, nginx -t/-T usually needs
# root); run it with sudo to get every answer.
#
# Usage:
#   deploy/verify_deployment.sh
#
# Output: one line per check, "PASS  <name>: <detail>", "WARN ..." or
# "FAIL ...", then a PASS/WARN/FAIL summary.
# Exit status: 0 when nothing failed, 1 when at least one check FAILed.
# WARN never changes the exit status: a stale backup or a degraded readyz is
# something to look at, not a reason to fail a release.
#
# Environment:
#   STARFIELD_PREFIX              release root              (/opt/starfield)
#   STARFIELD_DATABASE            SQLite file               (/var/lib/starfield/starfield.sqlite3)
#   STARFIELD_BACKUP_DIR          backup directory          (/var/backups/starfield)
#   STARFIELD_PORT                gunicorn loopback port    (8091)
#   STARFIELD_SITE                public host for /tools    (star.wmmath.xin)
#   STARFIELD_BACKUP_MAX_AGE_HOURS  newest backup age limit (26)
#   STARFIELD_BACKUP_VERIFY       run backup.sh --verify?   (1; 0 skips it)
set -eu

PREFIX=${STARFIELD_PREFIX:-/opt/starfield}
DATABASE=${STARFIELD_DATABASE:-/var/lib/starfield/starfield.sqlite3}
BACKUP_DIR=${STARFIELD_BACKUP_DIR:-/var/backups/starfield}
PORT=${STARFIELD_PORT:-8091}
SITE=${STARFIELD_SITE:-star.wmmath.xin}
BACKUP_MAX_AGE_HOURS=${STARFIELD_BACKUP_MAX_AGE_HOURS:-26}
BACKUP_VERIFY=${STARFIELD_BACKUP_VERIFY:-1}

PY=$PREFIX/venv/bin/python
CURRENT=$PREFIX/current
BASE=http://127.0.0.1:$PORT
JOURNALD_DROPIN=/etc/systemd/journald.conf.d/starfield.conf

PASSED=0
WARNED=0
FAILED=0

pass() {
    PASSED=$((PASSED + 1))
    printf 'PASS  %s: %s\n' "$1" "$2"
}

warn() {
    WARNED=$((WARNED + 1))
    printf 'WARN  %s: %s\n' "$1" "$2"
}

fail() {
    FAILED=$((FAILED + 1))
    printf 'FAIL  %s: %s\n' "$1" "$2"
}

have() {
    command -v "$1" >/dev/null 2>&1
}

# --- 1. systemd units --------------------------------------------------
check_active() {
    unit=$1
    how=$2
    hint=$3
    if ! have systemctl; then
        if [ "$how" = warn ]; then
            warn "unit/$unit" "本机没有 systemctl，无法确认；$hint"
        else
            fail "unit/$unit" "本机没有 systemctl，无法确认；$hint"
        fi
        return
    fi
    state=$(systemctl is-active "$unit" 2>/dev/null || true)
    if [ "$state" = active ]; then
        pass "unit/$unit" "active"
    elif [ "$how" = warn ]; then
        warn "unit/$unit" "状态 $state；$hint"
    else
        fail "unit/$unit" "状态 $state；$hint"
    fi
}

check_enabled() {
    unit=$1
    if ! have systemctl; then
        fail "unit/$unit" "本机没有 systemctl，无法确认开机启用状态"
        return
    fi
    state=$(systemctl is-enabled "$unit" 2>/dev/null || true)
    case $state in
        enabled|enabled-runtime|static)
            pass "unit/$unit" "已启用（$state）" ;;
        *)
            fail "unit/$unit" "开机未启用（$state）；systemctl enable --now $unit" ;;
    esac
}

# The API is the only unit that must be up; Redis is optional (the installer
# only adds it with --with-redis, and the gates fall back to per-process).
check_active starfield-django fail "gunicorn 没起；处置见 deploy/RUNBOOK.md 第 1 节"
check_active redis-starfield warn "可选层：闸门/缓存退回进程内，读写仍可用"
check_enabled starfield-backup.timer
check_enabled starfield-maintain.timer

# --- 2/3. loopback HTTP ------------------------------------------------
if ! have curl; then
    fail "http/health" "缺少 curl，无法探测 $BASE/api/health"
    fail "http/readyz" "缺少 curl，无法探测 $BASE/api/readyz"
else
    health=$(curl -fsS --max-time 5 "$BASE/api/health" 2>/dev/null || true)
    if printf '%s' "$health" | grep -Eq '"ok"[[:space:]]*:[[:space:]]*true'; then
        pass "http/health" "$BASE/api/health 返回 ok"
    else
        fail "http/health" "$BASE/api/health 没有返回 ok:true（$health）；进程/端口 $PORT 是否在听？"
    fi

    code=$(curl -s -o /dev/null -w '%{http_code}' --max-time 5 "$BASE/api/readyz" 2>/dev/null || true)
    case $code in
        200)
            pass "http/readyz" "200，核心检查通过（detail 只有回环直连才返回）" ;;
        503)
            detail=$(curl -s --max-time 5 "$BASE/api/readyz" 2>/dev/null | cut -c1-500 || true)
            warn "http/readyz" "503 未就绪（进程在，核心依赖坏了）：$detail"
            ;;
        *)
            fail "http/readyz" "返回 ${code:-无响应}；看 journalctl -u starfield-django -n 200" ;;
    esac
fi

# --- 4. migrations -----------------------------------------------------
if [ ! -x "$PY" ]; then
    fail "django/migrations" "找不到虚拟环境解释器 $PY（STARFIELD_PREFIX=$PREFIX）"
elif [ ! -f "$CURRENT/manage.py" ]; then
    fail "django/migrations" "找不到 $CURRENT/manage.py；release 是否切到了 $CURRENT？"
elif [ ! -f "$DATABASE" ]; then
    # Opening a missing SQLite file would create it; that is a write and a
    # fake pass, so stop here and let the operator find the real database.
    fail "django/migrations" "数据库不存在：$DATABASE（不创建空库）"
else
    plan=""
    if ! plan=$( cd "$CURRENT" && STARFIELD_DATABASE="$DATABASE" "$PY" manage.py showmigrations --plan 2>&1 ); then
        fail "django/migrations" "showmigrations 失败：$(printf '%s\n' "$plan" | tail -n 3)"
        plan=""
    fi
    if [ -n "$plan" ]; then
        pending=$(printf '%s\n' "$plan" | grep -c '\[ \]' || true)
        total=$(printf '%s\n' "$plan" | grep -c '^ *\[[ X]\]' || true)
        if [ "$pending" -gt 0 ]; then
            fail "django/migrations" "$pending 个迁移未应用：$(printf '%s\n' "$plan" | grep '\[ \]' | head -n 3 | tr '\n' ' ')；上机前先 manage.py migrate"
        else
            pass "django/migrations" "$total 个迁移均已应用"
        fi
    elif [ -x "$PY" ] && [ -f "$CURRENT/manage.py" ] && [ -f "$DATABASE" ]; then
        warn "django/migrations" "showmigrations --plan 没有输出，无法判断"
    fi
fi

# --- 6. backups --------------------------------------------------------
if [ ! -d "$BACKUP_DIR" ]; then
    fail "backup/newest" "备份目录不存在：$BACKUP_DIR；starfield-backup.timer 从未成功？"
else
    newest=$(ls -1t "$BACKUP_DIR"/starfield-*.manifest 2>/dev/null | head -n 1 || true)
    if [ -z "$newest" ]; then
        newest=$(ls -1t "$BACKUP_DIR"/starfield-*.sqlite3 2>/dev/null | head -n 1 || true)
    fi
    if [ -z "$newest" ]; then
        fail "backup/newest" "$BACKUP_DIR 下没有 starfield-*.sqlite3/.manifest；先手工跑一次 deploy/backup.sh"
    else
        mtime=$(stat -c %Y "$newest" 2>/dev/null || true)
        now=$(date +%s)
        if [ -z "$mtime" ]; then
            warn "backup/newest" "读不到 mtime：$newest"
        else
            age=$(( (now - mtime) / 3600 ))
            if [ "$age" -gt "$BACKUP_MAX_AGE_HOURS" ]; then
                warn "backup/newest" "最新一份是 ${age}h 前（上限 ${BACKUP_MAX_AGE_HOURS}h）：$(basename "$newest")；看 systemctl list-timers starfield-backup.timer"
            else
                pass "backup/newest" "$(basename "$newest")，${age}h 前"
            fi
        fi
    fi
fi

if [ "$BACKUP_VERIFY" = 1 ]; then
    if [ ! -x "$CURRENT/deploy/backup.sh" ]; then
        warn "backup/verify" "找不到 $CURRENT/deploy/backup.sh，跳过深度校验"
    elif [ ! -x "$PY" ]; then
        warn "backup/verify" "找不到 $PY，跳过深度校验"
    else
        if verified=$( STARFIELD_DATABASE="$DATABASE" STARFIELD_BACKUP_DIR="$BACKUP_DIR" STARFIELD_PYTHON="$PY" "$CURRENT/deploy/backup.sh" --verify 2>&1 ); then
            pass "backup/verify" "$(printf '%s' "$verified" | tail -n 1)"
        else
            fail "backup/verify" "校验失败：$(printf '%s' "$verified" | tail -n 2)"
        fi
    fi
else
    warn "backup/verify" "STARFIELD_BACKUP_VERIFY=0，已跳过；发布前不要跳过"
fi

# --- 5. nginx ----------------------------------------------------------
if ! have nginx; then
    warn "nginx" "本机没有 nginx；若 API 由其它入口暴露，请手工确认 /tools 不可达"
else
    if configtest=$(nginx -t 2>&1); then
        pass "nginx/config" "nginx -t 通过"
    else
        fail "nginx/config" "$(printf '%s\n' "$configtest" | tail -n 2)"
    fi

    dump=""
    if dump=$(nginx -T 2>/dev/null); then
        for snippet in starfield-limits.conf starfield-api.conf; do
            if printf '%s\n' "$dump" | grep -q "$snippet"; then
                pass "nginx/include/$snippet" "已被 include"
            else
                fail "nginx/include/$snippet" "配置里没加载；按 install_django.sh 输出的 include 行补上"
            fi
        done
        if printf '%s\n' "$dump" | grep -Eq 'limit_req_zone[^;]*starfield_api'; then
            pass "nginx/zone/starfield_api" "限流 zone 已定义"
        else
            fail "nginx/zone/starfield_api" "没有 starfield_api 限流 zone；starfield-limits.conf 是否漏 include？"
        fi
        if printf '%s\n' "$dump" | grep -Eq 'location [\^~= ]*/tools'; then
            pass "nginx/tools-config" "/tools 的 404 location 已在配置里"
        else
            fail "nginx/tools-config" "配置里找不到 /tools 的 404 location；运维面板可能暴露"
        fi
    else
        warn "nginx/config-dump" "nginx -T 不可用（需要 root？），跳过 include/zone 核对"
    fi

    if have curl; then
        tools_code=$(curl -sk -o /dev/null -w '%{http_code}' --max-time 5 --resolve "$SITE:443:127.0.0.1" "https://$SITE/tools" 2>/dev/null || true)
        if [ "$tools_code" = 000 ] || [ -z "$tools_code" ]; then
            tools_code=$(curl -s -o /dev/null -w '%{http_code}' --max-time 5 --resolve "$SITE:80:127.0.0.1" "http://$SITE/tools" 2>/dev/null || true)
        fi
        case $tools_code in
            404)
                pass "http/tools" "公网 /tools 返回 404（nginx 拒绝）" ;;
            000|"")
                warn "http/tools" "回环 443/80 无响应，无法实测；确认 nginx 在听，再手工 curl https://$SITE/tools" ;;
            *)
                fail "http/tools" "/tools 返回 $tools_code，运维面板可能对公网开放" ;;
        esac
    fi
fi

# --- 7. journald cap ---------------------------------------------------
if [ ! -f "$JOURNALD_DROPIN" ]; then
    warn "journald/cap" "缺少 $JOURNALD_DROPIN；日志没有上限，磁盘可能被写满"
elif grep -q '^SystemMaxUse=' "$JOURNALD_DROPIN" && grep -q '^MaxRetentionSec=' "$JOURNALD_DROPIN"; then
    pass "journald/cap" "上限 $(sed -n 's/^SystemMaxUse=//p' "$JOURNALD_DROPIN")，保留 $(sed -n 's/^MaxRetentionSec=//p' "$JOURNALD_DROPIN")"
else
    warn "journald/cap" "$JOURNALD_DROPIN 不完整（缺 SystemMaxUse 或 MaxRetentionSec）"
fi

# --- summary -----------------------------------------------------------
printf '\n'
printf '合计：PASS %d / WARN %d / FAIL %d\n' "$PASSED" "$WARNED" "$FAILED"
if [ "$FAILED" -gt 0 ]; then
    printf '%s\n' "有 $FAILED 项 FAIL：先处理 FAIL 项，处置索引见 deploy/RUNBOOK.md 第 14 节。"
    exit 1
fi
printf '%s\n' "没有 FAIL；WARN 项按需处理（备份过期、readyz 降级、journald 上限都可能不影响当班服务）。"
exit 0
