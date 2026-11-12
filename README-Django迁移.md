# Django 后端迁移说明

本目录记录把 `backend/` 的纯标准库 HTTP 服务迁移到 Django 的进度与约定。
迁移期间 **`dist/` 前端与 `/api` 契约保持不变**，前端不需要任何改动：所有端点的
路径、状态码、错误码、Cookie 与 CSRF 派生方式都与旧实现逐字一致。

## 状态

阶段 1–5b 已全部合并到 `main`：合并后 `main` 指向 `7253799`（tree `6e51e21b`，332 个文件），
CI run 39936249532 的 checks 与 django 两个 job 全绿。`backend/` 旧实现暂留作回滚与契约对照，
切换与回滚步骤见下文「部署」。

| 阶段 | 分支 | 内容 | 状态 |
| --- | --- | --- | --- |
| 1 | `feature/django-scaffold` | 工程骨架、9 张表 models、初始 migration、CI | 已合并（#3） |
| 2 | `feature/django-accounts` | 账号、会话、星图接口迁到 ORM，旧新双跑同一套用例 | 已合并（#4） |
| 3 | `feature/django-spaces-files` | 空间、上传、文件、删除、静态预览迁移；systemd 切换 | 已合并（#5） |
| 4 | `feature/django-tools` | 并发闸门、读超时、慢请求防护；`/tools` 运维面板；旧库结构校验 | 已合并（#6） |
| 4b | `feature/django-tools` | 传输层对齐（HTTP/1.1、`Content-Length`、拒重复头）、`0002` 索引迁移、SECRET_KEY 托管、一键切换脚本 | 已合并（#6） |
| 4c | `feature/django-db-tuning` | `0003` 性能索引、SQLite PRAGMA 调优、星图列表批量化（N+1 → 2 次查询）、限流 upsert、`optimize_database` 维护命令 | 已合并（#7） |
| 5 | `feature/django-production` | gunicorn 多进程、Redis 共享闸门、Nginx 边缘限流与 `/tools` 拒绝、备份/维护 timer、安装脚本 | 已合并（#8） |
| 5b | `feature/django-cache` | Redis 会话与星图缓存（墓碑 + 代际失效）、限流计数原子化 | 已合并（#9） |
| 5b+ | `feature/django-cache` | 复核修复：闸门在 Redis 故障时降级而不是全站 503；真 Lua 脚本测试与「缓存开启下的全量契约复跑」 | 已合并（#9） |
| 6 | `feature/discovery` | 发现路径：`GET /api/search`（星系 + 公开空间）、列表页「最近点亮」与「全部 / 我的」、游客默认列表 / 登录默认星图、`?view=` 链接 | 已提交 PR |
| 7 | `feature/works` | 作品流：`GET /api/gallery`（公开的文案 / 画稿 / 互动页面 / 笔记）、列表页第三个范围「作品」 | 已提交 PR |
| 8 | `feature/edges` | 显式引用边：`edges` 表与三个端点，空间页底部的「引用 / 被引用」面板与按搜索挑选目标 | 已提交 PR（#14） |
| 9 | `feature/pilot` | 书房试点：`seed_demo` 把一间带 5 篇阅读笔记的示例书房写进数据库（与真实内容同路径、同权限），作品范围加类型筛选 | 已提交 PR |
| 10 | `feature/dive` | 进入/离开星系的俯冲动画（零依赖，在既有 RAF 里做）；结构化访问日志与 `X-Request-Id`；每分钟健康探针与可选告警钩子；备份 manifest（sha256）、`--verify` 恢复演练与异地副本 | 已提交 PR |
| 11 | `feature/readyz` | `GET /api/readyz` 就绪探针（库可写 + 迁移/磁盘/上传目录/Redis）；回滚脚本、一页运维手册、静态站安全头、journald 上限 | 已提交 PR |
| 12 | `feature/nginx-hardening` | nginx 版本基线与 CVE 体检（`starfield-nginx-doctor`）、关会话票据的 TLS 片段、安装脚本装并在装完体检、运维手册的补丁与回滚流程 | 已提交 PR（#19） |
| 13 | `feature/abuse` | 边缘抗滥用：四档限流（api / auth / expensive / static）、慢速请求超时、扫描器与敏感路径 404、方法白名单、robots.txt、爬虫 1r/s、下载限速；超限从 503 改 429（前端会退避重试） | 已提交 PR（#20） |
| 14 | `feature/abuse-quota` | 应用层配额（search 40/min、gallery 120/min，只在 Redis 可用时计数）+ fail2ban 两个 jail（429 洪泛、401 撞库）+ Cloudflare realip 文档与「被打的时候」运维小节 | 已提交 PR（#21） |
| 15 | `feature/runtime-cve` | 运行时 CVE 基线表（Python / Django / pip / Node / PHP / Tomcat / Java / Go / Rust / .NET / LiteLLM / nginx，按 used/dev/unused 标注本项目是否使用）与只读体检脚本，装机时自动跑一次 | 已提交 PR（#22） |
| 16 | `feature/stability` | 稳定性加固：容量单一来源（闸门槽数与 workers×threads 对齐）、探针不排队、uptime 改探就绪、备份的空间与体积守护、FTS5 trigram 搜索索引（老 SQLite 自动跳过）、缓存 TTL 抖动、下载限速与 `MemoryHigh`、前端重试加抖动 | 已提交 PR |
| 17 | `feature/ux-mobile` | 入场上手：俯冲方向改为「相机→被点的星」、落点改按新星系自身取景（`frameSystem`/`panelBias`，桌面让出 338px 侧栏）、落地后刚体归零不跳帧、标签阈值随系统尺寸放大；手机端星系页头部压成单行、信息卡改成可收起的底部 sheet、触控目标 44/48/54px；俯冲收敛（停 15 单位、40° 视场、遮罩 0.42、两端缓动，换场景那帧无尺度跳变）与星名亚像素＋迟滞定位 | 已提交 PR |
| 18 | `feature/responsibility` | P1a 责任骨架（PR 1）：`0006_responsibility` 给 `users`/`nodes`/`spaces` 加责任列并回填，新建 `account_bindings`/`api_tokens`/`moderation_events`/`reports` 四张表；O(1) `ADD COLUMN`，顺带修掉 0001/0002 重复声明索引导致的表重建崩溃 | 已提交 PR |
| 18b | `feature/responsibility` | P1a 责任接线（PR 2）：写路径记录 principal（`nodes`/`spaces` 的 `responsible_user_id`）；停用只拦写不拦读且连坐其 agent；会话缓存带责任字段并把键前缀升到 `sess2:` | 已提交 PR |
| 18c | `feature/responsibility-tokens` | P1a 令牌与处置（PR 3）：`api/tokens.py` 与 Bearer 认证（`read`/`write` 作用域、Cookie 优先、Bearer 免 CSRF/Origin）；`suspend_account`/`issue_token`/`revoke_token` 三个命令与 `moderation_events` 审计；停用即吊销该人及其 agent 的全部令牌 | 已提交 PR |
| 18d | `feature/reports-verify` | P1a 举报入口（PR 4）与上机自检：`POST /api/reports`（只报看得见的目标、5 次/小时、重复 409、72 小时 SLA）与 `manage.py list_reports` 处置队列；停用账号自动关闭针对该人的 open 举报；`deploy/verify_deployment.sh` 只读自检；`deploy/RUNBOOK.md` 增补令牌、停用、上机验证三节 | 已提交 PR |

`backend/` 旧实现保留在原处，**没有被删除**：它仍是线上正在运行的服务，也是
契约测试的第一实现。切换只需要把 systemd 指向新单元，回滚同样只是一条命令。

## 目录

```
manage.py                        Django 管理入口
requirements.txt                 依赖：Django 5.2 LTS、gunicorn、redis
starfield/settings.py            无 auth/session/admin/staticfiles 的精简配置
starfield/serve.py               单进程入口（wsgiref）：本地开发与应急，不需要 gunicorn
starfield/testing.py             契约测试用的真 HTTP 服务器工厂
starfield/server.py              wsgiref 服务器与请求处理器（serve.py 与测试共用）
starfield/wsgi.py                WSGI 入口，gunicorn 加载它
starfield/gunicorn_conf.py       生产容量参数（workers/threads/超时/日志），按 CPU 自适应
starfield/capacity.py            容量单一来源：workers/threads 与三道闸门的槽数（环境变量可覆盖）
starfield/gate.py                跨进程闸门：Redis 租约，无 Redis 时退回进程内信号量
starfield/cache.py               可选 Redis 缓存：会话条目、星图条目、代际计数器
api/limits.py                    Redis 原子限流（单条 Lua），无 Redis 时退回 SQLite
starfield/startup.py             启动检查：迁移是否补齐、Origin 与 Secure 取自哪里
starfield/secret_key.py          SECRET_KEY 的来源（环境变量或 0600 文件）
api/models.py                    9 张表（表名、列名与旧库一致）
api/http.py                      请求信封校验与 JSON 响应
api/security.py                  scrypt、会话令牌、CSRF 派生（与旧库通用）
api/service.py                   账号、会话、星图存取
api/responsibility.py            actor / principal：写路径的答责人，停用判定
api/tokens.py                    机器令牌：签发、校验（sha256）、作用域、吊销
api/spaces.py                    空间树与可见性
api/search.py                    公开搜索：星系摘要 + 可见空间（递归 CTE 判可见）
api/gallery.py                   公开作品流：可见空间里最近的四类内容
api/edges.py                     显式引用边：列出、添加、移除；可见性沿用 spaces.allowed
api/demo_notes.py                示例阅读笔记（生成无外链的独立 HTML 页）
api/management/commands/seed_demo.py  把示例书房写进数据库（幂等，--reset 重建）
api/management/commands/issue_token.py   签发 Bearer 令牌（明文只打印一次）
api/management/commands/revoke_token.py  按令牌或按账号吊销
api/management/commands/suspend_account.py  停用/恢复一个 principal（连坐其 agent，写审计）
api/files.py                     分片上传、磁盘配额、文件读取
api/deletion.py                  删除预览与级联删除
api/views.py                     路由与响应，含静态预览、并发闸门与超时
api/migrations/0002_space_indexes.py  --fake-initial 跳过的索引，改用幂等迁移补齐
api/migrations/0003_performance_indexes.py 热点查询索引（接管后真实执行）
api/migrations/0005_search_indexes.py      FTS5 trigram 搜索索引与触发器（不支持时跳过，搜索退回 LIKE）
api/migrations/0006_responsibility.py      责任骨架：users/nodes/spaces 责任列 + 回填，四张审计/绑定/令牌/举报表
api/readiness.py                 就绪探针：库可写、迁移补齐、磁盘余量、上传目录、Redis
api/request_log.py               每个请求一行结构化 JSON（隐私：不含查询串/Cookie/正文）
api/tools.py                     只读运维面板（HTMX + Alpine）
api/tool_urls.py                 面板路由
api/tool_assets/                 仓库自带的 htmx.min.js / alpine.min.js
api/management/commands/verify_legacy_schema.py  接管前的旧库结构校验
api/management/commands/optimize_database.py    维护：WAL 检查点、Planner 统计、可选 VACUUM
templates/tools/                 面板模板（服务端渲染，无前端构建）
deploy/starfield-django.service  新的 systemd 单元（gunicorn，端口与旧单元相同）
deploy/install_django.sh         安装脚本：用户、目录、venv、单元、timer、Nginx 片段
deploy/switch_to_django.sh       从旧单元切到新单元（带备份与自动回滚）
deploy/rollback_to_legacy.sh     把 8091 交还给旧单元（数据库不回退）
deploy/nginx-http.conf           http{} 片段：四档 limit_req zone、爬虫 UA 档、慢速请求超时
deploy/nginx-proxy.conf          server{} 片段：体积上限、429 语义、下载不落临时文件
deploy/nginx-api.conf            server{} 片段：按路径分档限流、拒绝 /tools
deploy/nginx-api-upstream.conf   location 片段：proxy_pass 与转发头（被上面五个 location include）
deploy/nginx-static.conf         server{} 片段：静态站与安全头、扫描器 404、robots.txt
deploy/nginx-tls.conf           server{} 片段：TLS 版本、会话缓存、关掉会话票据（CVE-2026-97629）
deploy/nginx-doctor.sh          体检：版本基线 + 五个 CVE 的触发条件（只读，装到 /usr/local/sbin）
deploy/runtime-baselines.tsv    运行时最低补丁号、CVE 与用途（used/dev/unused；唯一基线来源，带采集日期）
deploy/runtime-doctor.py        按基线体检这台机器；本项目没用的运行时只报 NOTE，不影响退出码
deploy/backup.sh                 在线备份（sqlite3 backup API + files/ 硬链接快照）
deploy/starfield-backup.{service,timer}    每日备份 timer
deploy/starfield-maintain.{service,timer}  每周 optimize_database timer
deploy/uptime_check.sh                       健康探针（每分钟，失败可转发到钩子）
deploy/starfield-uptime.{service,timer}     探针 timer
deploy/redis-starfield.{service,conf}      独立 Redis 实例（127.0.0.1:6380，带密码）
deploy/journald-starfield.conf            journal 上限与速率（访问日志不丢事故行）
deploy/fail2ban/filter.d/starfield-*.conf  429 洪泛与 401 撞库的匹配规则
deploy/fail2ban/jail.d/starfield.conf      两个 jail 的阈值与封禁时长（只封 http/https）
deploy/nginx-realip.conf                  Cloudflare 回源的真实 IP 片段（仅文档，未启用）
deploy/RUNBOOK.md                         一页运维手册：体检、症状处置、恢复、回滚
backend/                         旧实现，阶段 3 之后仍可用于回滚
```

