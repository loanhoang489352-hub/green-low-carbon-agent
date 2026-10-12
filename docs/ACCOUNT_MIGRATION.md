# 单账号开发数据迁移

`data-dev` 与 `data-prod` 各自独立。迁移是一次复制，之后两个环境的修改不会自动同步。

## 范围

保留选中账号的账号 ID、密码哈希、画像关联、画像图谱与事实来源、短期对话、长期记忆、家庭节能资料、对话理解状态、本人反馈与行为记录，以及本人生成的报告。目标已有的同一条记录保留，避免覆盖公网使用后产生的新内容。

历史助手消息中指向本机8000端口、且对应本人真实报告文件的链接，在迁移副本中转为同站点 `/api/reports/...` 地址，方便其他电脑打开。开发记录和SQLite源备份保留原文；用户消息、外部网站和其他账号报告地址不改。

登录会话、其他账号、全局审计、执行检查点、共享缓存不复制。个人 LLM Key 仅在内存中解密，再用独立的生产主密钥加密；不会复制开发环境的 `.llm_key_secret`。迁移后需要在公网重新登录原账号。

## 预演

```powershell
.\.venv\Scripts\python.exe scripts\migrate_account.py --source data-dev --target data-prod --username rdkzqd --source-env .env --target-env .env.prod
```

默认仅输出表和文件的数量，不写目标数据，不输出密码、密钥或对话正文。

## 执行要求

执行前停止目标应用写入。仅停止 Python 启动器可能留下实际后端子进程，必须根据进程身份与父子关系确认实际应用已经退出。不要通过端口号直接终止未知进程。

```powershell
.\.venv\Scripts\python.exe scripts\migrate_account.py --source data-dev --target data-prod --username rdkzqd --source-env .env --target-env .env.prod --backup-root .public-run\migrations --apply
```

SQLite backup API 会包含已提交到 WAL 的记录。目标数据库使用 `DELETE` 日志与 `synchronous=FULL` 执行一次附加数据库事务，让 SQLite 的 super-journal 保证多库提交的原子性；完成后恢复原日志模式。如果仍有活动连接阻止切换日志模式，停止迁移并保留原数据。

备份位于指定目录的时间戳子目录，包含 `source/`、`target/` 和不含正文的 `manifest.json`。这些备份属于本机私有资料，不能通过公网提供，也不能提交到 Git。正常异常会回滚数据库并删除本次独占创建的文件；文件先持久化，之后才提交账号记录。

## 完成核对

检查目标只有所选账号、画像和对话条目与源快照一致、个人 Key 可用生产主密钥解密、目标审计记录保留、报告文件一致。恢复应用后确认 `/api/ready` 正常，再用原用户名和密码重新登录。源数据库保持独立，源环境不需要改为使用生产数据目录。

Windows 的在线迁移入口 `scripts/migrate_live_account.py` 会短暂停止受管公网应用，并保留 HTTPS 隧道；它配有独立恢复进程，避免迁移工具异常退出后监督进程一直处于暂停状态。当前入口明确限定为本项目 `data-dev` → `data-prod` 的 `rdkzqd`，默认仅预演。

```powershell
.\.venv\Scripts\python.exe scripts\migrate_live_account.py --apply
```

监督进程暂停前先验证身份、预演迁移并确认独立恢复进程已经就绪。停止实际应用后才切换日志模式并写库，结束时恢复监督进程，由它重新启动应用。恢复进程在迁移工具崩溃或超时时负责恢复；超时情况下会先确认迁移工具已退出，避免服务与迁移同时写入。
