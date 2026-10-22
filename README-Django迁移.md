# Django 后端迁移说明

本目录记录把 `backend/` 的纯标准库 HTTP 服务迁移到 Django 的进度与约定。
迁移期间 **`dist/` 前端与 `/api` 契约保持不变**，前端不需要任何改动：所有端点的
路径、状态码、错误码、Cookie 与 CSRF 派生方式都与旧实现逐字一致。

## 状态

| 阶段 | 分支 | 内容 | 状态 |
| --- | --- | --- | --- |
| 1 | `feature/django-scaffold` | 工程骨架、9 张表 models、初始 migration、CI | 已提交 PR |
| 2 | `feature/django-accounts` | 账号、会话、星图接口迁到 ORM，旧新双跑同一套用例 | 已提交 PR |
| 3 | `feature/django-spaces-files` | 空间、上传、文件、删除、静态预览迁移；systemd 切换 | 已提交 PR |
| 4 | `feature/django-tools` | 并发闸门、读超时、慢请求防护；`/tools` 运维面板；旧库结构校验 | 已提交 PR |
| 4b | `feature/django-tools` | 传输层对齐（HTTP/1.1、`Content-Length`、拒重复头）、`0002` 索引迁移、SECRET_KEY 托管、一键切换脚本 | 已提交 PR |
| 4c | `feature/django-db-tuning` | `0003` 性能索引、SQLite PRAGMA 调优、星图列表批量化（N+1 → 2 次查询）、限流 upsert、`optimize_database` 维护命令 | 已提交 PR |

`backend/` 旧实现保留在原处，**没有被删除**：它仍是线上正在运行的服务，也是
契约测试的第一实现。切换只需要把 systemd 指向新单元，回滚同样只是一条命令。

## 目录

