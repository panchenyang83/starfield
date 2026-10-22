#!/usr/bin/env bash
# Run after extraction: sudo bash /root/starfield-accounts/deploy/install.sh
set -Eeuo pipefail
umask 022
if [ "$(id -u)" -ne 0 ]; then echo '请用 sudo bash 执行此脚本。'; exit 1; fi
package_dir="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd)"
nginx_config=/etc/nginx/sites-available/starfield
test -f "$package_dir/dist/index.html"
test -f "$package_dir/backend/server.py"
test -f "$nginx_config"
command -v python3 >/dev/null
command -v nginx >/dev/null
command -v systemctl >/dev/null
# starfield-django and starfield-api both bind 127.0.0.1:8091; installing this
# one over a running Django service would take the port away from the live API.
if systemctl is-active --quiet starfield-django; then
    echo 'starfield-django 正在占用 8091，先 systemctl disable --now starfield-django 再运行本脚本。'
    exit 1
fi
python3 -c 'import sys, sqlite3, hashlib; assert sys.version_info >= (3,10); hashlib.scrypt(b"probe",salt=b"0123456789abcdef",n=32768,r=8,p=3,maxmem=67108864)'
nginx -t

stamp="$(date +%Y%m%d-%H%M%S)-$$"
backup_dir="/root/starfield-backups/$stamp"
release_dir="/opt/starfield/releases/$stamp"
install -d -m 700 "$backup_dir"
python3 "$package_dir/deploy/configure_nginx.py" "$nginx_config" "$backup_dir/nginx-candidate.conf"
cp -a "$nginx_config" "$backup_dir/starfield.conf"
if [ -e /etc/nginx/snippets/starfield-api.conf ]; then cp -a /etc/nginx/snippets/starfield-api.conf "$backup_dir/api-snippet.conf"; fi
if [ -e /etc/systemd/system/starfield-api.service ]; then cp -a /etc/systemd/system/starfield-api.service "$backup_dir/starfield-api.service"; fi
if [ -e /etc/systemd/system/starfield-django.service ]; then cp -a /etc/systemd/system/starfield-django.service "$backup_dir/starfield-django.service"; fi
if [ -L /opt/starfield/current ]; then readlink /opt/starfield/current > "$backup_dir/previous-release.txt"; fi
if systemctl is-active --quiet starfield-api; then touch "$backup_dir/was-active"; fi
if [ -d /var/www/starfield ]; then tar -czf "$backup_dir/web.tar.gz" -C /var/www/starfield .; fi

rollback() {
    trap - ERR
    echo "更新未完成，正在恢复站点配置。备份：$backup_dir"
    cp -a "$backup_dir/starfield.conf" "$nginx_config"
    if [ -e "$backup_dir/api-snippet.conf" ]; then cp -a "$backup_dir/api-snippet.conf" /etc/nginx/snippets/starfield-api.conf; else rm -f /etc/nginx/snippets/starfield-api.conf; fi
    if [ -e "$backup_dir/starfield-api.service" ]; then cp -a "$backup_dir/starfield-api.service" /etc/systemd/system/starfield-api.service; fi
    if [ -e "$backup_dir/starfield-django.service" ]; then cp -a "$backup_dir/starfield-django.service" /etc/systemd/system/starfield-django.service; fi
    if [ -s "$backup_dir/previous-release.txt" ]; then
        previous_release="$(cat "$backup_dir/previous-release.txt")"
        ln -sfn "$previous_release" /opt/starfield/.current-rollback
        mv -Tf /opt/starfield/.current-rollback /opt/starfield/current
    fi
    if [ -f "$backup_dir/web.tar.gz" ]; then tar -xzf "$backup_dir/web.tar.gz" -C /var/www/starfield; fi
    systemctl daemon-reload
    if [ -e "$backup_dir/was-active" ]; then systemctl restart starfield-api || true; else systemctl disable --now starfield-api || true; fi
    nginx -t && systemctl reload nginx || true
    echo '数据库未删除或回退。请把上方错误发给我。'
    exit 1
}
trap rollback ERR

# Stop only this API while taking a consistent database + file snapshot.
if [ -e "$backup_dir/was-active" ]; then systemctl stop starfield-api; fi
if [ -f /var/lib/starfield/starfield.sqlite3 ]; then
    python3 - /var/lib/starfield/starfield.sqlite3 "$backup_dir/starfield.sqlite3" <<'PY'
import sqlite3, sys
with sqlite3.connect(sys.argv[1]) as source, sqlite3.connect(sys.argv[2]) as target:
    source.backup(target)
PY
fi
if [ -d /var/lib/starfield/files ]; then tar -czf "$backup_dir/files.tar.gz" -C /var/lib/starfield files; fi

if ! id starfield >/dev/null 2>&1; then useradd --system --user-group --no-create-home --shell /usr/sbin/nologin starfield; fi
install -d -m 750 -o starfield -g starfield /var/lib/starfield
install -d -m 755 "$release_dir/backend" /etc/nginx/snippets /var/www/starfield
cp -a "$package_dir/backend/." "$release_dir/backend/"
chmod -R u=rwX,go=rX "$release_dir"
ln -sfn "$release_dir" /opt/starfield/.current-new
mv -Tf /opt/starfield/.current-new /opt/starfield/current
install -m 644 "$package_dir/deploy/starfield-api.service" /etc/systemd/system/starfield-api.service
systemctl daemon-reload
systemctl enable starfield-api
systemctl restart starfield-api
python3 - <<'PY'
import time, urllib.request, json
for attempt in range(15):
    try:
        with urllib.request.urlopen('http://127.0.0.1:8091/api/health', timeout=2) as response:
            assert json.load(response)['ok'] is True
        break
    except Exception:
        if attempt == 14: raise
        time.sleep(1)
PY
install -m 644 "$package_dir/deploy/nginx-api.conf" /etc/nginx/snippets/starfield-api.conf
install -m 644 "$backup_dir/nginx-candidate.conf" "$nginx_config"
nginx -t
systemctl reload nginx
cp -a "$package_dir/dist/." /var/www/starfield/
chmod -R u=rwX,go=rX /var/www/starfield
trap - ERR
echo "空间与账号系统已安装。备份位置：$backup_dir"
echo '请访问 https://star.wmmath.xin ，按 Ctrl+F5，进入我的星系。'
echo '数据库和笔记位于 /var/lib/starfield ，以后更新不要删除此目录。'
