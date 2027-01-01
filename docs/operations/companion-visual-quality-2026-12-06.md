# 小绿形象画质修复实施与上线记录

日期：2026-12-06。设计：[companion-visual-quality-2026-12-06](../design/companion-visual-quality-2026-12-06.md)。用户截图仅用于判断呈现缺口，未将原始截图、照片、账号或 Key 写入本记录。

## 问题、假设与证据

- 旧链路参考照 512 WebP → 服务端 JPEG → 模型 1024 方图且要求浅背景 → 512 RGB WebP；前端一个 data URI 给全身宠物、欢迎区和小聊天头像。白色方框、人物过小和细节损失来自当前实现。CSS 只使整张图片漂浮/摇摆，没有多帧动作。
- [MiniMax H3 图片生成官方指南](https://platform.minimax.cn/docs/guides/image-generation)，2026-12-06 检索：图片编辑支持自定义纵向尺寸和 base64 返回，明确不支持透明背景或 mask；因此本轮采用确定性本机背景裁切，并对无法可靠去底的结果设置不能保存为宠物的门禁。不存在“API 已生成透明角色”或“已经做成骨骼动画”的结论。

## 实际改动

- `web/pet-companion.js`：参考照最长边改为 1024 JPEG 高质量编码，另保留 512 WebP 用于用户明确“直接使用照片”，避免大图超出 localStorage 限额。标题改为“生成专属静态立绘”，文字直接说明动效/逐帧区别；新结果只有 `background_removed=true` 才进入可保存候选，失败可预览但不能保存为宠物；已保存的 data URI 形象增加“优化已保存形象：裁去浅色背景”，经本人登录调用本站处理，预览后保存、不消耗 MiniMax 额度。分开持久化全身立绘和近景聊天头像。
- `src/server/routers/companion.py`：同一次 MiniMax 编辑请求改为 1760×2368 纵向 2K，Prompt 提高人物占画布比例，服务端延长单请求等待而不做自动重试。对近白、低饱和且边界连通背景做受限透明化；保持人物内部白色细节，紧贴人物裁切并留透明边距，输出最高 768×1024 高质量 WebP，并单独输出近景头像。复杂背景返回 `background_removed=false`，不假装去底。新增登录账号的本机 `/api/companion/prepare`，仅处理用户提交的已保存图，不读取生产原图或调用模型。
- `web/index.html` 资源版本更新到 `20261206.10`。产品变更限定 3 个文件，不改当前用户浏览器里已保存的形象，也不修改生产数据库模式。

## 测试、异常与修正

- 首次合成测试发现抠图数组为一维，PIL 错误解释成 1 行图片，使主体 alpha 降到低值并触发小主体门禁。修正为 `seen.reshape(height,width)` 后验证，不发布未通过版本。
- `.venv/Scripts/python.exe -m pytest tests/test_companion_generation_20261206.py -q`：11/11 通过。覆盖真实可解码合成角色的透明四角、主体大小、内部白色细节、头像、复杂背景回退、原有 provider 错误不重试、账号隔离，以及旧图本机处理不调用 provider。
- `NODE_PATH=C:/Users/25034/node_modules node tests/companion_generation_ui_20261206.cjs`：通过。用可解码合成 PNG 代替此前无效字符串；检查生成保存、近景头像、去底失败不能保存、旧图优化需预览、错误提示与存储失败。
- 同环境 `companion_visual_fullpage_20261206.cjs`、`companion_fullpage_ui_20261206.cjs`、`companion_drag_fullpage_20261206.cjs`：通过，覆盖 1440/1280/390/360、实际图像解码、无横向溢出、焦点与拖动缩放。人工查看 1440 与 390 的合成立绘完整页截图，透明人物不呈方卡；这些是几何/呈现证据，不等同真人审美评分。
- `node --check web/pet-companion.js`、`git diff --check`：通过。

## 冻结发布与线上核验

- 受管候选 `.dev-run/companion-visual-quality-20261206/candidate`，849 文件、3 个目标变化、846 个非目标 SHA 不变；preflight、生产解释器的候选 import、候选生成 UI 与视觉完整页、原拖动回归通过。
- `scripts/publish_companion_visual_quality.py apply`：published，旧 run `1c2bd7767944426ab72301170d149416` → 新 run `e65db581049d45d8857a8704504e1df9`；18 个私有库备份，自动回退启动 0。
- 官网完整页四屏宽检查通过；公网 JS/HTML 200 且 LF 归一 SHA 与工作区相同，`/api/ready` 200，匿名 POST `/api/companion/prepare` 401。

### 上线后输入门禁补发

- 发布后审查发现 `/api/companion/prepare` 曾在检验解压像素上限前 `image.load()`；补充“先读头部宽高、拒绝超过 1600 万像素，再解码”。合成 5000×4000 高压缩 PNG 用例确认被拒；专项仍 11/11 通过。此项只改 `src/server/routers/companion.py`，未改变图片生成或 UI 合同。
- 限定候选 `.dev-run/companion-visual-guard-20261206/candidate`：849 文件、1 目标变更、848 非目标保持。首次 preflight 因公网就绪短暂不可用退出（未 apply、未切服务）；本机/公网 `/api/ready` 随后均 200，重试 preflight 通过。受管 apply 成功：旧 run `e65db581049d45d8857a8704504e1df9` → 最终 run `d03721054582457cbe734ad0e3e230e6`，18 库备份，回退启动 0；最终公网 ready 200、匿名 prepare 401、线上后端源 SHA 匹配，公网完整页四屏宽通过。

## 边界、后续与回退

- 未取得用户浏览器 localStorage 中的实际头像原图，不对其进行暗中读取、迁移或覆盖；用户应主动在形象窗口执行“优化已保存形象”，预览后应用。真实照片相似度、模型输出审美和真实背景能否被此保守算法去除尚无自然人验收。复杂背景需要专业分割模型或多帧/分层资产流程，当前只是静态透明立绘加轻量整体动效。
- 已保存立绘如被用户主动更新，服务端代码回退不会恢复其浏览器历史数据。若需撤回最后一次单文件补丁且 run/manifest 仍精确匹配并确认无生成在途，先执行 `scripts/publish_companion_visual_guard.py rollback`；随后仅在前一发布 run/manifest 重新成为当前版本时可执行 `scripts/publish_companion_visual_quality.py rollback`。两次发布前各 18 库备份保留。外部生成额度不会因回退退还。