## 本地运行

    python3 -m venv .venv && .venv/bin/pip install -r requirements.txt
    .venv/bin/python manage.py check
    .venv/bin/python manage.py migrate --noinput
    .venv/bin/python manage.py runserver 127.0.0.1:8092

`runserver` 只用于开发。要验证真正部署的入口，改用：

    .venv/bin/python starfield/serve.py --database var/dev.sqlite3 --dev --migrate --port 8092

`--dev` 同时决定三件事：Cookie 不加 `Secure`、默认 Origin 用回环 HTTP、由 Django
提供 `dist/` 静态预览；它不改 `DEBUG`，也不放宽 Origin 校验之外的任何检查。
不带 `--dev` 时只接受精确的 HTTPS Origin，静态文件仍然由 Nginx 提供。

数据库路径由 `STARFIELD_DATABASE` 指定，默认 `var/starfield.sqlite3`。

## 接管已有数据库

初始 migration 与旧库的表结构逐列一致，但 `--fake-initial` **只看表名**：它不比对
列、类型、索引或约束，漂移的旧库会被静默接管、直到请求时才报错。所以先校验、再接管：

    export STARFIELD_DATABASE=/var/lib/starfield/starfield.sqlite3
    python manage.py verify_legacy_schema      # 不一致就非零退出，先修库再继续
    python manage.py migrate --fake-initial

`verify_legacy_schema` 比对 9 张表的列名、声明类型、非唯一索引（`sessions_user`、
`spaces_parent`）与 `(owner_id, legacy_key)` 唯一索引，任何差异都会逐条列出。
`--fake-initial` 随后只在同名表存在时跳过建表，**不动任何已有数据**；只新增
Django 自己的 `django_migrations` 记录表。切换前请先备份 `/var/lib/starfield`。

`0001_initial` 里还声明了 `spaces_parent` 与 `(owner_id, legacy_key)` 唯一索引，
但 `--fake-initial` 会把整个 0001 记为已应用、**不执行其中任何建索引操作**。所以
`0002_space_indexes` 用 `SeparateDatabaseAndState` 在数据库层幂等地补建这两个索引：
旧库已有等价索引（旧 DDL 的 `UNIQUE(owner_id,legacy_key)` 落成 sqlite_autoindex）就跳过，
缺了就建。少了这个唯一索引，所有 `ON CONFLICT(owner_id, legacy_key)` 写入会直接失败，
这也是接管后要跑 `migrate` 而不只是 `--fake-initial` 的原因。

`--fake-initial` 只作用于 0001，所以 **0006 在线上会真实执行**：给 `users`/`nodes`/
`spaces` 加责任列（`role`/`status`/`account_kind`/`ai_generated` 用
`ALTER TABLE ... ADD COLUMN ... NOT NULL DEFAULT`，O(1)、不重建表）、建四张新表，并把
现有内容回填成各自的 owner。迁移前请务必先 `deploy/backup.sh`；它可逆
（`migrate api 0005` 会删列删表），但回填数据本身不会复原。

### 责任归属（阶段 18b）

写路径记录的是 **principal**（答责人），不是 **actor**（当前登录者）：普通账号
两者相同，agent 账号的 `primary_user_id` 指向它的主人。`api/responsibility.py`
是唯一来源：

* `save_node()` 写 `nodes.responsible_user_id`；`spaces.root()/create()/update()`
  写 `spaces.responsible_user_id`（空间更新会顺手修复 0006 之前写入的 NULL 行）。
* 停用（`users.status = 'suspended'`）只拦写：`PUT /api/me/node`、空间/上传/删除等
  写路由返回 `403 {"code":"suspended"}`，读接口（`/api/session`、`/api/nodes*`）照常。
  停用一个人会连坐它的 agent——agent 发布的内容由那个人负责。
* 停用判定**直接读库**，不信会话缓存：否则处置要等 `SESSION_TTL`（15 秒）后才生效。
* 会话缓存条目新增 `primary_user_id`/`status`/`account_kind`，键前缀从 `sess:`
  升到 `sess2:`，旧条目读作未命中，不会被当成“没有责任字段的用户”；Redis 里残留的
  旧前缀键会自行过期。
* 改密码不受停用影响：账号被盗时当事人仍需要能改密码。

### 机器令牌与处置（阶段 18c）

浏览器用 Cookie + CSRF；**脚本与 CLI 用 Bearer 令牌**，两条路互不回退：

```console
$ python manage.py issue_token alice --scopes read,write --days 90
token   sf_XXXXXXXXXXXXXXXXXXXXXXXXXXXXXXXXXXXXXXXXXXX
id      6f1c...
scopes  read write
expires 2027-02-10T09:00:00Z

$ curl -H "Authorization: Bearer sf_..." https://star.wmmath.xin/api/session
$ curl -X PUT -H "Authorization: Bearer sf_..." -H "Content-Type: application/json" \
    --data @node.json https://star.wmmath.xin/api/me/node
```

- 明文只在签发那一秒出现一次；库里只有 `sha256`。`api_tokens` 每行带
  `scopes`（空格分隔）、`state`、`expires_at`、`last_used_at`（每小时最多写一次，
  避免读变成写风暴）。
- 作用域：`read` 覆盖 `GET /api/session`、`/api/nodes*`、空间读与下载；
  `write` 覆盖所有写路由。缺权限是 `403 {"code":"scope"}`，令牌本身无效/吊销/过期是
  `401 {"code":"token"}`。
- **Bearer 不要求 `Origin` 与 `X-CSRF-Token`**：CSRF 攻击依赖浏览器自动附带凭证，
  而 `Authorization` 头不会被跨站表单带上，跨站请求还会先触发 preflight。反过来，
  Cookie 请求的规则一条没放松（缺 CSRF 头仍是 403 csrf）。
- Cookie 优先：带 Cookie 的请求即使同时带令牌也按 Cookie 认人。一个**格式合法但查不到**
  的 Cookie 不会回退到令牌——浏览器登出后就是匿名，而不是“悄悄变成令牌用户”。
  格式畸形的 Cookie 值才当作没带。
- `POST /api/auth/password` 与 `/api/auth/logout` 只接受浏览器会话：令牌不能改密，
  也不能替别人登出（`403 {"code":"session"}`）。
- 处置：`python manage.py suspend_account <用户名> --reason "..." [--operator 你的名字]`
  按 principal 生效（传 agent 用户名会解析到它的主人），停用即吊销该人及其所有 agent 的
  活跃令牌；`--reinstate` 恢复。每次处置写一行 `moderation_events`
  （`suspend`/`reinstate`/`revoke-token`，带原因、操作者与时间）。
- `python manage.py revoke_token --token sf_...` 或 `--username alice` 吊销单个/整账号；
  已吊销的再吊销会报“no token matches that value”，不会假装成功。
- 同一请求带两条 `Authorization` 头按重复信封头处理（`400 invalid_body`）。
- 未做（后续 PR）：处置的 Web UI 与通知。举报入口见下一节。

### 举报入口（阶段 18d）

现在有一个入口，让看见问题的人把它记下来；**队列是命令行**，不是后台网站：

```console
$ python manage.py list_reports                    # 默认只看 open，最多 50 条
$ python manage.py list_reports --state all --limit 200
$ python manage.py suspend_account <用户名> --reason "垃圾内容，已核实"
```

- `POST /api/reports`，body `{"targetType":"space|user|node","targetId":"...","reason":"..."}`；
  成功 `201 {"report":{"id","targetType","targetId","state","createdAt"}}`，
  `sla_due_at` 在库里是 `created_at + 72h`（不回头告诉举报人，避免被当成处理承诺）。
- 只能报**自己看得见**的目标：空间走 `spaces.allowed()`，看不见就是 `404 not_found`，
  这条 404 同时也是防探测；节点与账号只校验存在（id 不可猜）。
- 原因 strip 后 1–1000 字符；`targetType` 或 id 形状不对都是 `400 invalid_body`；
  同一目标同一人已有 open 举报是 `409 duplicate`，举报被处理后可以再报。
- 每人 5 次/小时（`apply_rate_limit`，第 6 次 `429` 带 `Retry-After`）。配额在可见性与
  查重之前计数，所以 404/409 的尝试也消耗额度——这与保存、登录的语义一致。
- 举报是写操作：停用账号 `403 suspended`；匿名 `401 session`；`read` 令牌 `403 scope`。
- `suspend_account` 会顺手把 `target_type='user'` 且指向该人及其 agent 的 open 举报
  标成 `resolved / resolution='suspended'`，队列里不会留着已经处理过的行。
  指向其节点/空间的举报**不会**自动关闭（最窄解释：举报的是内容，不是人）。
- 已知限制：`reports` 表没有 `(reporter, target, state)` 唯一索引，查重是事务内
  check-then-insert。SQLite 写串行下不会重复；换成 Postgres 之前要补一条部分唯一索引。
- `list_reports` 打码举报人（`al*****`）、压平换行、截断 60 字符，因为队列经常被粘贴到
  工单或聊天里；它不提供分页与总数，超过 `--limit` 的部分靠 `--state` 收窄。

## SECRET_KEY

Django 要求 `SECRET_KEY`，但本服务的会话与 CSRF 都在 `api/http.py`、`api/views.py`
里实现，Django 的签名框架没有被用到。为了不让“现在用不到”变成“以后被误用”，仓库里
**没有公开的默认值**，`starfield/secret_key.py` 按顺序取：

1. 环境变量 `STARFIELD_DJANGO_SECRET`（systemd 用 `Environment=` 注入）；
2. 环境变量 `STARFIELD_SECRET_FILE` 指向的文件；
3. `var/django-secret.key`：不存在就生成 `secrets.token_urlsafe(48)`，以 `0600` 写入。

文件系统只读时（CI、只读检出）退回进程内随机值，不写盘也不报错。`var/` 已在
`.gitignore` 里。轮换密钥只需删文件重启——会话存在数据库里，不依赖这个值，
不会把所有人踢下线。

## 依赖约定

旧文档中“不需要 pip 依赖”只描述 `backend/` 旧服务。Django 服务需要
Python 3.10+ 与 `pip install -r requirements.txt`：`Django`、`gunicorn`、`redis`。

两者都是可选的运行期依赖：`starfield/serve.py` 只用标准库，不装 gunicorn 也能跑；
`redis` 只在设置了 `STARFIELD_REDIS_URL` 时才被导入，没装或连不上时闸门自动退回
进程内信号量，缓存整体关闭、限流退回 SQLite（见下一节）。`requirements.txt` 里装它们
是为了生产单元能直接启动、CI 能验证这条路径。

## 接口（阶段 3 已全部由 Django 实现）

- `GET /api/health`
- `GET /api/readyz`（就绪：200 `ok`/`degraded`，503 `down`；`detail` 只给回环）
- `POST /api/auth/register`、`POST /api/auth/login`、`POST /api/auth/logout`、
  `POST /api/auth/password`
- `GET /api/session`
- `GET /api/nodes`、`GET /api/nodes/<id>`、`PUT /api/me/node`
- `GET /api/search?q=`（公开只读：星系摘要 + 整条链都公开的空间）
- `GET /api/gallery?kind=&limit=`（公开只读：最近的作品，最多 20 条）
- `GET /api/spaces/<id>/edges`（列出该空间的引用与被引用，需有该空间可见权）
- `POST /api/spaces/<id>/edges`（仅主人；`{"to":"s-…","label":"…"}`，重复 409）
- `DELETE /api/spaces/<id>/edges/<edgeId>`（仅主人）
- `GET /api/spaces/root/<nodeId>`、`GET /api/spaces/<spaceId>`、
  `GET /api/spaces/<spaceId>/delete-preview`
- `POST /api/spaces/<spaceId>/children`、`PUT /api/spaces/<spaceId>`、
  `DELETE /api/spaces/<spaceId>`
- `POST /api/spaces/<spaceId>/uploads`、`PUT /api/uploads/<fileId>`（分片）、
  `GET /api/uploads/<fileId>`（进度）、`POST /api/uploads/<fileId>/complete`、
  `DELETE /api/uploads/<fileId>`
- `GET /api/files/<fileId>`（带 `Content-Security-Policy` 的流式下载）

分片上传沿用旧协议：`Content-Type: application/octet-stream`、
`Content-Length` 与 `X-Upload-Offset` 必须与文件当前长度对齐，Origin 必须精确匹配，
`Sec-Fetch-Site` 只允许 `same-origin` / `none`。文件写在数据库同级的 `files/` 目录。

## 静态资源

生产环境由 Nginx 直接提供 `/var/www/starfield`，Django 对非 `/api/` 路径一律返回
`404 {"error":"没有找到这个页面。","code":"not_found"}`，与旧实现的 secure 模式一致；
只有在 `--dev` 下 `starfield/serve.py` 才会从 `dist/` 提供静态预览，并且仍然拒绝
`..`、`.` 段与目录外路径。

