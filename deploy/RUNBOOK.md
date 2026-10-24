# 星屿 · 运维手册（一页纸）

出问题时按顺序看：**服务 → 闸门 → 数据库 → 磁盘 → 备份**。下面每条命令都可以直接复制。

## 0. 服务地图

| 单元 | 作用 | 端口 / 路径 |
| --- | --- | --- |
| `starfield-django` | gunicorn 承载 `/api/` | 127.0.0.1:8091 |
| `starfield-api` | 旧的 `backend/` 服务（回滚目标） | 127.0.0.1:8091（**不能同时启动**） |
| `redis-starfield` | 闸门 + 缓存 + 限流 | 127.0.0.1:6380 |
| `starfield-backup.timer` | 每天备份 + 保留 7 份 | `/var/backups/starfield` |
| `starfield-maintain.timer` | 每周 `optimize_database` | — |
| `starfield-uptime.timer` | 每分钟探活 | `/api/health` |
| nginx | TLS、限流、`/tools` 拒绝 | 公网 443 → 8091 |

配置文件：`/etc/starfield/starfield.env`（0600，含 Redis 密码）。

## 1. 一分钟体检

```bash
systemctl is-active starfield-django redis-starfield
curl -s http://127.0.0.1:8091/api/health          # 进程活着
curl -s http://127.0.0.1:8091/api/readyz | head -c 400   # 能干活吗
systemctl list-timers 'starfield-*' --no-pager
df -h /var/lib/starfield /var/backups
```

- `/api/health` = **存活**：进程能响应。
- `/api/readyz` = **就绪**：数据库能读能写、迁移齐、磁盘够、上传目录可写、Redis 可达。
  - `status: "ok"` 一切正常；`"degraded"` 核心能用但可选层坏了（Redis/上传目录），HTTP 仍是 200；
  - 核心坏掉返回 **503**：`checks.database` / `migrations` / `disk` 哪个不是 `ok` 就从哪个查。
  - 直连回环会附 `detail`（路径、剩余字节、待应用迁移）；经 nginx 的请求只有结论。

## 2. 症状 → 处置

| 症状 | 大概率原因 | 先做什么 |
| --- | --- | --- |
| `503 code=overloaded`「服务繁忙」 | 4 个 worker 槽被占满（慢客户端、大请求） | `journalctl -u starfield-django -n 200 \| grep overloaded`；看 nginx 是否也在 503（`limit_req`），看攻击/爬虫 IP |
| `503 code=busy`「正在处理较大的星系」 | heavy 槽（1 个）被占，等 5s 超时 | 正常时是负载高；持续出现说明有个请求卡住：看日志里 `ms` 最大的那条路径 |
| `503 code=storage` | SQLite 拿不到写锁 / 磁盘满 / 库损坏 | `curl -s .../api/readyz`；`df -h`；`journalctl -u starfield-django \| grep -i "database is locked"` |
| `429 code=ratelimit` | 同一账号或 IP 超过窗口 | 正常防护。误伤就调 `api/http.py` 里的策略并发布 |
| `500 code=internal` | 未预期异常（不回显堆栈） | 用响应头 `X-Request-Id` 找日志：`journalctl -u starfield-django \| grep '"req":"<id>"'` |
| 全站 502/504 | gunicorn 没起 / 端口不对 | `systemctl status starfield-django`；`ss -ltnp \| grep 8091`；`nginx -t` |
| `/tools` 打不开 | 设计如此（nginx 对公网 404） | SSH 隧道：`ssh -L 8091:127.0.0.1:8091 服务器`，再访问 `http://127.0.0.1:8091/tools?token=…` |
| readyz `disk: low` | 数据盘余量 < 512MiB 或 < 3% | 清 `/var/backups` 旧份、清 journal（`journalctl --vacuum-size=200M`）、迁库 |
| readyz `migrations: pending` | 发布时没跑 migrate | `sudo -u starfield /opt/starfield/venv/bin/python /opt/starfield/current/manage.py migrate` |
| readyz `redis: error`（degraded） | Redis 停了或密码错 | 服务仍可用，但闸门退回**每个进程各算一份**、限流退回 SQLite。尽快 `systemctl restart redis-starfield` |
| 登录/注册变慢 | scrypt 只有 2 个并发槽 | 正常；CPU 打满时优先扩容而不是调大槽数（每槽 32MiB 内存） |

## 3. 闸门卡住（很少见）

租约 60 秒自动过期，等一分钟基本就恢复。要立刻清：

```bash
. /etc/starfield/starfield.env     # 读 STARFIELD_REDIS_URL
redis-cli -u "$STARFIELD_REDIS_URL" --scan --pattern 'starfield:gate:*' \
  | xargs -r redis-cli -u "$STARFIELD_REDIS_URL" del
```

**不要**为了「修 503」用 `FLUSHALL`：它同时清掉会话缓存与限流计数。

## 4. 备份、验证、恢复

```bash
sudo -u starfield /opt/starfield/current/deploy/backup.sh            # 立即备份
sudo -u starfield /opt/starfield/current/deploy/backup.sh --verify   # 校验最新一份
ls -1t /var/backups/starfield | head
```

恢复（演练过一次再依赖它）：

