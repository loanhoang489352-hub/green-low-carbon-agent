# 技能市场可审阅文件浏览

日期：2026-11-15。用户要求市场可点开查看技能中的各文件，并联网比较实际市场。先核对现有catalog去重/详情/安装合同，保留现有安装、审计、候选确认及其他dirty代码。当前实际release 20261115-005155-d2e329、新run00516b9...。

## 调研与现状

Agent Skills规范定义目录中SKILL.md及scripts/references/assets等文件，不能仅靠名称描述认定完整技能包。skills.sh官方API提供完整文件树与contents/hash；ClawHub官方API有版本与path的file端点及有界UTF8预览。参考：https://agentskills.io/specification 、https://www.skills.sh/docs/api 、https://github.com/openclaw/clawhub/blob/main/docs/http-api.md 。仅检索公开文档，不接入需新Vercel身份的API，不后台安装或执行第三方技能。

本项目现有详情只展示元数据，没有列文件/读文件端点。拟第一批实际实现：点开卡片→来源/版本→文件目录→原文只读预览，默认SKILL.md；显示大小、相对路径和文件SHA。保留合并目录的各来源，不因同名误读其他版本。远程未下载来源明确不可本地预览，并提供可验证的GitHub源链接，不伪造已缓存内容。

## 读取合同

新增登录只读GET /api/skills/files?entry_id=...&origin_id=...以及GET /api/skills/file?...&path=...&sha256=...。entry和origin均由既有catalog的真实合并来源解析，不能让客户端指定绝对root。local仅项目skills与.agents/skills下已列包，installed仅市场installed根下当前安装记录，builtin仅受限skills模块实际定义文件；有local包的内置别名可选择真实包文件。每个源单独标版本，不把目录改名当跨版本浏览。

拒绝路径穿越、绝对路径、反斜线/盘符、符号链接/NTFS junction、隐藏密钥/环境/缓存路径；不暴露绝对服务器位置。只列技能包文件，不将.env、凭据、数据库、.git变成市场内容。限制256文件/512扫描节点/8层、单预览128KiB，二进制/超限显示元数据及原因，不截半个文本伪装完整。读取必须匹配目录列出的SHA，文件被更新/删除返回409/404；明确刷新，无跨版本悄读。遍历/读取异常产生可读错误而不是空市场。

## 前端与验收

详情内增加文件区、来源按钮、树形相对目录、pre/code原文（textContent，绝不执行或innerHTML渲染技能内容）；显示加载/错误/空包/远程不可用/目录截断。默认SKILL.md，否则首个可预览文本。关闭/切技能/切来源/切文件/账号变化后迟到响应无权写入，保留键盘/Escape/焦点及移动端滚动。已有功能不因文件失败而失效。

测试正常本地/已安装/内置/合并、目录嵌套与UTF8、版本变化、路径穿越、别源错误、符号链接/大小/文件上限/二进制/无登录、404/409/网络错误、内容XSS/竞态/双宽度。全部合成隔离数据，无生产账号写入，不调用模型/地图。通过后以实际release限定新增模块+路由+JS+资源版本四文件及manifest，备份/SHA/回退、保护其他文件与域名/data/8001/隧道/网络，按现有受管预算发布，写operations/PROJECT_MEMORY/台账。理论使用核对和REA范围另记事实，不擅启用新行为参数。
