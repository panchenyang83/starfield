# Django 后端迁移说明

本目录记录把 `backend/` 的纯标准库 HTTP 服务迁移到 Django 的进度与约定。
迁移期间 **`dist/` 前端与 `/api` 契约保持不变**，前端不需要任何改动。

## 状态

| 阶段 | 分支 | 内容 | 状态 |
| --- | --- | --- | --- |
| 1 | `feature/django-scaffold` | 工程骨架、9 张表 models、初始 migration、CI | 进行中 |
| 2 | `feature/django-accounts` | 账号、会话、星图接口迁到 ORM，旧新双跑同一套用例 | 待开始 |
| 3 | `feature/django-spaces-files` | 空间、上传、文件、删除迁移；venv + gunicorn 部署切换 | 待开始 |

阶段 1 只新增 Django 工程，**不改变线上行为**：systemd 与 Nginx 仍然指向
`backend/server.py`。因此本阶段之后仓库里同时存在两套实现，直到阶段 3 切换完成。

## 目录

```
manage.py               Django 管理入口
requirements.txt        依赖（目前只有 Django 5.2 LTS）
starfield/              settings / urls / wsgi / asgi
api/                    models（9 张表）、views、middleware、migrations
backend/                旧实现，阶段 3 之前仍为线上服务
```

## 本地运行

    python -m venv .venv && .venv/bin/pip install -r requirements.txt
    .venv/bin/python manage.py check
    .venv/bin/python manage.py migrate --noinput
    .venv/bin/python manage.py runserver 127.0.0.1:8092

```
curl http://127.0.0.1:8092/api/health
{"ok": true}
```

数据库路径由 `STARFIELD_DATABASE` 环境变量指定，默认 `var/starfield.sqlite3`。

## 接管已有数据库

初始 migration 与旧库的表结构逐列一致，所以已有数据库直接：

    STARFIELD_DATABASE=/var/lib/starfield/starfield.sqlite3 \
      python manage.py migrate --fake-initial

`--fake-initial` 会在检测到同名表时跳过建表，**不动任何已有数据**；只新增
Django 自己的 `django_migrations` 记录表。切换前请先备份 `/var/lib/starfield`。

## 依赖约定

旧文档中“不需要 pip 依赖”只描述 `backend/` 旧服务。Django 需要
Python 3.10+ 与 `pip install -r requirements.txt`，阶段 3 会同步更新
`README.md`、`CONTRIBUTING.md`、`deploy/` 与 CI 的说明。

## 测试

`tests/test_django_scaffold.py` 在安装了 Django 时验证健康探针与
migration 与旧库的表结构一致性；没有安装 Django 的环境（旧 CI）会跳过该文件。
