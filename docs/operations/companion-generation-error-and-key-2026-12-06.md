# 小绿角色生成报错修复及 Agent 沙箱核查

日期：2026-12-06。设计依据：[companion-generation-error-and-key-2026-12-06](../design/companion-generation-error-and-key-2026-12-06.md)。

## 根因与脱敏证据

- 只读生产聚合：图片生成路由有 3 次 HTTP 400，审计原因归类均为缺少本人 MiniMax Key；现有 provider 配置仅 DeepSeek 2 条、MiniMax 0 条。未读取或记录账号标识、密钥、参考照片。请求在本地配置门禁被拒，未发往 MiniMax；因此截图里的“生成服务暂不可用”属于错误提示遮蔽，并非此次 MiniMax 故障的证据。
- `APIError.to_dict()` 的正式形状为 `error.message`，旧前端误读 `result.message`。此前单独的“设置”保存路径还会更改当前聊天 provider，不适合只配置图片生成。

## 实际改动

- `web/pet-companion.js` 正确解析嵌套错误、HTTP 状态与连接失败；缺 Key 时展示原始可行动提示并展开图片 Key 配置。形象定制窗口显示本人图片配置状态，提供密码输入；Key 仅通过登录后的 POST 提交到服务端，成功后清空输入，不写 localStorage。旧的参考图同意、主动生成、预览保存和原图直接使用流程保留。
- `src/server/routers/companion.py` 增加鉴权的 `GET /api/companion/provider` 与 `POST /api/companion/provider-key`。`src/llm/user_keys.py` 增加只写本人 `user_llm_profiles` 的 `save_provider_key`，不修改 `user_llm_keys` 活跃聊天模型；配置动作不调用收费生成 API。
- `web/pet-companion.css` 增加配置折叠区与键盘焦点样式；`web/index.html` 更新资源版本为 `20261206.9`。发布脚本只处理上述 5 个产品目标。

## 验证与发布

- 实际生产 `.venv/Scripts/python.exe -m pytest tests/test_companion_generation_20261206.py -q`：9/9 通过，含账号隔离、Key 保存不切聊天模型、图片编码与提供商错误合同。
- `NODE_PATH=C:/Users/25034/node_modules node tests/companion_generation_ui_20261206.cjs`：通过，合成照片与模拟 provider 验证缺 Key 原因可见、保存 Key 后生成、预览与应用；无浏览器页面异常。
- 同环境 `companion_fullpage_ui_20261206.cjs` 与 `companion_drag_fullpage_20261206.cjs`：均通过，覆盖 1440/1280/390/360、窗口焦点、拖动和可见性。实际查看 390/1440 截图：配置入口可见，移动端对话框内部滚动，无横向溢出。
- 冻结候选 `.dev-run/companion-key-error-20261206/candidate`：849 文件，5 目标变化、844 非目标 SHA 不变；preflight 通过，候选浏览器与模块导入通过。
- 受管发布 `scripts/publish_companion_key_error.py apply` 成功：旧 run `1ad8f849e25c4f17825c8d657869a951` → 新 run `1c2bd7767944426ab72301170d149416`；18 库备份，回退启动 0。公网 `companion_fullpage_ui_20261206.cjs --public` 四屏宽通过；`/api/ready` 200，匿名访问配置查询/保存及生成均 401；公网 JS/CSS/HTML 均 200、与工作区 LF 归一后 SHA 一致。

## 沙箱只读核查与限制

- `src/utils/sandbox.py` 的轻量隔离用于 stdio MCP 子进程，清理继承环境；Windows 下未施加内存、CPU、文件系统或宿主账号权限限制。`run_sandboxed` 不在 Agent 主执行链。`src/agent/tool_runtime.py` 和 `src/agent/tools/executor.py` 用主进程线程池执行工具，超时只停止等待，已运行调用可能继续。插件 `src/plugin_system/loader.py` 和 Skill 执行仍在主进程；角色生成同进程线程池也不是沙箱。因此不能称为完整 Agent 沙箱。本轮对沙箱代码/配置/部署改动 0。
- 图片 Key 是否拥有 MiniMax-H3-Image 权限与额度、真实用户照片的角色生成质量均未验证；本轮没有真实收费图片调用。用户需在产品内登录并输入自己的 MiniMax Key，再主动生成。Key 无法从 Codex 或其他应用的订阅自动取用。已保存的个人 Key 属账号配置，代码回退不删除账户数据。
- 如需撤回本次产品变更且当前 run/manifest 仍精确匹配，执行 `scripts/publish_companion_key_error.py rollback`；先确认无在途图片任务。回退不会恢复已消费的外部额度。
