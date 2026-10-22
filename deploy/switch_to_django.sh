#!/usr/bin/env bash
# Switch /api from backend/ (starfield-api) to the Django service
# (starfield-django) on the same loopback port.  Run from a checkout that
# contains manage.py, starfield/, api/ and templates/:
#     sudo bash deploy/switch_to_django.sh
# nginx is not touched: it already proxies /api/ to 127.0.0.1:8091.
set -Eeuo pipefail
umask 022
if [ "$(id -u)" -ne 0 ]; then echo '请用 sudo bash 执行此脚本。'; exit 1; fi
package_dir="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd)"
venv="${STARFIELD_VENV:-/opt/starfield/venv}"
database=/var/lib/starfield/starfield.sqlite3
unit_dir=/etc/systemd/system

test -f "$package_dir/manage.py"
test -f "$package_dir/starfield/serve.py"
test -f "$package_dir/api/migrations/0002_space_indexes.py"
test -f "$package_dir/deploy/starfield-django.service"
command -v systemctl >/dev/null
if [ ! -x "$venv/bin/python" ]; then
    echo "找不到 venv 解释器：$venv/bin/python"
    echo "请先执行：python3 -m venv $venv && $venv/bin/pip install -r $package_dir/requirements.txt"
    exit 1
fi
if ! "$venv/bin/python" -c 'import django' >/dev/null 2>&1; then
    echo "venv 里没有 Django：$venv"
    echo "请执行：$venv/bin/pip install -r $package_dir/requirements.txt"
    exit 1
fi
"$venv/bin/python" -c 'import django, sys; print("Django", django.get_version(), "on", sys.version.split()[0])'

stamp="$(date +%Y%m%d-%H%M%S)-$$"
backup_dir="/root/starfield-backups/django-$stamp"
release_dir="/opt/starfield/releases/$stamp"
install -d -m 700 "$backup_dir"
if [ -e "$unit_dir/starfield-api.service" ]; then cp -a "$unit_dir/starfield-api.service" "$backup_dir/starfield-api.service"; fi
if [ -e "$unit_dir/starfield-django.service" ]; then cp -a "$unit_dir/starfield-django.service" "$backup_dir/starfield-django.service"; fi
if [ -L /opt/starfield/current ]; then readlink /opt/starfield/current > "$backup_dir/previous-release.txt"; fi
was_api_active=0
if systemctl is-active --quiet starfield-api; then was_api_active=1; touch "$backup_dir/was-api-active"; fi

rollback() {
    trap - ERR
    echo "切换未完成，正在恢复到旧服务。备份：$backup_dir"
    systemctl disable --now starfield-django || true
    rm -f "$unit_dir/starfield-django.service"
    if [ -e "$backup_dir/starfield-django.service" ]; then cp -a "$backup_dir/starfield-django.service" "$unit_dir/starfield-django.service"; fi
    if [ -s "$backup_dir/previous-release.txt" ]; then
        previous_release="$(cat "$backup_dir/previous-release.txt")"
        ln -sfn "$previous_release" /opt/starfield/.current-rollback
        mv -Tf /opt/starfield/.current-rollback /opt/starfield/current
    fi
    systemctl daemon-reload
    if [ "$was_api_active" -eq 1 ]; then systemctl enable --now starfield-api || true; fi
    echo '数据库未回退：迁移只新增 django_migrations 表与索引，旧 backend/ 会忽略它们。'
    echo '请把上方错误发给我。'
    exit 1
}
trap rollback ERR

# The two units share port 8091, so only one of them may ever be running.
systemctl stop starfield-api || true
systemctl disable starfield-api >/dev/null 2>&1 || true

if [ -f "$database" ]; then
    python3 - "$database" "$backup_dir/starfield.sqlite3" <<'PY'
import sqlite3, sys
with sqlite3.connect(sys.argv[1]) as source, sqlite3.connect(sys.argv[2]) as target:
    source.backup(target)
PY
fi
if [ -d /var/lib/starfield/files ]; then tar -czf "$backup_dir/files.tar.gz" -C /var/lib/starfield files; fi

install -d -m 755 "$release_dir/starfield" "$release_dir/api" "$release_dir/templates"
cp -a "$package_dir/manage.py" "$package_dir/requirements.txt" "$release_dir/"
cp -a "$package_dir/starfield/." "$release_dir/starfield/"
cp -a "$package_dir/api/." "$release_dir/api/"
cp -a "$package_dir/templates/." "$release_dir/templates/"
chmod -R u=rwX,go=rX "$release_dir"
ln -sfn "$release_dir" /opt/starfield/.current-new
mv -Tf /opt/starfield/.current-new /opt/starfield/current

# The unit hard-codes /opt/starfield/venv; rewrite it when another venv is used.
sed "s#/opt/starfield/venv#$venv#g" "$package_dir/deploy/starfield-django.service" \
    > "$backup_dir/starfield-django.service.candidate"
install -m 644 "$backup_dir/starfield-django.service.candidate" "$unit_dir/starfield-django.service"
systemctl daemon-reload

# Adopt the existing database: verify the legacy schema, record the migrations
# (--fake-initial only fakes 0001 because its tables already exist) and let
# 0002 create the spaces indexes.  Both commands are idempotent.
STARFIELD_DATABASE="$database" "$venv/bin/python" "$release_dir/manage.py" verify_legacy_schema
STARFIELD_DATABASE="$database" "$venv/bin/python" "$release_dir/manage.py" migrate --fake-initial --noinput

systemctl enable starfield-django
systemctl restart starfield-django
python3 - <<'PY'
import time, urllib.request, json
for attempt in range(20):
    try:
        with urllib.request.urlopen('http://127.0.0.1:8091/api/health', timeout=2) as response:
            assert json.load(response)['ok'] is True
        break
    except Exception:
        if attempt == 19: raise
        time.sleep(1)
PY
systemctl disable --now starfield-api >/dev/null 2>&1 || true
trap - ERR
echo "Django 服务已接管 /api。备份位置：$backup_dir"
echo "查看日志：journalctl -u starfield-django -n 50 --no-pager"
echo "运维面板：重启时给 serve.py 加 --tools，并设置 STARFIELD_TOOLS_TOKEN"
echo "回退：systemctl disable --now starfield-django && systemctl enable --now starfield-api"
