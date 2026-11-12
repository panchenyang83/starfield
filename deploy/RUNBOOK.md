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

## 8. 运行时版本基线（Python / Django / PHP / Node / Go / Tomcat / Java / .NET / LiteLLM）

nginx 之外的语言运行时同样会出洞，而且它们的补丁节奏和发行版不同步。仓库里只有一份基线：`deploy/runtime-baselines.tsv`，每个产品按主版本分支列出「最低已知良好补丁号」和对应的 CVE，采集日期写在文件头。

```bash
sudo starfield-runtime-doctor              # 0 = 通过, 1 = 需人工确认, 2 = 有必须处理的项
sudo starfield-runtime-doctor --json       # 交给监控/工单，字段里带每条 CVE
sudo starfield-runtime-doctor --patched    # 只问「到没到基线」，不再逐条列 CVE
sudo starfield-runtime-doctor --strict     # 审计口径：低于基线的都算失败
```

脚本由 `install_django.sh` 装到 `/usr/local/sbin/`，基线表装到 `/usr/local/share/starfield/`。它只读：不装软件、不改配置、不重启。

表里第六列 role 说明这个运行时和本项目的关系：used（生产真的在跑：python/django/nginx）、
dev（只有开发与 CI 用：pip/node，补丁仍要跟）、unused（本项目不用：php/tomcat/java/go/rustup/cargo/dotnet/litellm）。
unused 的行装了也只显示版本并标 NOTE，不参与退出码——机器上有别人的 PHP 8.1 不是本项目的问题，
但报告开头会把「本项目使用 / 开发·CI / 未使用」分开列出来。

退出码的取舍值得记一下：**只有 FAIL 才是 2**，而 FAIL 只可能来自 used/dev 的版本落后。
python 是本项目必需项（读不到版本算 WARN）；unused 一律 NOTE（含 Java / .NET / Cargo 这种 manual 基线，--strict 下也不失败）；
没装的记 SKIP。所以 `0` 不代表所有产品都合规，只代表没有必修项。

处置：

- **版本低于基线**：升到表里的最低版本（Django 用 `pip install -U "Django>=5.2.18"` 后重启；Python / PHP / Node / Go 用发行版源或官方源；Tomcat 换对应 patch 的 tarball）。
- **表里写 `manual`**（Java / .NET / Cargo）：没有单一补丁号，按表最后一列的 CVE 去对应公告自查；Rust 生态看 RustSec。
- **表过期了**：改 `deploy/runtime-baselines.tsv` 并更新文件头日期，跑 `python -m unittest tests.test_runtime_doctor`，格式坏了会立刻报错。

基线不是「装了就必须升」的通牒 —— 它回答的是「这台机器上跑的版本有没有已知的、影响我们的洞」。上一节 `starfield-nginx-doctor` 的回答会并入本节报告里 nginx 那一行，不必跑两遍。

## 9. 日志与请求 id

- 访问日志：`journalctl -u starfield-django -n 200 --no-pager`（每请求一行 JSON：`ts/req/method/path/status/ms`）。
- 关闭访问日志（压测时）：`STARFIELD_ACCESS_LOG=0` 后重启。
- 用户报障：让对方给出页面上的请求 id（响应头 `X-Request-Id`），然后 `journalctl -u starfield-django | grep '"req":"<id>"'`。
- journal 上限是 500MiB / 30 天（`/etc/systemd/journald.conf.d/starfield.conf`）。
- 探针失败：`journalctl -u starfield-uptime`；要转发到手机/群里，在 env 文件里配 `STARFIELD_UPTIME_HOOK`。

## 10. 被打的时候（DDoS / 爬虫 / 扫描器）

先分清是哪一类，处置完全不同。

```sh
# 1) 站还活着吗（就绪语义：ok / degraded / 503 down）
curl -s http://127.0.0.1:8091/api/readyz | head -c 400; echo

# 2) 谁在打：429 的发起者排行（边缘 zone 与 app 配额都打 429）
grep ' 429 ' /var/log/nginx/access.log | awk '{print $1}' | sort | uniq -c | sort -rn | head -20

# 3) 已经在封谁
fail2ban-client status starfield-ratelimit
fail2ban-client status starfield-auth
fail2ban-client banned          # 全部 jail 的封禁列表
```

