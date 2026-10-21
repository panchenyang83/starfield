# 面板与手机端更新

- 星海导航贴近顶部导航栏下方，间隔 8px；手机保持安全区。
- 大宇宙左侧导航、每一层星系左侧面板都可以收起；再次点击小按钮展开。
- 大宇宙右侧详情可点右上角 × 临时关闭；重新点击同一或其他节点即可显示。不增加恢复按钮。
- 收起状态只保留在当前页面内，不改动账号、节点或笔记。数据刷新不会把已关闭的详情重新弹出。
- 700px 及以下默认收起左框并隐藏初始详情。选中节点显示可滚动的底部详情卡；展开左框时隐藏详情，选中节点时收起左框。
- 手机按钮触控区、搜索输入字号、安全区、短屏滚动和书房上传操作同步调整。现有配色和空间模板保留。

## 更新已部署的网站

此更新只涉及网页文件，不需要迁移数据库或重启账号服务。使用包含 `dist/` 目录的 `starfield-panels-mobile.tar.gz`，上传到服务器 `/root/` 后执行：

```bash
test -f /var/www/starfield/index.html && \
tar -czf "/root/starfield-ui-backup-$(date +%Y%m%d-%H%M%S).tar.gz" -C /var/www/starfield . && \
tar -xzf /root/starfield-panels-mobile.tar.gz -C /var/www/starfield --strip-components=1 && \
chmod -R u=rwX,go=rX /var/www/starfield
```

更新后完整刷新网页（电脑 Ctrl+F5，手机关闭该页后重新打开）。切换节点不会重新加载已打开的网页脚本。

包包含整个前端，以免遗漏新加的 `panels.js` 和 `panels.css`；服务器 `/var/lib/starfield` 中的账号、笔记和上传文件不在本包中。

GitHub 功能分支提交和服务器更新是两步；本次保持 PR 未合并，不直接更新线上站点。
