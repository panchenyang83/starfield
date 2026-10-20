# 合作开发

## 本地启动

需要 Python 3.10+。代码使用 Python 标准库和已附带的 Three.js，不需要安装 pip/npm 依赖。

```bash
python backend/server.py --dev --port 4182 --database .local/starfield.sqlite3 --origin http://127.0.0.1:4182
```

打开 http://127.0.0.1:4182。使用本地测试账号，不要复制正式用户数据库到开发环境。

## 分工边界

- `dist/`：网站、星图、账号和空间界面。
- `backend/`：账号、权限、SQLite 和笔记文件存储。
- `deploy/`：现有 Ubuntu/Nginx/systemd 部署与备份脚本。
- `tests/`：Node 与 Python 自动检查。

## 修改流程

从 `main` 创建功能分支，例如 `feature/library-search`。一个分支集中处理一个功能，完成后提交 Pull Request，说明具体变化和检查结果，由另一位合作者看过后再合并。

涉及接口时，前后端先约定字段、权限和错误返回。涉及数据库时，兼容已有数据，并提供升级步骤。部署脚本当前针对 `star.wmmath.xin`，在其他机器运行前必须调整域名和路径。

```bash
node --test tests/*.test.mjs
python -m unittest discover -s tests -p 'test_*.py' -v
```

仓库的自动检查会在推送和 Pull Request 时运行；它不代替浏览器体验验证。

## 数据与部署

正式数据位于服务器 `/var/lib/starfield/`，数据库和文件必须一起备份。更新源码不能删除数据目录。

不要提交账号数据库、用户上传文件、私钥、Cookie、访问令牌和 `.env`。GitHub 仓库的更新不会自动修改线上站点；发布时按升级文档操作。

## 第三方代码

Three.js 和 OrbitControls 随项目附带，授权见 `dist/vendor/THREE-LICENSE.txt`。本项目暂未选择对外开源许可证；私有仓库合作者按项目约定使用。
