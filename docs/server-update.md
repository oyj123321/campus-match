# CampusMatch 服务器更新与迁移

当前部署分支为 **`feature/mobile-install`**，项目目录为 `/opt/campus-match`，systemd 服务名为 `campus-match`。若以后更换分支或目录，请同步修改本页和部署指南。

## 已有服务器更新

在服务器 SSH 终端执行。适用于依赖和数据库结构没有变化的日常更新。先看 [更新记录](../CHANGELOG.md)，有依赖变更时在重启前执行 `.venv/bin/python -m pip install -r requirements.txt`。涉及数据迁移时先备份，再按该版本说明操作。

```bash
(
  set -e
  cd /opt/campus-match
  git status --short --branch
  git diff --quiet && git diff --cached --quiet || { echo '存在未提交修改，请先检查'; exit 1; }
  git fetch origin
  git checkout feature/mobile-install
  git pull --ff-only origin feature/mobile-install
  git log -1 --oneline
  sudo systemctl restart campus-match
  sudo systemctl status campus-match --no-pager
)
```

括号内某步失败时停止后续操作。若提示分支分叉、文件冲突或本地改动，保留现场，查看 `git status`，不要强制覆盖。正常情况下服务状态为 `active (running)`。打开 [首页](https://campusmatch.com.cn/) 和 [安装页](https://campusmatch.com.cn/install) 验证。如果启动失败，查看日志。

```bash
sudo journalctl -u campus-match -n 80 --no-pager
```

## 换到新服务器

1. 在旧机记录 `git branch --show-current`、`git rev-parse HEAD` 和 `sudo systemctl cat campus-match` 的结果，私下保存现有 Nginx 配置、服务配置和环境变量。核对实际数据库位置，默认是 `instance/campus_match.db`，设置了 `DATABASE_URL` 时以实际配置为准。
2. 参照[服务器部署指南](deploy-tencent-lighthouse.md)准备 Python、Git 和 Nginx。只在新机目标目录不存在时执行以下命令，使用有权写入 /opt 的部署账号。

```bash
(
  set -e
  cd /opt
  git clone --branch feature/mobile-install https://github.com/oyj123321/campus-match.git campus-match
  cd campus-match
  python3 -m venv .venv
  .venv/bin/python -m pip install -r requirements.txt
)
```

3. 在切换窗口暂停旧机写入和定时任务，完成最终一致性备份。恢复数据库、原来的 `.env`（包括原 SECRET_KEY、邮件配置和 PUBLIC_URL）及其他运行文件，检查服务账号的读写权限。不要把这些文件提交到 GitHub。需要提供安卓下载时，另行恢复正式签名的 `static/downloads/CampusMatch.apk`。Git 拉取不会恢复这些文件。
4. 按部署指南恢复 systemd 服务、Nginx 和 HTTPS 证书，确认路径正确。执行 `sudo systemctl daemon-reload` 和 `sudo systemctl enable --now campus-match`。不要让两台机器同时跑匹配或发信任务。
5. 切换域名之前先在新机核对用户数据、首页、登录和安装页。确认后再切换 DNS，并从手机复测。保留旧机和备份，若新机已产生写入，先处理数据同步再回切。