| 症状 | 判断 | 处置 |
| --- | --- | --- |
| 大量 429、`limit_req` 生效 | 单 IP 或小段 IP 刷接口 | 等 fail2ban 自动封（20 次/10 分钟 → 30 分钟）；急的时候手工封：`fail2ban-client set starfield-ratelimit banip 203.0.113.9` |
| 大量 401 针对 `/api/auth/login` | 撞库 | `starfield-auth` jail（5 次/10 分钟 → 4 小时）；同时确认 `/api/auth/login` 走的是 `starfield_auth` zone（3r/s） |
| 大量 404 打 `/.env`、`/wp-login.php`、`*.php` | 扫描器 | nginx 已直接 404，不进 Django；只需确认 access.log 里这些 404 没有变成 200 |
| 200 但 CPU 打满 | 爬虫在抓公开作品流 / 搜索 | 看 `starfield_expensive` zone（5r/s）与 app 配额（search 40/min、gallery 120/min，只在 Redis 可用时生效）；必要时临时把 zone 的 `rate` 调小后 `nginx -s reload` |
| 带宽打满、`/api/files/` 流量大 | 大文件被反复拉 | `location /api/files/` 已有 `limit_rate 8m`；必要时临时降到 `limit_rate 1m` 并 `reload` |
| `503 overloaded` 持续 | 闸门被打满（worker 4 槽） | 这是保护，不是故障；确认是攻击就让边缘先挡（zone 收紧 / fail2ban），不要抬高 `WORKER_LIMIT` |
| 连接数打满、`worker_connections` 告警 | 慢速攻击 / 连接耗尽 | 已配 `client_header_timeout 10s`、`client_body_timeout 15s`、`send_timeout 15s`、`keepalive_timeout 20s`、`reset_timedout_connection on`；确认生效：`nginx -T | grep -E "client_header_timeout|reset_timedout"` |

手工解封（误封申诉时）：

```sh
fail2ban-client set starfield-ratelimit unbanip 203.0.113.9
fail2ban-client set starfield-auth unbanip 203.0.113.9
```

保留证据：把 `X-Request-Id`、时间段、`access.log` 对应行、`fail2ban-client banned` 的截图存下来，再动手清日志。

### 真被打穿时（带宽/连接层）

单机 nginx 挡不住流量型 DDoS，这一步只能靠上游：

1. **Cloudflare（可选，尚未启用）**：`deploy/nginx-realip.conf` 是现成片段，启用步骤写在文件头（先切 NS、再 include、最后只放行 CF 网段回源）。没有 CDN 时不要 include 它。
2. **云厂商的 DDoS 高防 / 流量清洗**：直接在控制台开，不需要改代码。
3. **临时把源站只对 CDN 网段开放**：`ufw`/安全组里封掉 80/443 的其它来源。
4. 极端情况：`systemctl stop nginx`（站点下线，但数据库与备份不受影响），等流量过去再起。

事后要做的三件事：

- 看 `journalctl -u starfield-django --since "-1h" | grep -c '"status":5'` 确认没有把 5xx 打出来；
- 看 `deploy/backup.sh` 的 timer 是否照常跑过（`systemctl list-timers starfield-backup.timer`）；
- 如果某个 IP 段反复来，写进 `/etc/fail2ban/jail.d/starfield.conf` 的 `ignoreip` 反面 —— 也就是保持封禁，不要加白。

## 11. 发布顺序与已知边界

- 功能分支 → PR → CI 全绿 → 合并 → 上机 `switch_to_django.sh`（它自带备份与自动回滚）。
- 运行时版本基线：`deploy/runtime-baselines.tsv`，上机先跑 `sudo starfield-runtime-doctor`（见第 8 节）。
- 已知与旧实现的差异：HTTP/1.0、JSON 无 `Content-Length`、重复的 `Origin`/`Content-Type`/`Content-Length` 被静默接受、`Server: StarfieldAPI`。详见 `README-Django迁移.md` 的「已知差异」。
- 静态前端由 nginx 直接托管（`/var/www/starfield`），请求根本不经过 Django。

## 12. 令牌（签发、吊销、过期）

API 令牌给脚本、CI 和 agent 用，不要共用网页会话 cookie。数据库（`api_tokens`）只存 sha256 摘要，明文只在签发时出现一次。

签发（明文只显示一次）：

```bash
cd /opt/starfield/current
sudo -u starfield env STARFIELD_DATABASE=/var/lib/starfield/starfield.sqlite3 \
  /opt/starfield/venv/bin/python manage.py issue_token alice \
  --scopes read,write --provider ci --days 90
```

输出 `token   sf_…`、`id`、`scopes`、`expires`（epoch 秒；`--days 0` 表示不过期）。立刻存进密码管理器：丢了找不回，只能吊销重发。

用法：请求头 `Authorization: Bearer sf_…`。带 Bearer 的请求不校验 Origin/CSRF；`read` 只能读，写接口要 `write`，权限不够返回 403 `code=scope`。
过期或被吊销：401 `code=token`「登录凭证无效，请重新登录。」；客户端不要重试旧 token，重新签发。

吊销：

```bash
# 单个 token（泄露、笔记本丢失）
sudo -u starfield env STARFIELD_DATABASE=/var/lib/starfield/starfield.sqlite3 \
  /opt/starfield/venv/bin/python manage.py revoke_token \
  --token sf_… --reason "笔记本丢失" --operator ops

# 按账号全吊销（离职、批量泄露）
sudo -u starfield env STARFIELD_DATABASE=/var/lib/starfield/starfield.sqlite3 \
  /opt/starfield/venv/bin/python manage.py revoke_token \
  --username alice --reason "离职" --operator ops
```