```
manage.py                        Django 管理入口
requirements.txt                 依赖（目前只有 Django 5.2 LTS）
starfield/settings.py            无 auth/session/admin/staticfiles 的精简配置
starfield/serve.py               生产入口：wsgiref 多线程承载 Django WSGI
starfield/testing.py             契约测试用的真 HTTP 服务器工厂
starfield/server.py              生产用的 wsgiref 服务器与请求处理器
starfield/secret_key.py          SECRET_KEY 的来源（环境变量或 0600 文件）
api/models.py                    9 张表（表名、列名与旧库一致）
api/http.py                      请求信封校验与 JSON 响应
api/security.py                  scrypt、会话令牌、CSRF 派生（与旧库通用）
api/service.py                   账号、会话、星图存取
api/spaces.py                    空间树与可见性
api/files.py                     分片上传、磁盘配额、文件读取
api/deletion.py                  删除预览与级联删除
api/views.py                     路由与响应，含静态预览、并发闸门与超时
api/migrations/0002_space_indexes.py  --fake-initial 跳过的索引，改用幂等迁移补齐
api/migrations/0003_performance_indexes.py 热点查询索引（接管后真实执行）
api/tools.py                     只读运维面板（HTMX + Alpine）
api/tool_urls.py                 面板路由
api/tool_assets/                 仓库自带的 htmx.min.js / alpine.min.js
api/management/commands/verify_legacy_schema.py  接管前的旧库结构校验
api/management/commands/optimize_database.py    维护：WAL 检查点、Planner 统计、可选 VACUUM
templates/tools/                 面板模板（服务端渲染，无前端构建）
deploy/starfield-django.service  新的 systemd 单元（端口与旧单元相同）
deploy/switch_to_django.sh       从旧单元切到新单元（带备份与自动回滚）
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
Python 3.10+ 与 `pip install -r requirements.txt`；除此之外没有新增依赖，
生产入口 `starfield/serve.py` 仍然只用标准库（`wsgiref`），不引入 gunicorn。

## 接口（阶段 3 已全部由 Django 实现）

- `GET /api/health`
- `POST /api/auth/register`、`POST /api/auth/login`、`POST /api/auth/logout`、
  `POST /api/auth/password`
- `GET /api/session`
- `GET /api/nodes`、`GET /api/nodes/<id>`、`PUT /api/me/node`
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
  `starfield-django` 是否在跑并拒绝抢 8091 端口。切换到 Django 用
  `deploy/switch_to_django.sh`，两个单元不能同时启动。

## 并发与超时

旧实现有两道进程内的闸门，Django 侧按同一语义实现（单进程对应一个 systemd 单元）：

- **工作线程闸门** `starfield/server.py` 的 `ThreadingWSGIServer.worker_slots`：
  最多 4 个请求同时在处理，第 5 个直接收到
  `503 {"error":"服务繁忙，请稍后再试。","code":"overloaded"}` 与 `Retry-After: 3`，
  而不是无限拉起线程。拒绝时会先把客户端已发出的字节读掉再关闭连接，否则
  Windows 会发 RST，客户端看到的是连接被重置而不是 503。
- **重请求闸门** `api/views.py` 的 `HEAVY_SLOTS`（1 个槽、最多等 5 秒）：`PUT`、
  `/api/session`、登录/改密、`/api/spaces/*`、`/api/uploads/*`、
  `GET /api/nodes/<id>` 需要它；拿不到槽返回
  `503 {"error":"服务正在处理较大的星系，请稍后重试。","code":"busy"}`。
- **读正文超时**：每个连接 15 秒（`REQUEST_TIMEOUT`），超时返回
  `408 {"error":"提交超时，请重试。","code":"timeout"}`；`Content-Length` 只接受
  ASCII 数字，其余一律 400。

数据库连接池不在进程内共享；Django 的 `sqlite3` 错误统一翻译成
`503 {"code":"storage"}`，不会漏成 500。

## 运维面板 /tools

一个只读的运维面板，用 Django 模板 + HTMX（局部刷新）+ Alpine（状态），
**不需要 Node 构建**，脚本从仓库自带的 `api/tool_assets/` 提供：

    .venv/bin/python starfield/serve.py --dev --migrate --port 8092   # 本地

生产环境默认关闭（未启用时 `/tools` 与所有子路径都返回 404）：

    STARFIELD_TOOLS=1 STARFIELD_TOOLS_TOKEN=... \
      .venv/bin/python starfield/serve.py --tools ...

- 面板只读：只跑 `PRAGMA`、`COUNT(*)` 与 `LIMIT` 查询，没有任何写入口。
- HTTPS 模式下除环境变量外还要求令牌：`?token=...` 或 `X-Tools-Token` 头，
  用 `hmac.compare_digest` 比较；没设令牌则整个面板 404。
- 响应带 `Cache-Control: no-store`、`X-Frame-Options: DENY` 与
  `CSP: default-src 'self'; script-src 'self' 'unsafe-inline'; style-src 'unsafe-inline'; img-src 'self' data:; frame-ancestors 'none'`。
- 用户名在页面上打码（`op************`），不显示哈希、Cookie 或节点正文。

## 部署切换

单元文件端口与旧单元相同（`127.0.0.1:8091`），所以 Nginx 片段不需要改动。推荐用脚本，
它把“备份 → 校验 → 接管 → 切换 → 探活 → 失败自动回滚”一次做完：

    # 1. 准备解释器；旧服务不装依赖，所以单独一个 venv
    sudo python3 -m venv /opt/starfield/venv
    sudo /opt/starfield/venv/bin/pip install -r requirements.txt
    # 2. 在仓库检出里切换（venv 不在默认位置时用 STARFIELD_VENV 指定）
    sudo STARFIELD_VENV=/opt/starfield/venv bash deploy/switch_to_django.sh
    curl -fsS http://127.0.0.1:8091/api/health

脚本会：新建 `/opt/starfield/releases/<时间戳>` 发布目录并拷入 `manage.py`、
`requirements.txt`、`starfield/`、`api/`、`templates/`；备份数据库（`sqlite3 .backup`）、
`files/`、当前发布链接与两个单元文件；停掉并禁用 `starfield-api`；安装新单元（必要时把
`/opt/starfield/venv` 改写成 `STARFIELD_VENV`）；先 `verify_legacy_schema` 再
`migrate --fake-initial`；启动 `starfield-django` 并轮询 `/api/health`。任一步失败都会
删掉新单元、恢复发布链接并重新启用旧单元；数据库不回退，因为迁移只新增
`django_migrations` 表与索引，旧服务会忽略它们。

手工执行时等价的顺序见上一节的 `verify_legacy_schema` + `migrate --fake-initial`，
再加装单元；注意旧 `deploy/install.sh` 生成的 `/opt/starfield/current` 只含 `backend/`，
发布目录里必须同时有 `manage.py`、`starfield/`、`api/`、`templates/`。

## 回滚

    sudo systemctl disable --now starfield-django
    sudo systemctl enable --now starfield-api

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
- `tests/test_deploy_unit.py`：systemd 单元与 `deploy/switch_to_django.sh` 的静态断言
  （端口、Origin、硬化项、`test -x`、`verify` 早于 `migrate`、备份与回滚分支）。
- 本地全量：`python -m unittest discover -s tests -p "test_*.py"`。

CI 的 `checks` job 不安装 Django，运行旧实现套件（导入 Django 的用例会自行跳过）；
`django` job 安装 `requirements.txt` 后依次运行 `manage.py check`、migration 漂移
检查、影子套件、并发与降级路径用例、`/tools` 面板用例、结构校验用例、部署单元与
切换脚本断言、`starfield/serve.py` 的真实启动探针（含 `Server` 头与尾斜杠 404），
最后接管既有库：造一个旧实现的库，先 `verify_legacy_schema` 再 `--fake-initial`，
断言数据保留、`django_migrations` 正好是 `0001_initial` / `0002_space_indexes` /
`0003_performance_indexes`、`spaces` 上有 `spaces_parent`、`spaces_owner` 与
`(owner_id, legacy_key)` 唯一索引，以及 7 个热点索引都已建好。
