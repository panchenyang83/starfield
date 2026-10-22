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
api/views.py                     路由与响应，含静态预览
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

`--dev` 使用不安全的 Cookie 名并允许由 Django 提供 `dist/` 静态预览；不带 `--dev`
时只接受精确的 HTTPS Origin，静态文件仍然由 Nginx 提供。

数据库路径由 `STARFIELD_DATABASE` 指定，默认 `var/starfield.sqlite3`。

## 接管已有数据库

初始 migration 与旧库的表结构逐列一致，所以已有数据库直接：

    STARFIELD_DATABASE=/var/lib/starfield/starfield.sqlite3 \
      python manage.py migrate --fake-initial

`--fake-initial` 会在检测到同名表时跳过建表，**不动任何已有数据**；只新增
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

## 部署切换

单元文件端口与旧单元相同（`127.0.0.1:8091`），所以 Nginx 片段不需要改动。

    # 1. 备份数据库与文件（切换前务必执行）
    sudo systemctl stop starfield-api
    sudo tar -czf /root/starfield-backup-$(date +%F).tar.gz -C /var/lib starfield
    # 2. 准备解释器；旧服务不装依赖，所以单独一个 venv
    sudo python3 -m venv /opt/starfield/venv
    sudo /opt/starfield/venv/bin/pip install -r /opt/starfield/current/requirements.txt
    # 3. 接管既有库（幂等；全新库会正常建表）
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
- 本地全量：`python -m unittest discover -s tests -p "test_*.py"` 共 100 个用例。

CI 的 `checks` job 不安装 Django，运行旧实现套件；`django` job 安装
`requirements.txt` 后运行 `manage.py check`、migration 漂移检查、影子套件、
接管既有库的断言，以及 `starfield/serve.py` 的真实启动探针。