```bash
systemctl stop starfield-django
sudo -u starfield cp /var/backups/starfield/starfield-<stamp>.sqlite3 /var/lib/starfield/starfield.sqlite3
# 附件目录一起恢复时：先删掉 /var/lib/starfield/files，再解开对应的 files-<stamp>
chown starfield:starfield /var/lib/starfield/starfield.sqlite3
chmod 0600 /var/lib/starfield/starfield.sqlite3
systemctl start starfield-django
curl -s http://127.0.0.1:8091/api/readyz | head -c 200
```

异地副本：`STARFIELD_BACKUP_REMOTE` 指向目录就 `cp -a`，写成 `host:path` 时用 `rclone`（有）或 `rsync`。

## 5. 上机四步

```bash
sudo deploy/install_django.sh --with-redis     # 装 venv、单元、timer、nginx 片段、journald 上限
# 在 /etc/nginx/nginx.conf 的 http{} include limits；server{} include api + static
# （static 片段自带 location /，原来的静态 location 要删掉，否则 nginx 报重复 location）
sudo nginx -t && sudo systemctl reload nginx
sudo deploy/switch_to_django.sh                # 备份、停旧服务、迁移、起 Django、等健康
```

切换前自检：`python3 --version`（3.10+）、`systemctl --version`、`ss -ltnp | grep 8091`（应当空闲或被旧服务占用）、`df -h /var/lib/starfield`。

## 6. 回滚

```bash
sudo deploy/rollback_to_legacy.sh --dry-run    # 先看要做什么
sudo deploy/rollback_to_legacy.sh              # 停 Django，起旧的 starfield-api
```

数据库不回退：旧服务会忽略 `django_migrations` 表和新索引。想再切回来跑 `switch_to_django.sh`。

## 7. nginx 版本基线与 CVE 响应

nginx 是我们的 TLS 边界，而仓库不锁它的版本：`install_django.sh` 只放配置片段，二进制来自发行版。所以「这台机器打完补丁没有」只能在机器上回答。

2026-10-14 那批公告的修复线是 **1.30.6（stable）/ 1.31.7（mainline）**，五个 CVE 里四个的触发条件我们的配置天然不满足（没有 alias+rewrite、没有 njs、没有 aio on、没开 HTTP/3），唯独 **CVE-2026-97629**（会话票据伪造，可绕过 `ssl_verify_client` 的客户端证书校验）取决于你自己 `server{}` 的写法。

```bash
sudo starfield-nginx-doctor            # 0 = 没问题, 1 = 需人工确认, 2 = 必须处理
sudo starfield-nginx-doctor --strict   # 审计口径：版本低于上游修复线即算失败
sudo starfield-nginx-doctor --patched  # 发行版已 backport（DSA/USN），别再提醒版本
```

脚本由 `install_django.sh` 装到 `/usr/local/sbin/`，只读：不升级、不改配置、不重启。

手工核对的三个命令：

```bash
nginx -v                                            # 版本
nginx -T | grep -E 'ssl_session_(cache|tickets)'    # 是否命中 -97629 的条件
apt list --upgradable 2>/dev/null | grep -i nginx    # 发行版补丁状态
```

**临时缓解**（不想马上升级）：在 HTTPS 的 `server{}` 里 `include /etc/nginx/snippets/starfield-tls.conf;`，它把 `ssl_session_tickets off;`。代价只是 TLS 1.3 客户端的会话复用变少，功能不受影响。也可以显式配三把轮转的 `ssl_session_ticket_key`。不要为了缓解去开 HTTP/3 —— 那会引入另外两个 CVE。

**升级**：`apt upgrade nginx`（或换 nginx.org 官方源）→ `nginx -t` → `systemctl reload nginx` → 重跑 doctor。reload 不断连接，不需要切服务、不涉及数据库。

**回滚**：升级后 nginx 起不来就 `apt install nginx=<旧版本>`（或 `dpkg -i` 缓存里的 .deb），再 `nginx -t && systemctl reload nginx`；实在不行先把 `include starfield-tls.conf` 注释掉恢复上一份可用配置。Django 侧与数据库不受影响。

## 8. 日志与请求 id

- 访问日志：`journalctl -u starfield-django -n 200 --no-pager`（每请求一行 JSON：`ts/req/method/path/status/ms`）。
- 关闭访问日志（压测时）：`STARFIELD_ACCESS_LOG=0` 后重启。
- 用户报障：让对方给出页面上的请求 id（响应头 `X-Request-Id`），然后 `journalctl -u starfield-django | grep '"req":"<id>"'`。
- journal 上限是 500MiB / 30 天（`/etc/systemd/journald.conf.d/starfield.conf`）。
- 探针失败：`journalctl -u starfield-uptime`；要转发到手机/群里，在 env 文件里配 `STARFIELD_UPTIME_HOOK`。

## 9. 发布顺序与已知边界

- 功能分支 → PR → CI 全绿 → 合并 → 上机 `switch_to_django.sh`（它自带备份与自动回滚）。
- 已知与旧实现的差异：HTTP/1.0、JSON 无 `Content-Length`、重复的 `Origin`/`Content-Type`/`Content-Length` 被静默接受、`Server: StarfieldAPI`。详见 `README-Django迁移.md` 的「已知差异」。
- 静态前端由 nginx 直接托管（`/var/www/starfield`），请求根本不经过 Django。
