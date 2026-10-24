#!/usr/bin/env bash
# Return /api to backend/ (starfield-api) after a switch to Django.
#
# Both units listen on 127.0.0.1:8091, so the Django service has to stop before
# the old one can bind.  The database is shared on purpose: Django only added
# the django_migrations table and extra indexes, which the old service ignores.
#
#     sudo bash deploy/rollback_to_legacy.sh --dry-run   # show the steps
#     sudo bash deploy/rollback_to_legacy.sh             # actually roll back
set -Eeuo pipefail
umask 022

dry_run=0
for arg in "$@"; do
    case "$arg" in
        --dry-run) dry_run=1 ;;
        -h|--help)
            printf 'usage: %s [--dry-run]\n' "$0"
            printf '  --dry-run  print the commands without running them\n'
            exit 0 ;;
        *)
            printf '未知参数：%s（可用：--dry-run）\n' "$arg" >&2
            exit 2 ;;
    esac
done

if [ "$(id -u)" -ne 0 ]; then echo '请用 sudo bash 执行此脚本。'; exit 1; fi
command -v systemctl >/dev/null

unit_dir=/etc/systemd/system
health_url=http://127.0.0.1:8091/api/health

if [ ! -f "$unit_dir/starfield-api.service" ]; then
    echo "找不到旧服务单元 $unit_dir/starfield-api.service" >&2
    echo '它由 deploy/install.sh 安装。没有装过旧服务就没有可回退的目标。' >&2
    exit 1
fi

run() {
    if [ "$dry_run" -eq 1 ]; then
        printf '[dry-run] %s\n' "$*"
    else
        "$@"
    fi
}

# The timers stay enabled: they run manage.py from the release directory and
# never touch the HTTP port, so a rollback of /api does not need them stopped.
run systemctl disable --now starfield-django
run systemctl enable --now starfield-api

if [ "$dry_run" -eq 1 ]; then
    printf '[dry-run] poll %s until it answers\n' "$health_url"
    exit 0
fi

python3 - "$health_url" <<'PY'
import json, sys, time, urllib.request

url = sys.argv[1]
last = None
for attempt in range(20):
    try:
        with urllib.request.urlopen(url, timeout=2) as response:
            if json.load(response).get("ok") is True:
                print("旧服务已接管 /api")
                break
    except Exception as error:  # noqa: BLE001 - the reason is printed below
        last = error
    time.sleep(1)
else:
    print("旧服务启动后仍不健康：%r" % (last,), file=sys.stderr)
    print("查看日志：journalctl -u starfield-api -n 50 --no-pager", file=sys.stderr)
    print("想切回 Django：sudo bash deploy/switch_to_django.sh", file=sys.stderr)
    raise SystemExit(1)
PY

echo '数据库未回退：旧服务会忽略 django_migrations 表与 Django 新建的索引。'
echo '备份与维护定时器仍在运行（它们只读写数据库，不占用 8091 端口）。'
echo '重新切到 Django：sudo bash deploy/switch_to_django.sh'