## 发现路径：搜索与列表（阶段 6）

地图回答「旁边是什么」，但从前的入口只有「找到一颗星」。阶段 6 补上文字侧的发现路径，
`dist/` 的视觉与三维场景没有改动。

- **`GET /api/search?q=`**：匿名、只读、有界。查询去空白后必须是 1–60 个字符，否则
  `400 code=search`（『请输入要搜索的内容。』/『搜索内容最多 60 个字符。』）。返回
  `{"query","nodes","spaces","truncated"}`，两组各最多 10 条；`truncated` 表示被截断。
  - `nodes`：只读 `nodes.summary_data`（匿名列表已经公开的摘要，HTML 已在写入时剥掉），
    因此搜索结果永远不会比 `GET /api/nodes` 泄露更多东西。
  - `spaces`：一条递归 CTE（`api/search.py` 的 `VISIBLE`）先求出「根与整条链都 public」
    的空间集合，再匹配标题；`kind='writing'` 的空间额外匹配正文 `payload.text`。命中项带
    `match: title|text`，前端据此显示「正文命中」。
  - 两处 `LIKE` 都转义了反斜杠、`%` 与 `_`，所以搜 `%` 不会把整个库捞出来。
- **列表页**（`dist/app.js`）：头部新增「最近点亮」（`/api/nodes` 按 `-updated_at`
  返回顺序里前 5 个真实账号，示例节点不参与）与「全部 / 我的」范围切换；「我的」复用
  已有的 `isOwn` 判定，未登录时给提示而不是空白。
- **我的坐标**：登录后列表头多一条自身星系摘要（用户名、空间数、标签数）与「打开 / 编辑」两个按钮，数据来自已缓存的 `GET /api/nodes` 列表，不新增端点。
- **默认视图**：首次访问落在列表（游客没有可飞的坐标），登录后自动回到星图；一旦用户
  自己切换过、或链接带 `?view=list|map`，选择就写入 `localStorage`（`xingyu.view.v1`）
  并被尊重。
- **搜索框**：星系命中仍在内存里即时计算；空间与笔记命中走一次 `/api/search`
  （250 ms 防抖，响应带序号，过期答案直接丢弃），点结果调用 `spacesUI.go(id)` 打开空间。

## 作品流：公开内容列表（阶段 7）

星图与搜索都是以「星系」为单位的，而一个星系里的文案、画稿、互动页面与笔记才是真正
被阅读的东西。阶段 7 增加一条纯内容的时间线，让不建星系的人也能先读到东西。

- **`GET /api/gallery?kind=&limit=`**：匿名、只读、有界。`kind` 可选
  `writing` / `drawing` / `html` / `book`，缺省表示四类都取；`limit` 缺省 12、允许 1–20，
  非法值与不支持的 `kind` 都是 `400 code=gallery`（『只支持文案、画稿、互动页面与笔记。』/
  『数量必须是 1 到 20 之间的整数。』）。返回 `{"spaces":[…],"truncated","kind"}`，
  每条带 `id / ownerId / owner / kind / kindLabel / title / createdAt / preview`。
- **可见性**：复用 `api/search.py` 的 `VISIBLE` 递归 CTE —— 根与整条链都 `public` 的空间
  才会出现在这里，所以「私有星系下挂了公开文案」不会被列出来。
- **预览**：`writing` 与 `book` 用 SQL 从 `payload.text` 取前 160 字（`json_valid` 保护
  损坏行），其他类型返回空串；前端再压成一行、超过 96 字加省略号。
- **列表页**：范围切换从「全部 / 我的」扩成「全部 / 我的 / 作品」。切到「作品」时
  「最近点亮」横条隐藏，读取一次 `/api/gallery?limit=20` 并缓存；点卡片走
  `spacesUI.go(space.id)` 打开对应的空间。请求带序号，晚到的旧答案会被丢弃。
- **没有新增渲染依赖**：仍然是原生 ES module，卡片复用 `.star-card` 的网格与键盘可达性。
## 引用边：把「关系」写成一句话（阶段 8）

星图上的连线来自「谁离谁近」的推测，读者无法据此判断两条内容真的相关。阶段 8 增加一张
`edges` 表：主人可以主动声明「这个空间引用了那个空间」，并附一句不超过 40 字的说明。

- **表结构**：`edges(id, owner_id, source_id, target_id, label, created_at)`，`owner_id` 外键到
  `users`，`source_id` / `target_id` 外键到 `spaces`（`on_delete=CASCADE`，所以删空间会一并
  清掉引用），索引 `edges_source` / `edges_target`，并有一条 `UNIQUE(owner_id, source_id, target_id)`
  防止同一主人重复引用同一对空间。迁移是 `api/migrations/0004_edge.py`。
- **读取** `GET /api/spaces/<id>/edges`：先过 `spaces.allowed`（没有可见权一律 404，和空间本身
  泄露的边界一致），再各取该空间作为源、作为目标的最近 100 条，返回
  `{"outgoing":[…],"incoming":[…],"own":bool}`。单侧条目在返回前过滤：目标/来源不是
  `public` 且不是这次请求者自己的引用，直接不出现 —— 引用不能变成绕过可见性的侧信道。
  每条带 `id / label / createdAt` 与被引用空间的名片（`id / title / kind / visibility / owner`）。
- **添加** `POST /api/spaces/<id>/edges`：只有空间主人能写（403『只有空间主人可以添加引用。』），
  `to` 必须是合法空间 id 且不能是自己（400『不能引用空间本身。』），并且必须有目标的可见权
  （否则 404，不说「存在但你看不到」）。重复引用由唯一约束落成 409『这个引用已经存在。』。
  该路由在 `spaces/` 前缀下，因此和其他写请求一样受共享闸门与保存额度约束。
- **移除** `DELETE /api/spaces/<id>/edges/<edgeId>`：只查 `id + source_id`，非主人 403，不存在 404。
- **界面**：空间页右下角固定一块「引用」卡片。主人有「＋ 引用」按钮：弹窗里搜索公开空间
  （复用 `/api/search`，250 ms 防抖并丢弃过期响应），点一条即写入，不需要手抄 id。每条引用
  可点开被引用的空间，主人可移除（先 `confirm`，`DELETE` 带空 body 以通过统一的正文校验）。
- **已知边界**：引用不跨账号共享语义（`owner_id` 是写引用的人）；目前不做「引用审批」或
  「双向确认」，也不计算引用计数排名 —— 先把关系写下来，排序留给后续。

## 试点：一间可读的书房（阶段 9）

「作品」范围解决了「有新内容可读」，但新访客第一次打开站点时目录是空的。阶段 9 用一个
管理命令把一间真实的示例书房写进数据库，让搜索、作品流与书房阅读在空站点上就有内容可走：

    .venv/bin/python manage.py seed_demo --password '换成自己的口令'

它走的是和普通用户完全相同的路径（`spaces.create`、`Files.start → chunk → complete`），
所以配额、可见性、文件读取与真实内容没有区别：

- 一个演示账号（默认 `starfield_demo`，可用 `--owner` 改名），一个主星系「夜读的星图」；
- 一间公开书房「夜读书房 · 阅读笔记」，默认 5 篇独立 HTML 阅读笔记（`--notes N` 控制）；
- 一篇公开文案「读完一章之后只留一句话」，用来演示 `writing` 的正文搜索；
- 一间私有书房与一本私有笔记：访客 404、也不出现在作品流里（可见性边界不是靠前端藏）。

命令是幂等的：已有演示书房时只提示，加 `--reset` 才先清空演示账号的空间与文件再重建
（账号行保留、口令刷新；清理走真实删除路径）。省略 `--password` 会生成随机口令并只打印一次。

上机建议：先在本地或预发跑一次看观感，再在生产执行；若 `starfield_demo` 已被真实用户注册，
用 `--owner` 换名。要撤下就把那间书房按空间删除流程清掉，命令不会自动回收。

前端配套：列表页「作品」范围上方是类型筛选（全部 / 笔记 / 文案 / 画稿 / 互动页面），
请求走 `GET /api/gallery?kind=`，不做本地过滤 —— 可见性与排序都以服务端为准。

## 性能与维护（阶段 4c）

阶段 1 只复刻了旧库的 3 个索引（`sessions_user`、`spaces_parent`、`spaces` 上
`(owner_id, legacy_key)` 的唯一约束）。线上数据的增长把旧实现的几处热点暴露出来，
`0003_performance_indexes` 与下面的调优把它们补上：

- **热点索引**：`nodes_recent` (`-updated_at`, `node_id`) 供 `GET /api/nodes` 的
  排序与 500 条上限；`sessions_expires` 供会话淘汰；`rate_limits_reset` 供限流清理；
  `space_files_owner` / `space_uploads_owner` / `space_uploads_space` /
  `space_uploads_created` 供文件删除与上传续传。`0003` 在 `--fake-initial` 路径下
  **不会被跳过**，所以接管既有库时它们会被真实创建。
- **SQLite PRAGMA**（`starfield/settings.py`，每条连接建立时执行）：
  `journal_mode=WAL`、`synchronous=NORMAL`、`busy_timeout=5000`、
  `cache_size=-32000`（约 32 MB）、`temp_store=MEMORY`、
  `mmap_size=268435456`（256 MB）、`wal_autocheckpoint=2000`。
  其中 `synchronous` 是持久性与吞吐的取舍：`NORMAL` 崩溃或断电可能丢掉最后若干个
  已提交事务，但不会损坏数据库；要回到旧实现那种逐事务 fsync，启动前设
  `STARFIELD_SQLITE_SYNCHRONOUS=FULL`（也接受 `OFF` / `EXTRA`）。
- **星图列表批量化**：列表的可见性过滤原本会按每条星图的 owner 与空间链逐条查库，
  500 条列表是上千次查询；现在 `api/service.py` 的 `filter_nodes()` 只用两次查询
  （星图→owner 映射、涉及到的全部空间行），链的判断在内存里走，单个星图
  （`GET /api/nodes/<id>`）复用同一实现，语义不变。
- **限流 upsert**：`apply_rate_limit()` 每个 bucket 一次 `UPDATE ... CASE` 完成
  「过期则重置、否则 +1」，过期行清理从每请求一次降为每 128 次请求一次。

维护命令（都可安全重复执行）：

    .venv/bin/python manage.py optimize_database           # PRAGMA optimize + WAL checkpoint
    .venv/bin/python manage.py optimize_database --vacuum  # 追加 VACUUM（会短暂占写锁）

建议用 systemd timer 每周跑一次 `optimize_database`；`--vacuum` 只在磁盘紧张时手动跑，
它需要与线上等量的空闲空间。

`verify_legacy_schema` 的判定也随之分级：**旧实现的基础索引**（`sessions_user`、
`spaces_parent`、`(owner_id, legacy_key)` 唯一约束）缺失会让命令失败（阻断
`--fake-initial`）；其余性能索引缺失只作为警告列出，因为 `0002` / `0003` 会在接管时
把它们建回来。

## 缓存与限流（阶段 5b）

多 worker 之后有两件事必须换掉进程内的实现：会话/星图的重复读取，以及限流计数。
两者都挂同一个 `STARFIELD_REDIS_URL`（安装脚本写入 `/etc/starfield/starfield.env`，
指向本机的独立实例 `redis-starfield`）。

### 缓存（`starfield/cache.py`）

键都在 `starfield:cache:` 前缀下，值一律是 JSON：

| 键 | 内容 | TTL | 失效方式 |
| --- | --- | --- | --- |
| `sess2:<token_hash>` | `id` / `username` / `password_hash` / `primary_user_id` / `status` / `account_kind` / `expires` | 15s | 删除会话前先写墓碑 `dead:<token_hash>`（60s） |
| `node:<user_id>` | `generation` + 整棵星图 JSON | 30s | 写入方提交后 `INCR` 代际计数器 |
| `dead:<token_hash>` | `1` | 60s | 过期即失效 |

- **会话**：命中后返回一个只读的 `User` 实例（调用方只读 id/username/password_hash；
  责任字段走同一份条目，见阶段 18b）。键前缀从 `sess:` 升到 `sess2:`，旧条目读作
  未命中，不会被当成“没有责任字段的用户”；Redis 里残留的旧前缀键会自行过期。
  去重读取 `dead:` 两次——命中时一次、写入前一次——所以“读到旧行的读者”不会在登出
  之后又把会话写回缓存；墓碑 TTL 大于条目 TTL，遮罩一定活得比被遮罩的条目久。
  登出、改密（作废全部会话）、登录时裁剪旧会话，都会先打墓碑再删行。
- **星图**：条目里带代际；读取顺序是**先读代际、再读行**，写入时沿用读到的代际，
  于是写入方提交后 `INCR` 会让竞态写下的条目变成未命中，而不是把旧数据当成新数据。
  `PUT /api/me/node` 与空间删除（根删除清空节点、非根删除重写 children）提交后都会 bump。
- 缓存故障一律当作未命中并退回数据库：这里所有 Redis 调用都吞异常，最多打一次
  启动告警，不会把请求变成 500。没配 `STARFIELD_REDIS_URL` 时整层是空操作。
- 代价：一个用户最多 10 条会话条目（各 15s）与 1 条星图条目（30s）。星图条目只存
  自己那一份，**公开列表不走缓存**（它已经批量化成 2 次查询），所以总占用与在线人数
  同阶，远小于 Redis 的 `maxmemory 64mb`。

