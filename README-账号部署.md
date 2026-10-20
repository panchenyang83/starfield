# 星屿账号版：更新现有服务器

此版本用于已经上线的 **https://star.wmmath.xin**。保留你的域名、证书和原有笔记项目。它增加真实的注册、登录、退出、修改密码，以及按账号保存的公开星系。

## 一次性安装

1. 下载 `starfield-accounts.tar.gz`，在阿里云 Workbench 的文件管理中上传到 `/root/`。
2. 在服务器终端逐条执行：

```bash
mkdir -p /root/starfield-accounts
tar -xzf /root/starfield-accounts.tar.gz -C /root/starfield-accounts
sudo bash /root/starfield-accounts/deploy/install.sh
```

安装脚本只处理星屿的站点配置，不修改 `wmnotes` 的配置。它会检查现有 Nginx 和 Python、备份网站与账号数据库、安装独立的账号服务，并在星屿的 HTTPS 配置中增加 `/api/` 代理。不需要安装 Node.js、购买新服务或开放新的公网端口。安装完成后账号后端只监听本机的 8091 端口。

若出现错误，先保留终端输出。脚本会尝试恢复旧网页与 Nginx 配置；数据库不会自动删除或回退。

## 安装后验证

```bash
curl -fsS https://star.wmmath.xin/api/health
sudo systemctl status starfield-api --no-pager
```

健康检查应返回 `{"ok": true}`（空格可能不同），服务状态应为 `active (running)`。

打开网站按 **Ctrl + F5**，再依次尝试：

1. 注册账号：用户名 3–24 位字母、数字或下划线；密码 10–128 个字符。
2. 点亮星系，输入名称和标签，保存；保存的星系会公开展示，请勿上传隐私资料。
3. 退出后仍能浏览公开星系，但无法编辑；重新登录后能继续编辑。
4. 在另一浏览器登录同一账号，验证星系仍在。
5. 用另一账号验证无法编辑第一个账号的星系。

浏览器旧节点不会自动上传或删除。登录后若账号还没有星系，可以在账号面板主动导入旧节点，导入时会明确提示公开展示。不同域名或浏览器的本地存储相互独立；之前在 `chatgpt.site` 创建的旧节点无法由 `star.wmmath.xin` 直接读取。

## 数据位置与以后更新

| 内容 | 服务器位置 |
| --- | --- |
| 网页 | `/var/www/starfield` |
| 账号、会话、星系和导入的 HTML | `/var/lib/starfield/starfield.sqlite3` |
| 后端版本 | `/opt/starfield/releases/` |
| 当前后端 | `/opt/starfield/current` |
| 服务配置 | `/etc/systemd/system/starfield-api.service` |
| 星屿 API 代理 | `/etc/nginx/snippets/starfield-api.conf` |
| 更新前备份 | `/root/starfield-backups/时间编号/` |

**保留 `/var/lib/starfield`，不要用更新包覆盖或删除它。** 更新包不含任何真实用户数据。今后前后端更新可以重复安装步骤；脚本会再做一次备份。密码以加盐 scrypt 哈希保存；登录凭据使用 HttpOnly Cookie，不存入浏览器 localStorage。登录有效期 7 天；修改密码会使旧登录失效。

手动做一次可用的数据库备份：

```bash
sudo install -d -m 700 /root/starfield-data-backups
sudo python3 - <<'PY'
import datetime, sqlite3
destination = '/root/starfield-data-backups/' + datetime.datetime.now().strftime('%Y%m%d-%H%M%S-%f') + '.sqlite3'
with sqlite3.connect('/var/lib/starfield/starfield.sqlite3') as source, sqlite3.connect(destination) as target:
    source.backup(target)
print(destination)
PY
```

备份含账号哈希和公开内容，应保存在只有你能访问的位置。复制数据库请使用上述方式，避免在运行中只复制主文件、遗漏 SQLite 日志里的最新内容。

## 出错时查看

```bash
sudo journalctl -u starfield-api -n 60 --no-pager
sudo nginx -t
```

网页正常但账号提示服务不可用，重点检查账号服务是否启动以及 `/api/` 代理是否安装。不要重新申请证书或修改 DNS。

## 当前范围

- 每账号一个公开星系，最多 12 个子空间；单个 HTML 最多 2 MiB，全部 HTML 合计最多 8 MiB；转成 JSON 后的单次上传数据最多 12 MiB（大量引号、反斜杠或控制字符会增加传输大小）。
- HTML 在隔离的 iframe 里显示，脚本仍不能运行；外部图片可能会向图片提供方发起请求。
- 第一版不提供短信、微信登录和邮件找回密码，请保存好用户名与密码。
- 账号 API 服务需部署到 ECS 后才能在正式域名使用；原来的 Sites 预览网址不会自动获得这台服务器上的账号数据。
- 这是小规模社区的首版：星图最多加载 500 个真实星系，并保留带标识的示例节点；尚未加入管理员审核后台、举报、搜索分页或大规模运行架构。

## 本地验证（开发用）

```powershell
python -m unittest discover -s tests -p 'test_*.py' -v
node --test tests/*.test.mjs
python backend/server.py --dev --port 4182 --database ../../work/starfield-accounts/preview.sqlite3 --origin http://127.0.0.1:4182
```

开发模式只用于本机，使用开发 Cookie；线上服务默认使用 Secure Cookie。