输出 `revoked N token(s)`；按账号重复吊销返回 0（幂等）。`--token` 找不到或已吊销会以 `no token matches that value` 退出——同样是幂等语义，不是故障。

审计：`moderation_events` 记录 `revoke-token` / `suspend` / `reinstate`，最近 20 条这样看：

```bash
sqlite3 /var/lib/starfield/starfield.sqlite3 \
  "select created_at, action, target, operator_user_id, reason from moderation_events order by created_at desc limit 20;"
```

字段：`id`、`actor_user_id`、`principal_user_id`、`action`、`target`、`reason`、`operator_user_id`、`created_at`。

## 13. 停用账号（只拦写，不拦读）

停用一个主体：主体本身 + 所有 `primary_user_id` 指向它的 agent 账号一起停用，并当场吊销这些账号手上的 API token。

```bash
cd /opt/starfield/current
sudo -u starfield env STARFIELD_DATABASE=/var/lib/starfield/starfield.sqlite3 \
  /opt/starfield/venv/bin/python manage.py suspend_account alice \
  --reason "spam" --operator ops
```

输出 `suspended N account(s); M token(s) revoked`，后面逐行是账号 id。

语义（别把它当封号）：读接口完全不受影响；所有写接口在入口返回 403 `code=suspended`「该账号已被限制，请联系站点维护者。」。网页会话保留，所以恢复后不用重新登录；但已经吊销的 token 不会复活。

验收（用该账号的 token）：读应 200，写应 403 `suspended`。

```bash
curl -s -o /dev/null -w '%{http_code}\n' \
  -H "Authorization: Bearer sf_…" http://127.0.0.1:8091/api/session
curl -s -o /dev/null -w '%{http_code}\n' -X PUT \
  -H "Authorization: Bearer sf_…" http://127.0.0.1:8091/api/me/node
```

恢复：

```bash
sudo -u starfield env STARFIELD_DATABASE=/var/lib/starfield/starfield.sqlite3 \
  /opt/starfield/venv/bin/python manage.py suspend_account alice \
  --reinstate --reason "误判" --operator ops
```

恢复只把 status 改回 `active`；token 仍是 revoked，agent/CI 需要重新 `issue_token`。审计同上，`action=suspend` / `reinstate`。

## 14. 上机验证清单

每次发布或大变更后，在服务器上跑（只读：不重启、不写文件）：

```bash
cd /opt/starfield/current
sudo deploy/verify_deployment.sh; echo "exit=$?"
```

`exit=0` 表示没有 FAIL，`exit=1` 表示至少一项 FAIL。逐条读输出：

- `unit/starfield-django` 必须 `active`；`unit/redis-starfield` 不 active 只是 WARN（可选层，闸门退回进程内）；两个 timer 必须 enabled，否则重启后不再备份/维护。
- `http/health` 必须返回 ok；`http/readyz` 200 正常；503 说明核心依赖坏了（看 `checks.database` / `migrations` / `disk`），WARN 里会带 detail（只有回环直连拿得到）。
- `django/migrations`：出现未应用迁移即 FAIL，先 `manage.py migrate` 再重跑。
- `backup/newest`：最新一份超过 26h 是 WARN；`backup/verify` 失败是 FAIL——这份备份不可用于恢复，先手工跑一次 `deploy/backup.sh` 并查 timer。
- `nginx/*` 与 `http/tools`：snippet 已 include、`starfield_api` 限流 zone 在、公网 `/tools` 返回 404；`nginx -t` 失败直接 FAIL。
- `journald/cap`：`/etc/systemd/journald.conf.d/starfield.conf` 缺失或没有上限是 WARN。
- 默认路径可用 `STARFIELD_PREFIX`、`STARFIELD_DATABASE`、`STARFIELD_BACKUP_DIR`、`STARFIELD_PORT` 覆盖。
- WARN 不参与退出码：值当看一眼，但不该成为回滚理由。

备份恢复演练（每季度一次，绝不覆盖线上库）：

```bash
# 1) 校验最新一份：哈希 + PRAGMA integrity_check
sudo -u starfield /opt/starfield/current/deploy/backup.sh --verify

# 2) 复制到临时目录再打开核对
tmp=$(mktemp -d)
sudo install -m 0600 /var/backups/starfield/starfield-<stamp>.sqlite3 "$tmp/restore.sqlite3"
sudo sqlite3 "$tmp/restore.sqlite3" "pragma integrity_check; select count(*) from users; select count(*) from nodes;"

# 3) 核对完清理
sudo rm -rf "$tmp"
```

正式恢复步骤见第 4 节；恢复后务必再跑一次 `deploy/verify_deployment.sh`。