### 限流（`api/limits.py`）

SQLite 版限流靠写锁串行化，多 worker 时每个进程各算一份配额，等于把上限乘上 worker 数。
现在 `apply_rate_limit()` 先走 Redis：一条 Lua 脚本在服务端完成“全部桶先查上限、再逐个
`INCR`、首次创建时 `EXPIRE`”，检查与自增之间没有窗口，也没有跨进程竞争：

- 键是 `starfield:rl:<sha256(identity)>`，与 SQLite 的 `rate_limits.bucket` 同算法，
  日志里依旧看不到 IP 或用户名。
- 被拒时在任何自增之前返回，`Retry-After` 取该桶剩余 TTL，文案与状态码不变
  （`429 {"code":"ratelimit"}`）。
- Redis 不可用或脚本报错时 `enforce()` 返回 `False`，**完整退回**原来的 SQLite 实现：
  降级是“少一层共享”，不是“没有限流”。
- 所以 `rate_limits` 表在启用 Redis 后不再增长；如需保留旧口径，删掉
  `STARFIELD_REDIS_URL` 重启即可，两边键互不影响。

## 已知差异（与旧 `backend/` 相比）

业务契约逐条对齐（状态码、中文文案、Cookie 属性、CSRF、分片协议、删除语义、静态预览
头部与长度、尾斜杠 404、删除墓碑 revision 不回退），传输层也已对齐：`HTTP/1.1` 状态行、
`Server: StarfieldAPI`、每个响应都带 `Connection: close` 与 `Content-Length`，
重复的 `Origin` / `Content-Type` / `Content-Length` 与旧实现一样分别拒成
403 / 415 / 400（`starfield/server.py` 在 `get_environ()` 里记下重复项，
`api/http.py` 与 `api/views.py` 据此判定，不再依赖 environ 的单值）。

剩余差异不影响前端，也不在契约用例的断言范围内：

- `Server` 头比旧实现少一个尾随空格：旧实现发的是
  `server_version + " " + sys_version`，而 `sys_version` 为空。
- 同一秒内多次登录时的设备淘汰顺序：旧实现按 `created_at DESC, rowid DESC` 保留最新
  9 条会话，Django 用 `-created_at, -token_hash`。只有在同一秒内登录超过 9 次时，
  被踢掉的设备可能不同，HTTP 层观察不到。
- `deploy/install.sh` 仍只部署旧 `backend/` 与 `starfield-api.service`；它现在会检测
  `starfield-django` 是否在跑并拒绝抢 8091 端口。Django 侧的系统依赖由阶段 5 的
  `deploy/install_django.sh` 负责，两者的目录与单元互不覆盖，但两个单元不能同时启动。
- `runserver` / `serve.py` 是单进程入口：没有 gunicorn 的多 worker，也没有 Redis 闸门
  （`WORKER` 只有 4 个线程的 `worker_slots`）。容量与闸门语义只对 systemd 单元成立。
- 流式响应（文件下载、静态预览）的工作槽在响应头返回时就释放，不覆盖整个传输过程；
  旧实现是字节发完之后释放。影响仅限“慢速客户端长时间下载”：它占 gunicorn 的线程与
  连接，但不占共享工作槽；内存仍由分块读取限制，不会因下载放大。

## 并发与超时

旧实现有两道进程内的闸门，Django 侧按同一语义实现（单进程对应一个 systemd 单元）：

- **工作线程闸门** `starfield/server.py` 的 `ThreadingWSGIServer.worker_slots`：
  最多 4 个请求同时在处理，第 5 个直接收到
  `503 {"error":"服务繁忙，请稍后再试。","code":"overloaded"}` 与 `Retry-After: 3`，
  而不是无限拉起线程。拒绝时会先把客户端已发出的字节读掉再关闭连接，否则
  Windows 会发 RST，客户端看到的是连接被重置而不是 503。
- **重请求闸门** `starfield/gate.py` 的 `HEAVY`（1 个槽、最多等 5 秒）：`PUT`、
  `/api/session`、登录/改密、`/api/spaces/*`、`/api/uploads/*`、
  `GET /api/nodes/<id>` 需要它；拿不到槽返回
  `503 {"error":"服务正在处理较大的星系，请稍后重试。","code":"busy"}`。
- **读正文超时**：每个连接 15 秒（`REQUEST_TIMEOUT`），超时返回
  `408 {"error":"提交超时，请重试。","code":"timeout"}`；`Content-Length` 只接受
  ASCII 数字，其余一律 400。

### 多进程下的共享闸门（阶段 5）

上面两道闸门原本是进程内信号量。gunicorn 会起多个 worker，进程内的槽彼此不可见：
两个 worker 可以各自放行一个重请求，闸门保护 SQLite 写锁的意义就没了。所以设置
`STARFIELD_REDIS_URL` 后，槽位改存 Redis（`starfield/gate.py`）：

- 每次取槽是一个 Lua 脚本：先清掉过期租约、再数活着的租约、最后写入自己的租约，
  两步之间不会被别的 worker 插进来。
- 租约 `LEASE_SECONDS=60`：worker 被 kill 时槽不会永久占死，60 秒后自动失效。
- Redis 连不上、超时或脚本报错时**退到本进程的信号量**，而不是让每个请求都 503：
  并发仍然被限制（4 个工作槽 / 1 个重槽），只是这份上限变成“每个进程一份”。
  每次故障只打一条告警（`starfield: gate heavy unavailable (...); using per-process slots`），
  `REDIS_RETRY_SECONDS=5` 后自动再试 Redis，恢复即回到跨进程共享，无需重启。
  取舍是可用性优先：Redis 抖一下不该等于整站 503，这与缓存层“故障退回数据库”同一原则。
- 是否共享由 `gate.redis_configured()` 决定，所以没配 Redis 时（开发、契约测试、
  应急单进程部署）行为与单进程完全一致，`GateMiddleware` 直接放行不取槽。
- 工作线程闸门 `WORKER`（4 个槽）由 `api/middleware.GateMiddleware` 执行，只在配置了
  Redis 时生效，拒绝时仍是 `503 {"code":"overloaded"}` + `Retry-After: 3`；
  单进程入口 `starfield/serve.py` 沿用 `starfield/server.py` 里的 `worker_slots`。

数据库连接池不在进程内共享；Django 的 `sqlite3` 错误统一翻译成
`503 {"code":"storage"}`，不会漏成 500。

## 运维面板 /tools

一个只读的运维面板，用 Django 模板 + HTMX（局部刷新）+ Alpine（状态），
**不需要 Node 构建**，脚本从仓库自带的 `api/tool_assets/` 提供：

    .venv/bin/python starfield/serve.py --dev --migrate --port 8092   # 本地

生产环境默认关闭（未启用时 `/tools` 与所有子路径都返回 404）：

    STARFIELD_TOOLS=1 STARFIELD_TOOLS_TOKEN=... \
      .venv/bin/python starfield/serve.py --tools ...

生产不这样用。gunicorn 下 Nginx 对 `/tools` 与 `/tools/` 直接 `return 404`，公网拿不到
任何响应体；运维通过 SSH 隧道访问回环上的 gunicorn：

    ssh -N -L 8091:127.0.0.1:8091 star@star.wmmath.xin
    # 然后浏览器打开 http://127.0.0.1:8091/tools?token=...

`/etc/starfield/starfield.env` 里放 `STARFIELD_TOOLS=1` 与 `STARFIELD_TOOLS_TOKEN`。
两条都设了面板才启用；nginx 的 404 是第二道，不替代令牌。

- 面板只读：只跑 `PRAGMA`、`COUNT(*)` 与 `LIMIT` 查询，没有任何写入口。
- HTTPS 模式下除环境变量外还要求令牌：`?token=...` 或 `X-Tools-Token` 头，
  用 `hmac.compare_digest` 比较；没设令牌则整个面板 404。
- 响应带 `Cache-Control: no-store`、`X-Frame-Options: DENY` 与
  `CSP: default-src 'self'; script-src 'self' 'unsafe-inline'; style-src 'unsafe-inline'; img-src 'self' data:; frame-ancestors 'none'`。
- 用户名在页面上打码（`op************`），不显示哈希、Cookie 或节点正文。

## 观测：访问日志与健康探针（阶段 10）

线上出问题时，旧实现只留下用户的一句“打不开”。现在有两层证据：

- **结构化访问日志**（`api/request_log.py`）：每个请求一行 JSON 到 stderr（journald 收走），
  字段固定为 `ts / req / method / path / status / ms`，响应带 `X-Request-Id`（8 位十六进制）。
  5xx 用 ERROR 级，其余 INFO。**查询串、Cookie、正文、异常栈都不进日志**：`request.path`
  天然不含 `?`，所以 `/tools?token=` 的令牌与找回链接都不会漏，这与旧服务注释里的隐私
  约定一致。`STARFIELD_ACCESS_LOG=0` 关闭。筛 5xx：

      journalctl -u starfield-django -o cat | grep '"status":5'

  用户报障时让他提供页面响应头里的 `X-Request-Id`，就能在日志里定位那一次请求。
- **健康探针**（`deploy/uptime_check.sh` + `starfield-uptime.{service,timer}`）：每分钟
  请求一次 `127.0.0.1:8091/api/readyz`（阶段 16 从 `/api/health` 改过来：活着的进程也可能
  满盘或欠迁移，那正是该告警的时刻），要求 HTTP 200 且正文 `{"ok": true}`；`status` 为
  `degraded` 时打印进 journal 但算通过（可选件坏了不该半夜叫醒人）。任何失败都以非零
  退出码写进 journal，并可执行可选钩子，把原因转发到人真的会看的地方：

      # /etc/starfield/starfield.env
      STARFIELD_UPTIME_HOOK='curl -fsS -X POST -d "text=$STARFIELD_UPTIME_MESSAGE" https://example.invalid/hook'

  `STARFIELD_UPTIME_MESSAGE` 里是具体原因（`status 503 database=down,migrations=pending`、
  `request failed: ...`、`health payload ...`）。查看：

      systemctl list-units --state=failed
      journalctl -u starfield-uptime.service -n 20

## 就绪检查、回滚与运维手册（阶段 11）

`GET /api/health` 回答「进程还活着」，`GET /api/readyz` 回答「这台机器现在能不能接流量」。

| 检查 | 通过条件 | 失败判定 |
| --- | --- | --- |
| `database` | 能以 `mode=rw` 打开，且拿得到 `BEGIN IMMEDIATE` 写锁 | 缺失/损坏 → down；锁被别人占 → `busy`（**仍算健康**） |
| `migrations` | 没有未应用的迁移 | 有 → down（第一个写请求就会 500） |
| `disk` | 空闲 ≥ max(512 MiB, 3%) | 低于 → down |
| `uploads` | `files/` 可写，或还没有人上传 | 不可写 → degraded |
| `redis` | `PING` 通，或根本没有配置 | 配了却连不上 → degraded |

200 表示 `ok` / `degraded`，503 表示 `down`。`detail`（库路径、待应用迁移名、空闲字节、
Redis 异常类型）**只给回环请求**：带 `X-Forwarded-For` 的请求（Nginx 一定会加）就算
`REMOTE_ADDR` 是 127.0.0.1 也拿不到，避免把磁盘余量与库路径告诉外面。

写锁是**故意试**的：只读探针在满盘或只读挂载上照样通过，而那正是最该摘流量的时刻；
反过来「锁被别的进程占着」说明有人正在写，不是坏了，所以只报 `busy`、不报 down——
否则负载均衡会把唯一能用的实例摘掉。

- `deploy/RUNBOOK.md`：一页纸。服务地图、一分钟体检（`is-active`、health、readyz 语义、
  `list-timers`、`df`）、症状→处置表（503 overloaded/busy/storage、429、500 配
  `X-Request-Id` grep、502/504、`/tools` 用 SSH 隧道、disk low、migrations pending、
  redis error 降级、scrypt 两个槽）、闸门卡住的清理法（只删 `starfield:gate:*`，别 FLUSHALL）。
- `deploy/rollback_to_legacy.sh`：`--dry-run` 先看；真执行时先 `disable --now starfield-django`
  再 `enable --now starfield-api`（两个单元都绑 8091，不能并存），起来后轮询 `/api/health`。
  它会明确提示**数据库不回退**：旧服务会忽略 `django_migrations` 与 Django 新建的索引。
- `deploy/nginx-static.conf`：静态站以前一条安全响应头都没有。现在有 HSTS、`nosniff`、
  `Referrer-Policy`、`X-Frame-Options: DENY` 与 CSP。`script-src` 必须留 `'unsafe-inline'`
  ——`dist/index.html` 的 importmap 是内联的，且 importmap 不能外链；pdf.js 的 worker 与预览
  走 blob，所以 `worker-src` / `frame-src` 放 `blob:`。SPA 用 `location.hash` 路由，未知路径
  就该真 404，因此是 `try_files $uri $uri/ =404`，不是回退到 index.html。
- `deploy/journald-starfield.conf`：`SystemMaxUse=500M`、保留 30 天。访问日志每请求一行，
  默认 `RateLimitBurst` 在负载下会丢的恰好是解释事故的那几行，所以提到 20000。

## 稳定性加固（阶段 16）

