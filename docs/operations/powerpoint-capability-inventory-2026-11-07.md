# 本机 PowerPoint 能力盘点（2026-11-07）

## 范围与依据

用户询问当前能操纵本机 PowerPoint 的 skill、MCP 和插件。本轮仅查询能力、技能文件与连接状态，不安装插件、不连接文档、不操作 PowerPoint、不修改应用或部署。

## 观察结果

- 会话技能目录提供 computer-use:computer-use；其 SKILL.md 说明通过 Windows UI Automation、输入与截图控制 Windows 应用，使用 @oai/sky。会话同时暴露 mcp__cua_repl UI 自动化工具。本轮未执行桌面自动化，未实测 PowerPoint 窗口。
- Codex Document Control 的工具协议支持 powerpoint surface。实际调用 list_document_sessions(surface=powerpoint) 返回 executors=[]，当前未发现已连接 PowerPoint 文档会话。支持协议不等于已连接或已验证可执行。
- presentations:Presentations 可读取、创建、编辑演示文稿，按目标交付 PPTX 或演示文稿页面；并非桌面窗口控制本身。
- office-academic-skill 提供中文学术 PPT、模板保留、可编辑 PPTX、讲稿和排版检查；说明 Windows 安装 PowerPoint 时可使用 COM 克隆、导出与检查。本轮未探测 COM 或 PowerPoint 安装状态。
- nature-paper2ppt 提供论文到中文学术 PPTX 的完整生成与质量检查流程；并非独立的桌面控制接口。
- plugin_management.search_plugins(query=PowerPoint, limit=6) 仅返回未安装的 SharePoint；未发现独立 PowerPoint 专用插件。该检索非完整目录，不据此断言所有插件不存在。SharePoint 的文件连接能力不等同本机 PowerPoint 控制。
- 对用户级 config.toml 仅检索 mcp_servers 段标题，观察到 node_repl；未观察到独立 PowerPoint MCP 配置。此结论限定于已检查配置及本会话工具。

## 验证、限制与下一步

只读技能文件与 rg 配置段标题检索成功；针对不存在的项目 .codex 目录的一次检索返回路径不存在，随后改为用户级配置检索成功。未运行产品测试、未修改 PPTX、未安装或配置任何集成。连接检查为本轮时点状态。后续实际编辑时按任务选择电脑界面控制、已连接文档接口或文件/COM 工作流，并先记录具体设计。无产品变更，无需产品回退。
