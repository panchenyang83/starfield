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

`backend/` 旧实现保留在原处，**没有被删除**：它仍是线上正在运行的服务，也是
契约测试的第一实现。切换只需要把 systemd 指向新单元，回滚同样只是一条命令。

## 目录

```
manage.py                        Django 管理入口
requirements.txt                 依赖（目前只有 Django 5.2 LTS）
starfield/settings.py            无 auth/session/admin/staticfiles 的精简配置
starfield/serve.py               生产入口：wsgiref 多线程承载 Django WSGI
starfield/testing.py             契约测试用的真 HTTP 服务器工厂
api/models.py                    9 张表（表名、列名与旧库一致）
api/http.py                      请求信封校验与 JSON 响应
api/security.py                  scrypt、会话令牌、CSRF 派生（与旧库通用）
api/service.py                   账号、会话、星图存取
api/spaces.py                    空间树与可见性
api/files.py                     分片上传、磁盘配额、文件读取
api/deletion.py                  删除预览与级联删除
api/views.py                     路由与响应，含静态预览、并发闸门与超时
api/tools.py                     只读运维面板（HTMX + Alpine）
api/tool_urls.py                 面板路由
api/tool_assets/                 仓库自带的 htmx.min.js / alpine.min.js
api/management/commands/verify_legacy_schema.py  接管前的旧库结构校验
templates/tools/                 面板模板（服务端渲染，无前端构建）
deploy/starfield-django.service  新的 systemd 单元（端口与旧单元相同）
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

## 已知差异（与旧 `backend/` 相比）

业务契约逐条对齐（状态码、中文文案、Cookie 属性、CSRF、分片协议、删除语义），
剩余差异都在传输层，前端与契约测试不受影响：

- 响应是 `HTTP/1.0`（wsgiref），旧实现是 `HTTP/1.1` + `Connection: close`。
- JSON 响应没有 `Content-Length`，由关闭连接结束（静态文件与下载仍有长度）。
- `Server` 头为 `StarfieldAPI`：wsgiref 的该头来自
  `ServerHandler.server_software`，`starfield/server.py` 换了子类，不再显示
  `WSGIServer/0.2 CPython/...`。
- 重复的 `Origin` / `Content-Type` / `Content-Length`：旧实现用 `get_all()` 判定
  多值并回 400/403/415，Django 只看到 environ 里的单值，会静默接受（Nginx 也会先合并）。
- 静态预览不再带 `Content-Disposition`（旧实现本来也不发）。
- `deploy/install.sh` 仍安装旧单元 `starfield-api.service`、仍用 8091 端口；
  切换到 `starfield-django.service` 必须按“部署切换”人工执行，两个单元不能同时启动。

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

单元文件端口与旧单元相同（`127.0.0.1:8091`），所以 Nginx 片段不需要改动。

    # 1. 备份数据库与文件（切换前务必执行）
    sudo systemctl stop starfield-api
    sudo tar -czf /root/starfield-backup-$(date +%F).tar.gz -C /var/lib starfield
    # 2. 准备解释器；旧服务不装依赖，所以单独一个 venv
    sudo python3 -m venv /opt/starfield/venv
    sudo /opt/starfield/venv/bin/pip install -r /opt/starfield/current/requirements.txt
    # 3. 先校验旧库结构，再接管（幂等；全新库会正常建表）
    sudo -u starfield STARFIELD_DATABASE=/var/lib/starfield/starfield.sqlite3 \
      /opt/starfield/venv/bin/python /opt/starfield/current/manage.py verify_legacy_schema
    sudo -u starfield STARFIELD_DATABASE=/var/lib/starfield/starfield.sqlite3 \
      /opt/starfield/venv/bin/python /opt/starfield/current/manage.py migrate --fake-initial
    # 4. 安装新单元并切换
    sudo install -m 644 /opt/starfield/current/deploy/starfield-django.service \
      /etc/systemd/system/starfield-django.service
    sudo systemctl daemon-reload
    sudo systemctl disable --now starfield-api
    sudo systemctl enable --now starfield-django
    # 5. 验证
    curl -fsS http://127.0.0.1:8091/api/health

注意：`/opt/starfield/current` 是由旧 `deploy/install.sh` 创建的、只包含 `backend/`
的发布目录。切换前需要把仓库里的 `manage.py`、`requirements.txt`、`starfield/`、
`api/` 一起放进发布目录（`install.sh` 不会复制它们，因为它只部署旧服务）。

## 回滚

    sudo systemctl disable --now starfield-django
    sudo systemctl enable --now starfield-api

两个单元写同一个数据库目录，**不要同时启动**。`django_migrations` 表对旧服务是
无影响的额外表；旧服务不会读写它，因此回滚不需要还原数据库。

## 测试

三套测试同源：同一份契约用例分别驱动旧实现与 Django 实现。

- `tests/test_django_scaffold.py`：健康探针、migration 与旧库表结构逐列一致。
- `tests/test_accounts_django.py`：**影子套件**，继承 `tests/test_accounts.py`、
  `tests/test_space_http.py`、`tests/test_deletion_http.py` 的全部契约用例，只把
  服务器工厂换成 `starfield/testing.py`（wsgiref 承载 Django WSGI，真 HTTP）。
- `tests/test_django_hardening.py`：并发闸门（503 overloaded / 503 busy）、DB 错误翻译成
  503 storage、公开列表不传 viewer、`Content-Length` 只收 ASCII 数字、读超时 408。
  契约套件本身也覆盖了静态预览的头部/长度、尾斜杠 404 与删除墓碑的 revision 不回退。
- `tests/test_tools.py`：面板默认 404、模板渲染、打码、搜索过滤、静态脚本白名单。
- `tests/test_verify_schema.py`：校验命令接受健康旧库，并对丢索引、丢列的库报错。
- 本地全量：`python -m unittest discover -s tests -p "test_*.py"`。

CI 的 `checks` job 不安装 Django，运行旧实现套件；`django` job 安装
`requirements.txt` 后运行 `manage.py check`、migration 漂移检查、影子套件、
面板与降级路径用例、结构校验用例、接管既有库的断言（先 `verify_legacy_schema`
再 `--fake-initial`），以及 `starfield/serve.py` 的真实启动探针。