按「并发一高会先坏在哪里」逐条体检后补的一轮。表里左边是担心的症状，右边是现在真正的边界，
以及还剩什么。**没有为了好看而加组件**：新增的只有两张 FTS5 虚表、`capacity.py` 一处推导、
几行脚本守护和一些数值。

| 风险 | 现在的防护 | 本次补充 / 残余 |
| --- | --- | --- |
| 写锁 | WAL + `busy_timeout=5000` + `BEGIN IMMEDIATE`；写入口只有 `STARFIELD_HEAVY_LIMIT` 个并发，取不到槽 5 秒后回 503 `busy` 并给 `Retry-After: 3` | 全库写串行是 SQLite 的天花板，不是缺陷。WAL 按 `wal_autocheckpoint=2000`（约 8 MiB）自动截断，`optimize_database` 再补一次 checkpoint |
| 慢查询 | 星图列表 2 次查询、8 个热点索引、公开列表 `LIMIT 501` | `GET /api/search` 原来对 `nodes.summary_data` 和 `spaces.title,payload` 做 `LIKE '%q%'` 全表扫。`0005_search_indexes` 建 `node_search` / `space_search` 两张 FTS5 虚表（`trigram`，等价于大小写折叠的子串匹配），6 个触发器跟着 insert/update/delete 同步；**少于 3 个字符仍走 LIKE**（trigram 做不到），虚表缺失或 SQLite 不支持时整体退回 LIKE |
| 缓存击穿 | 缓存只是优化：miss 回 SQLite、0.5 秒连接超时、任何异常当未命中、Redis 挂了闸门降级为进程内槽位 | 过期时间改为**向下抖动**（最多 `ttl/5`），同一批写入不会在同一秒集体失效；墓碑 TTL 仍严格大于会话 TTL。没做 singleflight：同 key 并发 miss 会各查一次库，但那是一次主键查询 |
| 磁盘写满 | journald 500 MiB / 保底 1 GiB；上传预留 1 GiB（`507 disk_full`）；`readyz` 余量不足转 503；Nginx 下载不落临时文件 | 备份写前先查空间（`STARFIELD_BACKUP_MIN_FREE_MB`+2×库）并有体积预算（`STARFIELD_BACKUP_MAX_MB`，按最旧整组删）；`uptime` 改探 `/api/readyz`，磁盘掉到阈值会真的告警 |
| 同步阻塞 | 没有发邮件、没有外部 HTTP 调用；请求体读取 15 秒超时；scrypt 只在 `STARFIELD_AUTH_LIMIT` 个并发里跑 | 不需要队列。真要做异步任务（邮件、缩略图）就另起进程读表，不要塞进 web 线程 |
| 进程耗尽 | 四档 `limit_req` + `limit_conn`、爬虫 UA 压到 1r/s、gunicorn `timeout=30`、`max_requests=2000` | 全站并发闸门原来写死 4，而 gunicorn 有 workers×threads=16 个线程位 → 第 5 个请求就被拒。现在槽数由 `starfield/capacity.py` 推导；`/api/health` 与 `/api/readyz` **不排队**，过载时探针不会跟着报错 |
| 内存泄漏 | `max_requests=2000`（±200 抖动）定期回收 worker、`MemoryMax=50%` | 加 `MemoryHigh=40%`：软上限让内核先回收，而不是让 OOM killer 挑中持有监听 socket 的 master。没有 RSS 曲线告警，`MemoryHigh` 就是那条线 |
| 带宽打满 | 单文件 50 MiB、账号 500 MiB、`limit_rate 8m` | `/api/files/` 单独 `limit_conn 4` + `limit_rate 2m`：原来 8m × 通用 20 并发 ≈ 160 MB/s 单个客户端，能把上行打满 |
| 请求泛滥 | 保存/上传/删除时按钮 `busy` 禁用；搜索框 400 ms 防抖；503/429 退避重试 | 重试**加抖动**、最多 2 次、只对幂等方法（`GET/HEAD/PUT/DELETE`）：原来固定 3 次且无抖动，过载时每个客户端把负载放大到 3 倍 |

容量相关的三个变量（`STARFIELD_WORKER_LIMIT` / `STARFIELD_HEAVY_LIMIT` / `STARFIELD_AUTH_LIMIT`）
见「部署 → 3. 容量」；搜索索引的行为与「少于 3 个字符退回 LIKE」由 `tests/test_search_fts.py`
守，容量推导由 `tests/test_capacity.py` 守。

## 前端边界：`dist/` SPA 与 `/tools` 面板

仓库里有两个前端，是**并列的两套渲染**，不是一个没融进另一个：

| | 产品前端 `dist/` | 运维面板 `/tools` |
| --- | --- | --- |
| 形态 | 手写 ES module + three.js 的三维星图 SPA | Django 模板 + HTMX 2.0.4 + Alpine 3.17.5 |
| 构建 | 无构建，浏览器直接加载 | 无构建，服务端渲染 |
| 数据 | `fetch('/api/...')` + JSON | 服务端查库渲染 HTML 片段，HTMX 局部替换 |
| 谁在管 | Nginx 直接发 `/var/www/starfield` 的静态文件 | gunicorn；Nginx 对公网 `/tools` 返回 404 |
| 为什么不用 HTMX | 星空是 canvas/WebGL，HTMX 换不了画布与镜头 | 面板就是表格和数字，服务端渲染最省 |

所以“框架外还有东西”指的就是 `dist/` 这层 SPA：它一直在仓库里、是产品的全部交互，
Django 只提供 `/api`。把 SPA 改成 Django 模板会丢掉离线可用、免构建与 three.js 的实时
交互，因此保持分离；两者共用同一份 `/api` 契约与 Cookie/CSRF 规则。

### 俯冲动画（进入 / 离开星系）

进入星系时镜头不再一帧硬切：`dist/view-state.js` 里的纯函数算出时间轴，
`dist/scene.js` 的 `transition()` 在既有 RAF 里分两段执行——

- 俯冲 760 ms（`easeInOutCubic`，两端都缓）：`approach = 目标星位置 − 相机位置` 归一化后就是
  这条视线，镜头沿它冲到目标星**近侧** 15（`DIVE_DISTANCE`）处，FOV 43°→40°，径向光晕升
  到 0.42。早期版本用的是「世界中心→相机」当方向，相机于是绕到星的另一侧，观感像平移到
  星上；后来停在 6.5、34°、0.55 又太刺眼：光晕贴片宽 4.2–6.3 单位，而 6.5 处 34° 视场只有
  约 4 单位高，加法混合的光晕铺满整屏，最后几帧就是一片白。停 15、40° 视场高约 10.9 单位，
  光晕占 38%–58% 高度；
- 在遮罩最亮的那一帧替换场景（`setNodes` + `setFilter` 仍是同步的，但已经看不见）；
- 缓出 900 ms（`easeInOutCubic`）**到这颗星系自己的取景位**，而不是世界总览：`frameSystem()`
  按星座半径算出「整片星系恰好入画」的距离（外圈星不裁切），`panelBias()` 再把系统中心
  推到侧栏让出后的可视区中心——桌面 `enterMap` 传 `frame:{panel:338}`，手机传 0；
  起点不再另算：有俯冲时就用俯冲终点（15，和新组同一坐标空间），镜头接着往下落再拉开，
  所以换场景那一帧没有尺度跳变；只有路线直开（没有起点坐标）时才取 `落点×1.06` 起步；
- 落地时 `settleFrame()` 把相机、目标点与 content 一起平移回原点（刚体变换，不跳帧）；
- 没有起点坐标时只闪一段 260 ms 的遮罩；`prefers-reduced-motion: reduce` 时整段跳过
  （CSS 也隐藏遮罩）。

标签阈值也跟着系统尺寸走：`updateLabels()` 用 `labelReach = max(78, framed × 1.15)`，
所以大星系入场后星名照样可读；`focusNode()` 在星系内最多拉近到 43/48（不再一律 43）。
星名原来会「一卡一卡」：`translate3d` 的值取整到整像素，星系慢转时每帧跳一格；同时越界与
遮挡判定每帧硬切换，边界上的名字反复闪现。现在位置写到 0.01px（`subpixel()`），并给可见性
加了迟滞——已显示的要更窄的遮挡才算被压掉（`slack = -6`、`reach + 8`），未显示的要更大空隙
才出现（`slack = +6`），`opacity` 过渡 0.22 s。
`frameSystem` 顺带修了 `systemFraming()` 的旧 bug：它把 `fill` 乘进了距离（应为除），
外圈星会超出画框约 8%。

没有引入 GSAP 或 canvas 覆盖层：前者要多 vendored 70 KB、且会引入第二个时间源；后者只能
做装饰层，驱动不了同样的场景替换。`tests/view-state.test.mjs`（缓动端点、换场景帧、遮罩
单调性、`panelBias`/`frameSystem` 的取景与裁切）、`tests/dive.test.mjs`（transition 的
方向、落点、刚体归零、标签阈值与 app.js 的接线）对这些有断言。

### 手机端：星系页是「单行头部 + 底部 sheet」

≤700px 时 3D 星图必须是主体，所以星系页换了布局（`dist/space-ui.css` 末尾与
`dist/panels.css` 的断点）：

- 头部压成一行：`flex-wrap:nowrap`、`min-height:0`、面包屑 `order:2` 且省略中间的层级
  节点（只留末尾当前空间），按钮最小 44×44；
- 当前星系信息卡从「左上浮动 300px 卡片」改成**贴底 sheet**：`top:auto;bottom:0`、
  圆角只在顶部、最大高 62dvh、顶部有抓手、`overscroll-behavior:contain`；
- 收起态（手机默认收起，靠 `panels.js` 的 `bindLeft`）是一只贴底胶囊按钮，星图完全
  露出；展开用同一枚按钮，`aria-expanded` 同步；
- 触控目标：空间 chip 54px、主按钮 48px、其余按钮 44px；手势提示按 `(hover: none)`
  切换成「单指拖动旋转 · 双指缩放 · 点星进入」。

沙箱里起不了无头浏览器，这部分只有 `tests/mobile.test.mjs` 的样式/结构断言，**没有真机
截图验证**；改完请在手机上过一遍再合并。

## 部署（阶段 5）

生产是 `Nginx → gunicorn(127.0.0.1:8091) → Django WSGI → SQLite`。安装与切换分成两步，
因为安装会改系统（用户、目录、单元、Nginx 片段），切换会碰数据库与端口。

### 1. 安装

    # 在发布目录（含 manage.py 的检出）里执行
    sudo deploy/install_django.sh --with-redis
    # 想过限就自动封 IP，再加一个开关（见 2d）
    sudo deploy/install_django.sh --with-redis --with-fail2ban
    # 不想装 Redis 也可以：并发闸门会退化为每个 worker 独立计数
    sudo deploy/install_django.sh

脚本做的事（都可重复执行）：建 `starfield` 系统用户；建 `/var/lib/starfield`、
`/var/backups/starfield`；建 `/opt/starfield/venv` 并 `pip install -r requirements.txt`；
写 `/etc/starfield/starfield.env`（0600）；`--with-redis` 时装 `redis-server` 并生成
独立实例的配置 `/etc/redis/starfield.conf`（`127.0.0.1:6380`、随机 `requirepass`、
`maxmemory-policy noeviction`、不落盘）与单元 `redis-starfield.service`；把 7 个
unit/timer 装进 `/etc/systemd/system` 并启用三个 timer；把六个 Nginx 片段复制到
`/etc/nginx/snippets/`，把 `journald-starfield.conf` 放进
`/etc/systemd/journald.conf.d/`（日志上限），把体检脚本装到
`/usr/local/sbin/starfield-nginx-doctor` 并当场跑一次（有告警不中断安装）；
`--with-fail2ban` 时再装 fail2ban 与两个 jail；**不修改** `nginx.conf`，
最后打印需要手工 include 的五条与手工步骤。

### 2. Nginx

`limits.conf` 放 `http{}`（也可直接放 `conf.d/`），`starfield-api.conf` 放
`star.wmmath.xin` 的 `server{}`：

    include /etc/nginx/snippets/starfield-limits.conf;       # http{}
    include /etc/nginx/snippets/starfield-proxy.conf;        # server{}
    include /etc/nginx/snippets/starfield-api.conf;          # server{}
    include /etc/nginx/snippets/starfield-static.conf;       # server{}
    include /etc/nginx/snippets/starfield-tls.conf;          # server{}，可选
    nginx -t && systemctl reload nginx

如果那个 `server{}` 里已经有 `location /`（默认站点常见），先删掉它：一个 server 里
两个 `location /` 是配置错误，`nginx -t` 会直接失败。

片段分工：`starfield-api.conf` 按路径分档限流，并在 Django 之前挡住洪峰（细节见
下面 2c）；`proxy_pass` 与 `X-Forwarded-For` 等转发头集中在
`starfield-api-upstream.conf`，五个 location 都 include 同一份，改端口只改一处；
`/tools` 整体 404。`starfield-static.conf` 管 `/var/www/starfield` 的静态站：
`Cache-Control: no-cache`（无内容哈希，靠 ETag 走 304）加上 HSTS / `nosniff` /
`Referrer-Policy` / `X-Frame-Options` / CSP，同时负责扫描器拦截与 `robots.txt`。
`starfield-tls.conf` 是可选的一段 TLS 参数（TLSv1.2+、shared 会话缓存、
`ssl_session_tickets off;`），不含证书路径。

