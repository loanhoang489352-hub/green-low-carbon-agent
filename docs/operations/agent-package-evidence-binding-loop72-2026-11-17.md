# 第72轮：技能与插件的验收版本绑定

状态：已设计、已实现、已验证、已部署。关联A11能力验收及A09版本证据的局部切片；11项整体仍未完成，心跳继续。

## 问题与实现

先写[设计](../design/agent-package-evidence-binding-loop72-2026-11-16.md)，再修改 `src/evaluation/agent_stage.py`。旧版只绑定主源码、网页、配置及知识库，独立 `skills/` 和 `plugins/` 变化未让旧验收证据失效。当前发布包已有报告脚本、技能说明、参考材料及插件入口，存在实际依赖遗漏。

存在的两个包目录现进入application摘要，skills保守进入prompts摘要。保持v2字段及评分规则，旧项目可无这两个目录；目录出现、删除或文本资源增删改使旧证据失效。覆盖现有py/js/cjs/mjs/html/css/json/yaml/yml/md/txt类型。隐藏目录、隐藏文件及缓存剪枝，跳转路径拒绝；读取源码字节，不执行技能或插件。

独立复查发现Python 3.14的exists/rglob会吞部分权限错误，可能把不可扫描目录当缺失或为空。补设计后改用lstat与显式scandir，只有FileNotFoundError表示可选目录不存在，其余枚举/读取错误拒绝。最终AST核对仅 `_file` 和 `source_binding` 改变，evaluate评分函数保持。

## 可复核测试

全部合成数据、空env、离线环境；主测试进程审计为数据库连接0、越界尝试0、网络尝试0。CLI子进程只调用静态验收入口，未加载agent、模型或地图。

|阶段|结果|说明|
|---|---|---|
|实际旧源before|36项中33失败、3通过|复现包修改仍接受旧证据及路径未检查|
|首候选after|112通过|初步包绑定与76项旧门禁回归|
|权限审查反例before-permissions|10项中8失败、2通过|初版仍把扫描异常当空包；保留失败|
|最终final|132通过、0失败/跳过|56项专项与76项旧门禁；正常、边界、异常、CLI路径|
|发布工具演练|8通过|成功、半途复制失败、验证失败、源/非目标/身份变化拒绝、未知SHA禁止覆盖回退、重复尝试拒绝|
|实际release新进程|5项通过|当前证据接受，skills/plugins变化拒旧证据，更新后重新接受；始终release_eligible=false|

专项覆盖九类文件的添加/修改/删除、缺目录和空目录兼容、目录变文件、隐藏及缓存排除、六类重定向模拟、目录根及嵌套枚举打开/迭代中断、可选目录stat和文件读取失败。符号链接用确定性resolve模拟，不冒称执行了真实Windows链接权限测试。

期间另一次名为release的112项中间运行在重建尚未结束时启动，未采用为发布证据。该结果保留；最终在候选重建和测试更新完成后独立运行final的132项。没有将多次重复测试相加。

发布工具独立审查还指出验证子进程的assert可能受PYTHONOPTIMIZE影响。apply之前已全部改为显式条件异常；实际 `-O` 正确SHA通过5项，错误SHA退出1并报source SHA mismatch，没有生成成功回执。

主要命令（项目目录，使用项目虚拟环境）：

```powershell
.venv\Scripts\python.exe -B -X utf8 .dev-run/architecture-loop72/run.py before
.venv\Scripts\python.exe -B -X utf8 .dev-run/architecture-loop72/run.py before-permissions
.venv\Scripts\python.exe -B -X utf8 .dev-run/architecture-loop72/run.py final
.venv\Scripts\python.exe -B -X utf8 -m pytest .dev-run/architecture-loop72/test_publish.py -q -p no:cacheprovider --basetemp=.dev-run/architecture-loop72/publisher-pytest --junitxml=.dev-run/architecture-loop72/publisher.xml
.venv\Scripts\python.exe -B -X utf8 .dev-run/architecture-loop72/publish.py prepare
.venv\Scripts\python.exe -B -X utf8 .dev-run/architecture-loop72/publish.py apply
.venv\Scripts\python.exe -B -X utf8 .dev-run/architecture-loop72/finalize.py
```

原before是当时36项测试快照，现专项已扩展，重跑不能仅凭文件名期待同一计数；归档JUnit和实际源码SHA才是原结果。before-permissions使用中间SHA，最终使用最终SHA。

## 限定发布

2026-11-17 08:48:46（北京时间）通过正常require_escalated自动审批后，仅更新现有release的 `src/evaluation/agent_stage.py` 及manifest对应项。没有整包发布。

- release：`20261115-005155-d2e329`，最终804份清单文件。
- 旧源SHA：`dc9cec01300678e8699082d7282ad0378c1ef8a3f94f1a2b7f004bf656f890f0`。
- 新源SHA：`f9181839a792e3b3fa57e584b1a5a48e0d864bdca97b70ceb877f76955a84294`。
- 新manifest SHA：`65da20c962eb7cff8c17c7e08f486f52c85d0559dea8e61f5df32837935d63e4`。
- 备份位于 `.dev-run/architecture-loop72/publication/source.before.py` 与 `manifest.before.json`；SHA已核对。失败只恢复已知本次SHA，遇未知修改拒绝覆盖。实际回退0。
- 发布基线由801重建到804，包含另一已授权专项的14个非目标变化（其中3个新增）；本轮803非目标SHA全部保持，5个配置/指针/控制器保护项保持。
- run `c858afa9b019435fbe9e5f159ee8a059`、应用/监督器/隧道身份及server2/tunnel0计数保持。本轮重启0、数据库写入0、模型/地图新请求0。

静态导入核对：直接入口为 `scripts/eval_agent_stage.py`，服务、技能及插件运行路径未导入该离线模块，因此无需重启网站。发布后在新进程中直接导入实际release文件，对隔离合成目录执行5项验证，记录真实加载路径和SHA。此为已发布验收入口的生效证据，不冒称新增官网聊天效果或实际模型质量测试。

后续心跳接续归档时，旧归档脚本要求服务身份一直等于发布时，因隧道身份已变化而拒绝执行。只读核对显示原run/监督器14548/应用35620仍相同，隧道已由35632变为10156、隧道计数0→2，状态running；本轮没有调用服务控制，不推断这段期间变化的原因。目标/manifest/803非目标仍相同。归档改为分别记录发布当时的核验和稍后状态快照，不重复发布、不把当前隧道身份写成发布时保持不变；首次归档拒绝如实保留在本记录。

## 证据与未完成项

[证据总索引](evidence/architecture-loop72/summary.json)、[最终132项JUnit](evidence/architecture-loop72/final.xml)、[发布回执](evidence/architecture-loop72/result.json)、[实际加载验证](evidence/architecture-loop72/deployed-verification.json)、[证据说明](evidence/architecture-loop72/README.md)。源码前后、差异、隔离报告、重建清单和发布工具均归档；没有生产数据库、密钥或用户原始材料。

绑定仍是文件快照，不提供恶意并发替换的原子保证；只覆盖明确文本类型及仓库包，data下安装包不属于此次扫描。skills进入prompts不表示每个SKILL.md均直接注入主提示词。基础合同仍输出release_eligible=false；独立任务质量、真实服务预算/载荷审批、已启动SDK的合作式停止、完整Run恢复闭包及自然人效果材料仍待完成。本轮不更改模型、阈值或排序，不关闭11项loop。
