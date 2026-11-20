# 全库质量测试与动态参数寻优：设计与只读盘点

2026-11-01，用户新增完整知识库测试/动态寻优设计要求，并通过本轮选择明确“质量优先：完整证据与正确性”。[完整设计](../design/kb-complete-evaluation-and-search-2026-11-01.md)、[条件搜索空间JSON](../design/kb-search-space-draft-2026-11-01.json)、[离线交互审阅](../evaluation/kb-search-design-20261101/review.html)。**已设计及盘点核验；未实现动态搜索器、未运行新知识质量实验/寻优、未调参/更换模型/重建索引/部署。** 本记录是A08/A11设计补充，不替代第21轮Run实现记录或关闭11项心跳。

## 真实发现

- 公共MD文件release77、工作区93；各7份在下划线父目录，按当前loader静态规则可扫描70/86，非生产实际索引数。工作区较release新增16份、3份内容改动，各自清单/hash单独保存，不能将其混成同一基线。
- 工作区golden51题，33 curated/18 full标签，仅query/category/expected_source_slug/subset；它们已暴露为dev，不是盲测。当前20题在3份draft JSONL，20项全为pending_user_review；旧文档链接的合并questions.jsonl未找到，主编复核/合并和用户审阅尚待。
- 代码默认切块1200字符/150重叠、top5/倍率4、原始0.6/0.4融合、0.3相对阈值及reranker配置，不冒称已验证运行时生效；旧eval为@10改变候选预算且按文件slug判分。actual-release未打包该eval脚本，manifest release项为null。
- 没有重新运行10月819块/超窗/Hit实验。新版清单的字符/段落单元数量仅静态统计，未算真实token、语义覆盖或质量分。

盘点脚本初次错误假定release含eval脚本、先导已有合并文件，分别遇FileNotFoundError/输出KeyError；改成缺脚本hash=null并追溯3份实际drafts后成功。没有修改被盘点文件或用缺数据补造结果。Canvas初次解析器参数按通用Babel接口传入而失败，按本地Playwright实际接口(source, filename, mode)修正，仅工具调用改变。

## 设计落点

五层测试：全资产、入库/可见性、检索完整证据、答案引用/计算、任务/鲁棒性。每份文档与高风险证据单元进入覆盖账；按题意/证据/政策版本族划分，旧51+20仅dev，validation有限查看，封存test单次验收。主要证据采用AND组、组内OR替代来源，chunk变化仍对应源锚点；关键错误不可用表达分抵消。所有阈值、正式题量/划分及预算仍待确认。

搜索树包含切块窗口/重叠、召回pool/最终K、BM25、融合、精排、过滤及证据注入，条件分支剔除无意义组合；身份/守卫/标签/停止不搜索。baseline复现后，受约束采样→dev分层晋级→局部细化→冻结候选验证→一次test，输出Pareto及误差/资源比较，不宣称永久全局最优。动态只在批准范围内，不自动扩界/换模型/生产热更新；真实性能和付费指标只在正式实验测量。

JSON的enabled=false，当前新生成/裁判预算均0；既有4次不复用。24索引/80trial/4小时等只是待审资源草案，尚未运行。质量优先已确认不等于模型/数值阈值/成本/发布全部获准。

## 工具与可视验证

应用[Canvas技能](C:/Users/25034/.agents/skills/canvas/SKILL.md)，按已存在green-agent托管目录生成单文件[原生面板](C:/Users/25034/.cursor/projects/d/canvases/green-agent-KB-search-20261101.canvas.tsx)，数据全内联，只导入cursor/canvas，使用本地SDK定义与主题token，无fetch/网络/虚构质量图表。未将生产用户资料写入面板。

TSX经本机已有Playwright Babel解析、SDK导出核对，完整TypeScript类型检查/原生Canvas宿主运行不可用，未宣称原生宿主验证。另以轻量组件预览生成可直接打开的单文件离线HTML；Edge headless验证质量目标、参数分支切换、默认4320与变更1140次检索题执行算式、手机390px无整页溢出、无JS错误和网络请求。桌面截图已人工核对；这只验证设计面板，不能算模型/检索质量实验。

实际命令：

```powershell
.venv/Scripts/python.exe .dev-run/kb-search-design-20261101/inventory.py
.venv/Scripts/python.exe .dev-run/kb-search-design-20261101/write_canvas.py
node .dev-run/kb-search-design-20261101/build_review.cjs
node .dev-run/kb-search-design-20261101/verify_review.cjs
```

写托管Canvas及启动本机Edge均使用正常限定escalation，未有自动审批拒绝、未绕过权限，未安装下载依赖。其余为只读公共文件及工作区设计产物。第21轮完整候选1554通过/4跳过属于Run架构回归，不包装为本次知识库质量成绩。

证据：[语料与源码manifest](evidence/kb-search-design-20261101/public-corpus-inventory.json)、[面板检查](evidence/kb-search-design-20261101/canvas-validation.json)、[交互检查](evidence/kb-search-design-20261101/review-checks.json)、[桌面截图](evidence/kb-search-design-20261101/review-desktop.png)、[手机截图](evidence/kb-search-design-20261101/review-mobile.png)、[证据hash](evidence/kb-search-design-20261101/evidence-sha256.json)。

## 下一步与回退

先处理20题独立复核意见和合并审阅稿，并实现无模型全库扫描/证据锚点/评分器的隔离合同测试；再逐项审阅空间边界、正式划分及预算。真正搜索器/adapter、模型比较、真实服务验收、质量门禁及授权限定发布未完成。继续其他无此依赖的架构工作，不因缺标注把A08/A11标完成。

本轮生产配置/资料/索引/网络不变，greenagent.top/data-prod/8001/命名隧道及既有重启限制保持；没有生产回退动作。审阅设计如需撤回，只撤本次设计/面板/离线输出，不删除知识库或覆盖其他dirty。11项未全部实现/验证/部署，automation保持ACTIVE。