### 2b. nginx 的版本与已知漏洞

nginx 的二进制来自发行版，仓库锁不住它，所以「打完补丁没有」必须到机器上回答：

    sudo starfield-nginx-doctor              # 0 正常 / 1 需人工确认 / 2 必须处理
    sudo starfield-nginx-doctor --strict     # 审计口径：版本低于上游修复线即失败
    sudo starfield-nginx-doctor --patched    # 发行版已 backport（DSA/USN）

2026-10 那批公告的修复线是 **1.30.6 stable / 1.31.7 mainline**（两条线不能只比大小：
1.31.0–1.31.6 比 1.30.6 新，却仍未修复）。五个 CVE 里四个的触发条件（alias+rewrite、
njs、`aio on`、HTTP/3）我们的配置本来就不满足，只有 **CVE-2026-97629**（会话票据伪造，
可绕过 `ssl_verify_client` 的客户端证书校验）取决于你自己 `server{}` 的写法 —— 这就是
`starfield-tls.conf` 里那行 `ssl_session_tickets off;` 的来由：关掉票据后复用走 shared
缓存，只损失一点 TLS 1.3 会话复用，功能不受影响。处置、升级与回滚步骤见
`deploy/RUNBOOK.md` 第 7 节。


### 2c. 抗滥用：分档限流、扫描器与 robots

一道 30r/s 的限流对静态资源和登录接口是同一把尺子，可它们的成本差两个数量级。
所以 `starfield-limits.conf` 声明了四个 zone，按路径分别套：

| 路径 | zone | 速率 / burst | 为什么是这个数 |
| --- | --- | --- | --- |
| `/api/auth/` | `starfield_auth` | 3r/s，burst 10 | 每次注册/登录都要跑一遍 scrypt（N=32768），一个 IP 再多也没意义 |
| `/api/search`、`/api/gallery` | `starfield_expensive` | 5r/s，burst 30 | 搜索走递归 CTE + `LIKE`，作品流要截断预览，都是读放大最重的两个端点 |
| `/api/`（其余） | `starfield_api` | 30r/s，burst 120 | 正常页面一个来回十几个请求，留足余量 |
| 静态资源 | `starfield_static` | 100r/s，burst 300 | 首屏要拉 vendor 里的 three.js 与 pdf.js，压太低等于打不开 |
| 已知爬虫 UA | `starfield_crawler` | 1r/s，burst 5 | 见下 |

**爬虫只降速、不封禁，也不误伤浏览器**：`$http_user_agent` 先经一段 `map` 归一成
`""` 或 `1`，再过第二段 `map` 变成 `""` 或 `$binary_remote_addr`；键为空串时 nginx
根本不记这笔账，所以普通 UA 完全不受这条规则影响。命中 `bot`/`spider`/`crawl`/
`scrapy`/`python-requests`/`go-http-client`/`okhttp`/`headless` 的请求才按 IP 1r/s。
这是选择「允许收录」而不是「全站禁止」的配套：既然公开内容欢迎被索引，就用低速档
让它爬得下去又不吃掉应用配额。

**超限回 429，不再回 503**：503 会被读成后端挂了，前端 `spaces.js` 原来只对 503 退避，
现在 503 与 429 都退避、并且尊重 `Retry-After`（封顶 5 秒）；nginx 侧由
`starfield-proxy.conf` 的 `limit_req_status 429` / `limit_conn_status 429` 统一给出。

**慢速请求**：`client_header_timeout 10s`、`client_body_timeout 15s`、`send_timeout 15s`、
`keepalive_timeout 20s`、`keepalive_requests 200`、`reset_timedout_connection on`，
再加 `client_header_buffer_size 4k` 与 `large_client_header_buffers 4 8k`。
慢速攻击靠的就是默认的 60s 超时和超长 header，这几条把每个连接的成本压到很低。

**扫描器与敏感路径**：`starfield-static.conf` 里三条正则把点文件（但放行
`/.well-known/`）、`.php/.env/.sql/.bak/.log/.yml` 之类后缀、以及 `wp-admin`、
`wp-login`、`phpmyadmin`、`server-status`、`actuator`、`manager/html` 直接 404，
方法不在 `GET|HEAD|POST|PUT|DELETE|OPTIONS` 里的一律 405。注意这些正则**故意不碰**
`/vendor/`：那个目录不是第三方库的备份，而是 three.js 与 pdf.js 的实际资源路径，
封掉它整个应用就打不开了（`tests/test_deploy_unit.py` 里有专门一行断言守着）。
正则只写在 static 片段里也安全：`location ^~ /api/` 是前缀匹配且带 `^~`，
优先级高于正则，API 不会被这些规则抢走。

**robots.txt**：策略是「公开内容允许收录，接口与个人数据不收录」。`/robots.txt` 用
`return 200` 直接下发一段文本（不落文件），`Disallow` 覆盖 `/api/auth/`、
`/api/spaces/`、`/api/uploads/`、`/api/files/`、`/api/me/`、`/api/session`、
`/api/readyz`、`/api/search` 与 `/tools`；星图与作品流这类公开页面保持 `Allow: /`。

**体检**：`starfield-nginx-doctor` 会核对四档 zone 是否齐全、`limit_req_status 429`、
`client_header_timeout`、`/robots.txt` 的 location 与 `wp-admin` 拦截，缺任何一项都
给 WARN（不影响安装，但会出现在安装输出的末尾）。
### 2d. 应用层配额与自动封禁

nginx 的四档 zone 是「每秒」粒度，对搜索和作品流这种读放大重的端点还不够：
一个爬虫完全可以在 burst 30 里把递归 CTE 打满。所以这两个端点在应用层另有一层
「每分钟」配额，**只在 Redis 可用时生效**：

| 端点 | 配额 | 键 |
| --- | --- | --- |
| `GET /api/search` | 40 次 / 分钟 / IP | `starfield:rl:<sha256("search:ip:" + ip)>` |
| `GET /api/gallery` | 120 次 / 分钟 / IP | `starfield:rl:<sha256("gallery:ip:" + ip)>` |

为什么不在 Redis 故障时退回 SQLite：`rate_limits` 表在「每个读取请求都写一行」的场景下
会造成写放大，读写都挤在同一个 SQLite 上，等于把读攻击变成写攻击。拿不到 Redis 就
不计数，把这一层交给 nginx 的 `starfield_expensive` zone（它不依赖 Redis）。
写端点（注册/登录/改密/保存）仍然保留原来的 SQLite 回退，因为它们本来就要写库。

**自动封禁**（可选，`--with-fail2ban`）读的是 nginx access log，所以边缘直接 429 的
请求也能被算进去：

| jail | 触发 | 阈值 | 封禁 |
| --- | --- | --- | --- |
| `starfield-ratelimit` | access log 里状态 429 | 10 分钟内 20 次 | 30 分钟 |
| `starfield-auth` | `POST /api/auth/{login,password,register}` 返回 401 | 10 分钟内 5 次 | 4 小时 |

`action` 只作用于 `http,https` 端口，所以封禁不可能把人挡在 SSH 外面；`ignoreip` 默认
放过回环。403（Origin / CSRF）故意不匹配：一个陈旧标签页就能产生几条，封它是自伤。
手工解封与临时调 zone 的步骤写在 `deploy/RUNBOOK.md` 第 9 节「被打的时候」。

**Cloudflare**：`deploy/nginx-realip.conf` 是现成的 `set_real_ip_from` + `real_ip_header
CF-Connecting-IP` 片段，包含官方 15 个 v4 / 7 个 v6 网段。它**没有**被安装脚本安装、
也没有被任何片段 include —— 域名还没走 CDN 时 include 它只会让 nginx 信任一批用不到的
网段。启用步骤写在文件头。
### 2e. 运行时版本基线（阶段 15）

nginx 之外的语言运行时也会出洞，而且补丁节奏与发行版不同步。仓库里只有一份基线表：
`deploy/runtime-baselines.tsv`，六列（产品 / 主版本分支 / 最低已知良好补丁号 / CVE / 说明 /
**用途**），数据来自各上游安全页与披露（Python、Django、PHP、Node、Go、Tomcat、RustSec、
Check Point 的 LiteLLM 公告），采集日期写在文件头。

第六列 `role` 回答「这个运行时和本项目到底有没有关系」，取值三种：

- `used` —— 生产栈真的在跑（Python + Django + gunicorn + redis + SQLite，边缘 nginx）；
- `dev` —— 只有开发/CI 用（pip、node：`dist/` 是无构建的浏览器 ES module，
  生产不需要 node，但 `tests/*.mjs` 在 CI 里跑，所以它的补丁仍然要跟）；
- `unused` —— 本项目不用（php、tomcat、java、go、rustup、cargo、dotnet、litellm）。
  装了只显示版本并标 `NOTE`，**从不参与退出码** —— 机器上恰好有别人的 PHP 8.1
  不是本项目的缺陷，但运维仍然有权知道这台机器上跑着什么。

| 产品 | 分支 | 最低版本 | 用途 | 备注 |
| --- | --- | --- | --- | --- |
| python | 3.10–3.15 | 3.10.22 / 3.11.17 / 3.12.15 / 3.13.17 / 3.14.9 / 3.15.1 | 使用 | 含 `tarfile`/`zipfile` 与 ipaddress 相关 CVE |
| django | 5.2 / 6.0 / 6.1 | 5.2.18 / 6.0.9 / 6.1.2 | 使用 | 我们锁在 5.2 LTS |
| nginx | 1.30 / 1.31 | 1.30.6 / 1.31.7 | 使用（边缘） | 配置细节见 2b，由 `starfield-nginx-doctor` 负责 |
| pip | any | 26.2.2 | 开发/CI | 只影响安装期信任根（eMudhra CA），生产不跑 pip |
| node | 22 / 24 / 26 | 22.23.4 / 24.22.1 / 26.12.1 | 开发/CI | 含 inspector 与权限模型 CVE；生产不需要 node |
| php | 8.2–8.5 | 8.2.35 / 8.3.36 / 8.4.27 / 8.5.12 | 未使用 | 两个未授权 RCE，官方口径是「只能升级」 |
| tomcat | 9.0 / 10.1 / 11.0 | 9.0.123 / 10.1.61 / 11.0.27 | 未使用 | AJP/HTTP2 串线、JNDIRealm 认证绕过 |
| go | 1.26 / 1.27 | 1.26.9 / 1.27.2 | 未使用 | `net/http` Trailer 注入与 Range CPU 耗尽 |
| rustup / cargo | any | 1.29.2 / manual | 未使用 | rustup 只影响信任根；crate 漏洞按 RustSec 自评 |
| java / dotnet | any | manual | 未使用 | 没有单一补丁号，按表里 CVE 自查 |
| litellm | any | 1.83.10 | 未使用 | `/config/update` 缺授权、`user_config` SSRF |

体检（只读，不装软件、不改配置、不重启）：

```bash
sudo starfield-runtime-doctor              # 0 = 通过, 1 = 需人工确认, 2 = 有必须处理的项
sudo starfield-runtime-doctor --json       # 结构化输出，交给监控/工单
sudo starfield-runtime-doctor --patched    # 只判到没到基线，不再逐条列 CVE
sudo starfield-runtime-doctor --strict     # 审计口径：低于基线即失败
```

退出码的取舍：**只有 FAIL 是 2**。`python` 是必需项（读不到版本给 WARN），未安装记 SKIP。
`unused` 的运行时（含 Java / .NET / Cargo 这种 manual 基线）一律记 NOTE，`--strict` 下也不会
变成失败；`used` 与 `dev` 才按版本判定。因此 `0` 的含义是「没有任何必修项」，不是「所有产品
都合规」。报告开头会分三行列出「本项目使用 / 开发·CI 工具 / 未使用」，看一眼就知道该关心谁。
nginx 那一行会调用 `starfield-nginx-doctor`，两个脚本不需要分别看。

基线表过期时的更新方式：改 tsv 与文件头日期，跑 `python -m unittest tests.test_runtime_doctor`；
格式坏了（列数不对、重复的产品+分支、role 不是 used/dev/unused）会当场报错。CI 里除单测外还会在干净的 runner 上真跑一次
`deploy/runtime-doctor.py --json`，断言 Python 被识别出来。

### 3. 容量

`starfield/gunicorn_conf.py` 从机器推导，也能用环境变量钉死：

| 变量 | 默认 | 说明 |
| --- | --- | --- |
| `STARFIELD_WORKERS` | CPU 数，夹在 2..4 | 进程数；SQLite 写串行，多于 4 收益很小 |
| `STARFIELD_THREADS` | 4 | 每进程线程数（`gthread`）：登录等 scrypt、上传等 socket |
| `STARFIELD_WORKER_LIMIT` | `max(4, workers×threads)` | 全站并发闸门（Redis 租约）。**低于线程总数就会把本该能服务的请求拒成 503**：单进程时代这里是 4，在 4×4 的 gunicorn 下等于白白丢掉 12 个线程位 |
| `STARFIELD_HEAVY_LIMIT` | `2` | 重请求闸门：`PUT /api/me/node`、`GET /api/session`、登录、改密、`spaces/` 与 `uploads/` 前缀、`GET /api/nodes/<id>`；取不到槽 5 秒后 503 `busy` |
| `STARFIELD_AUTH_LIMIT` | `2` | 登录/注册/改密的 scrypt 并发（约 100–200 ms/次，CPU 密集） |
| `STARFIELD_PORT` / `STARFIELD_BIND` | `8091` / `127.0.0.1` | 只绑回环，公网由 Nginx 进 |
| `STARFIELD_LOG_LEVEL` | `info` | 访问日志走 journald |

