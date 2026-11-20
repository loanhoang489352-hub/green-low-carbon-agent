# 断线恢复后的显式停止：loop35 实现与验证

2026-11-03，Asia/Shanghai。**本轮局部已设计、已实现、本地候选及真实localhost HTTP已验证；未独立审查、未真实浏览器布局验收、未部署。11项仍未完成。** [设计](../design/agent-recovered-run-cancellation-loop35.md)、[结果](evidence/architecture-loop35/cycle35-result.json)、[证据SHA](evidence/architecture-loop35/evidence-sha256.json)。

## 实际行为

原命令GET同只读事务中，只有本人claimed命令与running Run同epoch、scope有效、新取消表存在时提供小型v1 cancel_ref与严格布尔cancellation_requested。已知退出、未绑定、终态、旧表或epoch不一致不提供控制引用；坏意图固定不可用，不回填/修复/回放。没有新增schema；Run/command旧hash及产物验证保持。

用户显式查看上一轮的pending结果后，面板可显示“请求停止上一轮”。点击先重新GET同不可变command handle，只对仍pending、未requested且完全一致的Run/cid引用POST原取消接口两个字段；旧服务器/helper、终态、已requested、404、坏或变化引用均不发取消。引用仅RAM，绑定owner/nonce/identityEpoch，sessionStorage仍只有原owner/command_id/schema，不存正文/定位/Run。身份重置/新会话/历史切换沿原清理逻辑；迟到GET/POST/401不触碰新身份或新nonce。

requested明确等待已有执行边界，只有精确目标且Run cancelled的ack才显示确认取消，不冒SDK强杀或已存内容回滚。丢回执保留待核对nonce，不自动重发取消/聊天/模型；重复点击不重发。固定文案用textContent。原活动job停止路径、登录/历史和ChatCommands创建/存储实现保持；仅新恢复控制及对应资源版本变化。

## 失败与验证

- 修前2反例均失败（pending无引用、helper无严格codec），初实现2过。首次扩展35项33过2失败：一个测试绕开正常render直接替换nonce后多断言按钮已隐藏，产品实际已正确零请求，冻结后修正测试只验旧handle无权发请求/存储保留；另一项本机socket被沙箱WinError10013拒绝。按正常工具机制获本机测试权限后重验，没有跳过真实HTTP或换假session，两个原失败与来源均保存。
- 最终35项专项通过，9.71秒：RO/query_only及写拒绝守卫、旧表/未绑定/错epoch/终态、已知退出分支（仅该一分支受控，其他用真实lease）、坏意图不泄漏/不修复；17组Node原恢复函数+最小DOM及8组严格回执反例，包括双击、同目标重核、身份/nonce/token变化、迟到401、丢回执、旧helper和无业务回放。Node合同不是实际浏览器、布局或地图SDK验收。
- 新增实际localhost临时端口原_dispatch与真实AccountManager隔离注册/login/link/session：无/坏token401、他人404、额外字段/bool run_id400、本人GET引用、POST幂等/no-store；受控模型用Event暂停，HTTP requested时worker仍在等待，释放后合作式JobCancelled、Run/command cancelled、final snapshot无新提交，再POST才ack。冷HTTP handler访问agent或LLM key即失败。测试socket只允许127.0.0.1该临时端口，数据库全在临时隔离目录；0真实provider请求，不是生产8001。
- `.venv/Scripts/python.exe .dev-run/architecture-loop35/run_candidate.py`：actual-release明确65源（36新增含2evaluation）/75模块，**2092项=2088通过4跳过，99次既有utcnow警告**，XML计时343.855秒。230项相关从同最终XML抽取，不另跑/重复加数；本轮35新，loop新累计1262。原8类39基础合同通过，11模型/10工具admission、65受控传输仅该门禁计数，**release_eligible=false**。
- 4冻结输入对上loop34、其余61累计源保持SHA；原取消模块函数AST、commands只读方法外AST、客户端create/存储文本及HTML恢复区/按钮/version/identity reset以外文本保持。65目标与harness/spec/test来源绑定，dirty energy/policies及因子/KB排除，未整包混入。没有新产品变化/失败理由，不重复已过整套。

证据：[修前](evidence/architecture-loop35/baseline-tests.xml)、[首35项失败](evidence/architecture-loop35/first-expanded-tests.xml)、[专项](evidence/architecture-loop35/final-focused-tests.xml)、[候选XML](evidence/architecture-loop35/candidate-tests.xml)、[相关](evidence/architecture-loop35/related-from-candidate.xml)、[兼容核对](evidence/architecture-loop35/compatibility-check.json)、[门禁](evidence/architecture-loop35/task-gate-report.json)、[限定源](evidence/architecture-loop35/candidate-sources.json)。本轮只有root合同/人工差异检查，无新增子agent或独立审阅，不将原套其他HTTP冒新会话验收。

## 部署、地图与下一步

没有生产迁移/发布/重启/配置或网络改动；原release、greenagent.top、data-prod、8001、命名隧道保持。回退本轮4来源及资源版本，保loop34取消意图/表及已存内容，不删除数据或重做业务。此局部可验证不等于整项Run恢复/所有等待即时感知/保留删除/跨库交付/全部引擎能力；新的取消按钮尚未上线。

动态地图仍等待此前请求的安全登录控制台标签，未重试或切通道绕过URL安全终止，未新验SDK，未修复上线。[地图中断](map-dynamic-restoration-interruption-2026-11-03.md)。旧4次模型额度未复用，检索/Jev20题先审、真实测量依赖保持。继续A03可恢复交付/保留或A11已记录的旧延迟/验收缺口等独立工作；安全控制台上下文就绪后优先接续地图。11项和automation ACTIVE。