五处推导集中在 `starfield/capacity.py`，`gunicorn_conf.py` 与 `starfield/gate.py` 都读它，
所以「进程模型」和「闸门槽数」不会再各说各话。

单元里 `MemoryMax=50%`（按物理内存），因为服务器规格还没定；`MemoryHigh=40%` 是软上限，
让内核先回收而不是让 OOM killer 挑中持有监听 socket 的 master；`max_requests=2000`
（±200 抖动）让 worker 定期回收，慢泄漏不会无限增长。

### 4. 备份与维护

两个 timer 由安装脚本启用：

- `starfield-backup.timer`（每日，`RandomizedDelaySec=1h`，`Persistent=true`）：
  `deploy/backup.sh` 用 `sqlite3` 的在线备份 API 拷库（服务不停机、不会拿到半个 WAL），
  备份文件 `0600`；`files/` 用硬链接快照（上传完成后不再改写，几乎不占空间）；
  保留 7 份，旧的自动删。写之前先看空间：`STARFIELD_BACKUP_MIN_FREE_MB`（默认 512）
  之外还要预留 2×库大小的余量，不够就立刻失败并说清差多少——满盘时写备份只会把库一起拖坏。
  另外有体积预算 `STARFIELD_BACKUP_MAX_MB`（默认 4096，`0` = 不设上限）：超过就按最旧的
  **整组**删（库副本 + manifest + 那次的上传快照），最新一组永远保留。
  快照的新旧顺序由脚本里的 `sorted_names`（Python 读 mtime）算，不依赖 `ls -t`：某些精简或
  中间层 coreutils 会忽略 `-t`（本机开发环境里就是这样），那样 `prune` 会把刚写完的那份当成
  最旧的删掉。
- `starfield-maintain.timer`（每周）：`manage.py optimize_database`（WAL checkpoint +
  PRAGMA optimize），不跑 `VACUUM`（它要等量空闲空间并长时间占写锁）。

每份备份旁边还会写一份 `starfield-<时间戳>.manifest`：库副本的 sha256、上传快照的
文件数与总字节。`deploy/backup.sh --verify` 会取最新一份 manifest，重新算哈希并跑
`PRAGMA integrity_check`——这是一次真实的恢复演练，建议每周手工跑一次：

    sudo -u starfield /opt/starfield/current/deploy/backup.sh --verify

**异地副本**：把 `STARFIELD_BACKUP_REMOTE` 写进 env 文件，备份结束时自动推送同一份库、
manifest 与上传快照：

- 不含冒号 = 一个目录（`cp -a`，适合挂载的 NFS/USB 盘；测试里验证的就是这条路径）；
- 含冒号 = `rclone` 远端（`rclone copy --checksum`），没有 rclone 时退回 `rsync -a`；两者都没装
  就直接失败（不会假装复制成功）——单字母加冒号（`C:`）按本机路径处理，那是 Windows 盘符；
- 经验法则：备份与库同机等于没有副本。脚本只清理本地保留份数，远端保留交给对象存储的
  生命周期规则或 rclone 自己的策略。

手工验证：

    systemctl list-timers 'starfield-*'
    sudo systemctl start starfield-backup.service && ls -l /var/backups/starfield
    sudo -u starfield /opt/starfield/current/deploy/backup.sh --verify

### 5. 切换与回滚

单元文件端口与旧单元相同（`127.0.0.1:8091`），所以 Nginx 片段不需要为了切换改动。
`deploy/switch_to_django.sh` 把“备份 → 校验 → 接管 → 切换 → 探活 → 失败自动回滚”一次做完：

    sudo STARFIELD_VENV=/opt/starfield/venv bash deploy/switch_to_django.sh
    curl -fsS http://127.0.0.1:8091/api/health

脚本会：新建 `/opt/starfield/releases/<时间戳>` 发布目录并拷入 `manage.py`、
`requirements.txt`、`starfield/`、`api/`、`templates/`、`deploy/`（timer 从发布目录执行
`backup.sh`，所以必须一起拷）；备份数据库（`sqlite3 .backup`）、
`files/`、当前发布链接与两个单元文件；停掉并禁用 `starfield-api`；安装新单元（必要时把
`/opt/starfield/venv` 改写成 `STARFIELD_VENV`）；先 `verify_legacy_schema` 再
`migrate --fake-initial`；启动 `starfield-django` 并轮询 `/api/health`。任一步失败都会
删掉新单元、恢复发布链接并重新启用旧单元；数据库不回退，因为迁移只新增
`django_migrations` 表与索引，旧服务会忽略它们。

手工执行时等价的顺序见上一节的 `verify_legacy_schema` + `migrate --fake-initial`，
再加装单元；注意旧 `deploy/install.sh` 生成的 `/opt/starfield/current` 只含 `backend/`，
发布目录里必须同时有 `manage.py`、`starfield/`、`api/`、`templates/`。

### 6. 上机自检（`deploy/verify_deployment.sh`）

切换完成后跑一次只读体检。它**不改系统、不重启服务、不联网**，逐项打 `PASS` / `WARN` / `FAIL`，
只有出现 `FAIL` 才 `exit 1`：

```console
$ sudo deploy/verify_deployment.sh
$ STARFIELD_PORT=8091 STARFIELD_SITE=star.wmmath.xin sudo -u starfield deploy/verify_deployment.sh
$ sudo STARFIELD_PREFIX=/opt/starfield deploy/verify_deployment.sh   # 非默认布局时
```

| 检查 | 判级 | 说明 |
| --- | --- | --- |
| `systemctl is-active starfield-django` | FAIL | 服务没在跑，后面几项都无从谈起 |
| `systemctl is-active redis-starfield` | WARN | `--with-redis` 是可选的，没装时闸门退化为进程内计数 |
| `starfield-backup.timer` / `starfield-maintain.timer` is-enabled | FAIL | 没启用等于没有备份 |
| `GET /api/health` 里 `"ok":true` | FAIL | 进程活着但自检没过 |
| `GET /api/readyz` 200 / 503 | WARN（503） | 503 会打印 `detail`（哪一项 down），停机窗口里刷到 503 不算部署失败 |
| `manage.py showmigrations --plan` 有未应用 | FAIL | 第一个写请求就会 500，先 `migrate` |
| `nginx -t`、片段 include、`/tools` 404、`limit_req_zone` | FAIL | 少一条边缘限流就是裸奔 |
| 回环 `curl --resolve` 实测 `/tools` | FAIL | 只有配置写对不够，得真的 404 |
| 备份最新一份年龄 > 26 小时 / 不存在 | WARN / FAIL | 备份到点没跑，先看 `starfield-backup.service` 日志 |
| `backup.sh --verify` | FAIL | 哈希或 `integrity_check` 不过，这份备份不可用 |
| journald 上限片段 | WARN | 没装就是默认无限增长 |

它和 `deploy/RUNBOOK.md` 第 14 节是一对：脚本回答「现在哪里不对」，手册回答「接下来怎么做」、
并给出了从最新备份恢复到一个临时目录再 `sqlite3` 打开核对的完整演练步骤。

## 回滚

    sudo systemctl disable --now starfield-django
    sudo systemctl enable --now starfield-api

回滚后 timer 仍在跑：它只读数据库、只写备份目录，旧服务读同一个库，互不冲突。若要连
维护也交回旧服务，执行 `systemctl disable --now starfield-backup.timer
starfield-maintain.timer`。

两个单元写同一个数据库目录，**不要同时启动**。`django_migrations` 表对旧服务是
无影响的额外表；旧服务不会读写它，因此回滚不需要还原数据库。

## 测试

三套测试同源：同一份契约用例分别驱动旧实现与 Django 实现。

- `tests/test_django_scaffold.py`：健康探针、migration 与旧库表结构逐列一致；
  `AdoptionTests` 覆盖 `--fake-initial` 接管含数据的旧库、`0002` 补建被删掉的索引、
  `starfield.serve.applied()` 对未迁移库返回 `False`。
- `tests/test_accounts_django.py`：**影子套件**，继承 `tests/test_accounts.py`、
  `tests/test_space_http.py`、`tests/test_deletion_http.py` 的全部契约用例，只把
  服务器工厂换成 `starfield/testing.py`（wsgiref 承载 Django WSGI，真 HTTP）。
- `tests/test_django_hardening.py`：并发闸门（503 overloaded / 503 busy）、DB 错误翻译成
  503 storage、公开列表不传 viewer、`Content-Length` 只收 ASCII 数字、读超时 408。
  契约套件本身也覆盖了静态预览的头部/长度、尾斜杠 404 与删除墓碑的 revision 不回退。
- `tests/test_tools.py`：面板默认 404、模板渲染、打码、搜索过滤、静态脚本白名单。
- `tests/test_verify_schema.py`：校验命令接受健康旧库，并对丢索引、丢列的库报错；
  性能索引缺失只给警告。
- `tests/test_db_tuning.py`：`0003` 的 8 个索引与 7 条 PRAGMA 生效、星图列表只发 2 次
  查询且私有 root 隐藏 children、限流 upsert 与过期重置、维护命令、校验命令的分级警告。
- `tests/test_secret_key.py`：SECRET_KEY 的取值顺序（环境变量 → 指定文件 → `var/`
  下生成 0600 文件）、只读目录退回进程内随机值、源码里不再有公开默认常量。
- `tests/test_deploy_unit.py`：单元、gunicorn 配置、切换/回滚脚本、安装脚本、备份/维护
  timer、Redis 实例与六个 Nginx 片段的静态断言（端口 8091、`gthread`、`MemoryMax=50%`、
  `MemoryHigh=40%`、`uptime` 探 `/api/readyz`、`/api/files/` 的 `limit_conn 4` 与 `limit_rate 2m`、
  `/tools` 两条 `return 404`、`test -x gunicorn`、`verify` 早于 `migrate`、两个 timer 的
  `Persistent=true`），运维手册必须覆盖的症状清单（含 nginx 补丁一节）、静态站的
  HSTS/CSP/无 `proxy_pass`、journald 的容量与速率上限、安装脚本会装全部片段、TLS 片段、
  体检脚本与 journald 配置，外加 `bash -n` 语法检查。抗滥用部分逐条断言：四档 zone 的
  速率、六条慢速超时、两段 UA `map`、`search`/`gallery`/`auth`/`files` 四个 location 各
  挂自己的 zone、`include starfield-api-upstream.conf` 恰好 5 处、429 而非 503、下载限速
  与 `proxy_max_temp_file_size 0`、扫描器正则存在且带 `return 404` 的 location 行里没有
  `/vendor`、`robots.txt` 的 `Disallow` 清单、静态站 `open_file_cache`/`sendfile`；
  fail2ban 两个 filter 的 429 / 401 正则（403 不匹配）、jail 的阈值与 `port="http,https"`、
  安装脚本的 `--with-fail2ban` 分支、`nginx-realip.conf` 存在但没有任何片段自动 include 它。  体检脚本本身在 CI 上用假 `nginx` 跑行为用例：未打补丁的版本要求补丁、打补丁的机器
  全 PASS、`--strict` 直接失败、mTLS + 默认票据判为失败、缺抗滥用片段时给 WARN、
  没装 nginx 时 SKIP 并退出 0。
- `tests/retry.test.mjs`：前端退避语义——429 的 `Retry-After` 被读进 `AccountError.retryAfter`、
  缺头时为 0、`spaces.js` 的 `api()` 对 503 与 429 都重试且等待上限 5 秒。
- `tests/test_abuse_limits.py`：读端点配额（`fakeredis` 进程内）：搜索按 IP 计数、
  第 41 次 429 且拒绝前不自增、`Retry-After` 落在 1..60、gallery 有独立且更高的桶、
  `X-Real-IP` 分桶、Redis 不可用时 45 次搜索全 200 且 `rate_limits` 表 0 行（不把读
  攻击变成写攻击）、Redis 故障时端点仍可用。
- `tests/test_readyz.py`：健康时 200 且带 `detail`；带 `X-Forwarded-For` 时不给 `detail`；
  未应用迁移、磁盘不足、库文件缺失 → 503 `down`；另一个连接持有写锁 → `busy` 但仍 200；
  Redis 连不上、上传目录不可写 → `degraded`；`/api/health` 不跟着变重；`/api/readyz/` 是 404。
- `tests/test_gate.py`：Redis 闸门的租约语义（槽位在 worker 间共享、超时轮询、租约过期、
  Redis 不可用时降级为进程内闸门而不是 503 / 500，恢复后自动回到 Redis），
  以及无 Redis 时的进程内退回。
- `tests/test_startup.py`：`assert_ready()` 对未迁移库/缺后续迁移的库拒绝启动、对已迁移库
  放行；`configure_site()` 读 `STARFIELD_ORIGIN` / `STARFIELD_INSECURE`。
- `tests/test_capacity.py`：容量的单一来源——`workers/threads` 的默认值与夹取、工作槽默认
  `max(4, workers×threads)`、重槽默认 2、三个 `STARFIELD_*_LIMIT` 环境变量覆盖生效、非法值
  回退默认，以及 `gate.HEAVY.limit` 与 `capacity.heavy_slots()` 恒等（进程模型与闸门不会脱节）。
- `tests/test_cache_limits.py`：用进程内 Redis 替身跑会话/星图缓存的命中、墓碑遮罩、
  代际失效、故障退回，以及限流的允许/拒绝/窗口重置、Redis 不可用时退回 SQLite。
- `tests/test_redis_lua.py`：**真 Lua** 执行仓库里那两段脚本（`fakeredis` + `lupa`，
  不是 Python 仿写）：限流的放行/拒绝/拒绝前不自增/多桶按序检查/窗口过期/桶名为
  sha256、闸门按 `capacity` 推导出的槽数（默认重槽 2、工作槽 max(4, workers×threads)）、
  租约过期回收、故障降级到进程内槽位并只告警一次、
  5 秒后自动回到 Redis；缓存命令的 JSON 往返、墓碑 TTL、代际自增、故障当未命中。
- `tests/test_cache_http.py`：把 `tests/test_accounts.py` 的**全部契约**在
  「Redis 缓存 + Redis 闸门」打开的情况下再跑一遍（真 HTTP），另加：会话命中与
  登出墓碑、星图缓存与保存后 bump（绕过服务直接改库也读不到）、根删除后
  `/api/session` 的 node 变 `null`、注册第 6 次 429 且 `rate_limits` 表仍为空、
  占满工作槽时 `/api/nodes` 503 overloaded 而 `/api/health` 仍 200（探针不排队）、占满重槽时
  写请求 503 busy 而 `/api/health` 与 `/api/nodes` 仍 200、Redis 故障时闸门降级与缓存退回但
  请求照常成功。
- `tests/test_redis_wire.py`：**走真实 socket 与 RESP 协议**（`fakeredis.TcpFakeServer`
  起一个监听端口，生产代码用自己的 `redis.Redis.from_url()` 连接）：限流脚本经
  `EVAL` 往返后计数、拒绝前不自增、桶 TTL 与窗口一致；重槽跨连接可见、中断的租约
  过期回收；缓存键经 socket 往返；**比槽位数更多的子进程**（`range(HEAVY_LIMIT + 1)`）各自
  只取 1 个重槽并记录“同时持有者”计数（脚本不原子时计数会超过上限 → 子进程以 8 退出），
  这才是跨进程互斥的证明；连不上端口时闸门降级、缓存当未命中、限流退回 SQLite。
- `tests/test_process_gates.py`：起**两个真实的 `starfield/serve.py` 进程**共用一个
  `fakeredis` TCP 服务器，从测试进程里拿走租约，然后验证：健康检查两边都 200；重槽被占时
  两边的 `/api/session` 都 503 busy 且 `/api/health` 仍 200；工作槽占满时两边的 `/api/nodes`
  都 503 overloaded 而 `/api/health` 仍 200；注册额度跨两台服务器累计（第 6 次 429）。
  中间件与请求路径确实查询共享租约，而不只是闸门对象本身。
- `tests/test_serve_entry.py`：真起 `serve.py --dev --migrate`，并在环境里故意留一个
  生产 `STARFIELD_ORIGIN`，验证命令行参数仍然生效：开发源能注册（201、Cookie 是
  `starfield_session=` 而不是 `__Host-`、不带 `Secure`）、缺 `Origin` 仍是 403
  origin、`/tools` 面板在开发模式下 200。
- `tests/test_responsibility.py`：责任接线（阶段 18b）——本人写入记录的答责人是自己、
  agent 写入记录的是它的人、停用拦写不拦读、停用主人连坐 agent、agent 自己的 `status`
  单独不生效、匿名写仍是 `401 session`；会话缓存带责任字段后停用 15 秒内即生效。
- `tests/test_tokens.py`：令牌与处置（阶段 18c）——库里只存 `sha256`、
  `authenticate` 对正常/未知/畸形/吊销/过期令牌的判定、按令牌与按账号吊销的计数、
  `issue_token`/`revoke_token` 两个命令（明文只出现一次、未知作用域与未知账号报错、
  重复吊销报错）、停用连坐吊销全部令牌且 `moderation_events` 按 suspend→reinstate 落序、
  `suspend_account` 传 agent 用户名会解析到 principal 再执行。
- `tests/test_tokens_http.py`：Bearer 走**真 HTTP**（在 `test_accounts` 契约之上）——
  无 `Origin`/无 CSRF 也能读会话与保存星图且 `responsible_user_id` 记在本人、
  `read` 令牌写 403 scope、`write` 令牌读 403 scope、吊销/过期 401 token、
  畸形与重复 `Authorization` 头分别 401 与 400、Cookie 仍要 CSRF、Cookie 优先于令牌、
  合法但过期的 Cookie 不回退令牌（PUT 401 session）而畸形 Cookie 值被忽略、
  停用后 agent 旧令牌 401 且新令牌写 403 suspended 读 200、
  改密与登出用 Bearer 一律 403 session。
- `tests/test_reports.py`：举报入口（阶段 18d）——匿名 401、成功 201 且库里落行并带 72 小时
  `sla_due_at`、私有空间对他人 404（主人可报）、未知 user/node/space 404、原因空/超长/非字符串
  400、`targetType`/`targetId` 非法 400、重复 409 且举报 `resolved` 后可再报、第 6 次 429 带
  `Retry-After`、停用 403 suspended、`list_reports` 的打码/过滤/`--limit`，以及
  `suspend_account` 会关闭指向被停用者的 open 举报。
- `tests/test_deploy_kit.py`：上机自检脚本的静态断言——只读（不含 `restart`/`rm -rf`/写信方法）、
  各项探测都在（health/readyz/迁移/备份/nginx/journald）、503 记 WARN 而不是 FAIL、环境变量可覆盖、
  汇总行与退出码，并用 `bash -n` 真的解析一遍（沙箱禁用 shell 时 skip）；同时断言
  `deploy/RUNBOOK.md` 第 12/13/14 节的关键命令还在。
- `tests/test_search_django.py`：公开搜索的六条契约——空/全空格/超长 400、匿名能搜到公开
  星系、公开空间命中而私有空间与「私有链下的公开空间」都不命中、正文命中、`LIKE` 转义、
  非 GET 405。
- `tests/test_search_fts.py`：`0005` 的索引与回退——两张虚表与 6 个触发器都在；保存星图后
  摘要进索引、改名后旧条目被替换（不是叠加）；改名/改正文后空间的位置跟着搬；删空间、删根
  之后命中消失；三字以上的查询真的走 `MATCH`（spy 住只属于 FTS 路径的 `search.phrase`，断言它被调用），
  两个字仍走 LIKE（同一个 spy 断言没被调用）。没装 trigram 的 SQLite 上整组跳过——CI 的 Ubuntu 有。
- `tests/test_gallery_django.py`：作品流的七条契约——公开文案上榜且带预览、私有链不上榜、
  `study` 不算作品而 `drawing` 预览为空、`kind` 过滤与非法值 400、`limit` 边界与截断标记、
  最新在前（显式改写 `created_at`）、非 GET 405。
- `tests/test_seed_demo.py`：示例书房七条契约——建出的书目与文件对得上、重复执行不增行、
  `--reset` 重建、`--notes` 限量、匿名能读作品流/搜索/书房/文件、私有书房与私有笔记对访客 404。
- `tests/test_edges_django.py`：引用边的十条契约——添加后两端都看得到、重复 409、自引用 400、
  非主人 403、私有目标对他人 404、未知/畸形 id 400 与 404、`label` 边界、匿名可读公开空间的
  引用而私有空间 404、移除后列表清空且再删 404、删空间级联清掉引用。
- `tests/edges.test.mjs`：引用面板的前端断言——只为真实空间渲染、归属者才看到添加/移除、
  `DELETE` 带 body、挑选器有防抖与过期响应守卫、点条目调用 `go(space.id)`、手机断点单列。
- `tests/test_backup_script.py`：`deploy/backup.sh` 用真实旧库跑一遍——副本可打开且数据完整、
  `0600`、`files/` 快照、按保留份数清理、库不存在时失败而不是写空副本；manifest 记录
  sha256 与上传快照统计且 `--verify` 通过、副本被追加字节后 `--verify` 拒绝、没有 manifest
  时失败、`STARFIELD_BACKUP_REMOTE` 指向目录时库/manifest/上传快照都到了异地目录且快照没有
  多套一层目录、剩余空间不足时拒绝写（`STARFIELD_BACKUP_MIN_FREE_MB`）、
  `STARFIELD_BACKUP_MAX_MB` 让整组旧快照按体积被删到只剩最新一组。
- `tests/test_uptime_script.py`：起一个真实 HTTP 服务，按 timer 的方式跑
  `deploy/uptime_check.sh`——健康时退出 0；`degraded` 也退出 0 但打印原因；503（带 `down`
  的 checks）、500、`{"ok": false}`、非 JSON、连不上都非零退出并带上原因；
  `STARFIELD_UPTIME_HOOK` 会收到 `STARFIELD_UPTIME_MESSAGE`。
- `tests/test_request_log.py`：访问日志的字段集与 `X-Request-Id` 一致、每个请求 id 不同、
  `/tools?token=` 与 Cookie 不进日志、5xx 走 ERROR、异常照样记录后再抛出、
  `STARFIELD_ACCESS_LOG=0` 时既无日志也无响应头。
- `tests/view-state.test.mjs`：俯冲时间轴的五个断言——缓动端点与钳制、三态
  `divePlan`、场景替换发生在 `DIVE_MS` 那一帧且光晕峰值等于 `DIVE_VEIL`、遮罩单调、
  reduced-motion 直接返回 `{phase: 'done'}`；另加取景：`panelBias` 的比例与上限、
  `frameSystem` 与 `systemFraming` 同源、落点把系统中心推到侧栏让出后的可视区中心
  （1440×900 / 侧栏 338px 下偏差 <12px）、六种视口×四种半径下外圈星一个都不被裁切、
  距离夹取在 22..170。
- `tests/dive.test.mjs`：`scene.js` 的 `transition()` 与 `app.js` 的接线——俯冲沿
  「相机→被点的星」、镜头停在星近侧 `DIVE_DISTANCE`、场景替换在光晕最亮那一帧、
  emerge 落到 `frameSystem` 而不是世界总览、`settleFrame()` 是刚体平移（无跳帧）、
  标签阈值随系统放大（`labelReach`）、`focusNode` 在星系内的拉近距离、`enterMap` 传
  `frame:{panel}` 且不再有 `mapViews`。
- `tests/mobile.test.mjs`：手机端星系页——头部单行（`nowrap`、面包屑省略中间层、
  按钮 44px）、信息卡是贴底 sheet（`top:auto`、62dvh、抓手、`overscroll-behavior`）、
  收起态是贴底胶囊、触控目标 44/48/54px、`panels.css` 不再残留浮动卡、手势提示按
  `(hover: none)` 切换。
- 本地全量：`python -m unittest discover -s tests -p "test_*.py"`。

CI 的 `checks` job 不安装 Django，运行旧实现套件（导入 Django 的用例会自行跳过）；
`django` job 安装 `requirements.txt` 后依次运行 `manage.py check`、migration 漂移
检查、影子套件、并发与降级路径用例、`/tools` 面板用例、结构校验用例、缓存与限流用例、
真 Lua 脚本用例、「缓存开启下的契约复跑」与真实 socket / 跨进程闸门用例、容量推导用例、
FTS5 搜索索引与 LIKE 回退用例，以及搜索、作品流、引用边与示例书房的用例
（`pip install fakeredis lupa`，仅该步骤安装）、
两个真实 HTTP 服务器共享一套 Redis 租约的用例与 `serve.py --dev` 入口用例、
部署单元与切换脚本断言、Redis 闸门用例、启动检查用例、备份脚本与健康探针用例、访问日志用例、
就绪探针用例（含「`X-Forwarded-For` 不给 detail」）、
`starfield/serve.py` 的真实启动探针（含 `Server` 头与尾斜杠 404）以及 gunicorn 的生产
路径探针（两条路径都额外断言 `/api/readyz` 返回 `"status":"ok"`，且带
`X-Forwarded-For` 时拿不到 `detail`），
最后接管既有库：造一个旧实现的库，先 `verify_legacy_schema` 再 `--fake-initial`，
断言数据保留、`django_migrations` 正好是 `0001_initial` / `0002_space_indexes` /
`0003_performance_indexes` / `0004_edge` / `0005_search_indexes`、`spaces` 上有
`spaces_parent`、`spaces_owner` 与 `(owner_id, legacy_key)` 唯一索引，7 个热点索引都已建好，
以及 `node_search` / `space_search` 与 6 个搜索触发器都在（没有 trigram 的 SQLite 上打印版本并跳过）。

前端的 `node` 用例由 `checks` job 的 `node --test tests/*.test.mjs` 一条命令全跑：`dive`
与 `mobile` 这两个本轮新增的文件自动包含在内，所以「俯冲方向 / 落点取景 / 手机端 sheet」
的断言跟着每一次 CI 走，不需要单独加步骤。
