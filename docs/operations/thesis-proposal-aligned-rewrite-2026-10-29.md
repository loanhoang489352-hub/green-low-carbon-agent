# 开题原框架论文初稿重写与验收记录

日期：2026-10-29。依据用户纠正：“按照开题报告的框架、参考文献用其中七十多篇、结构用开题结构、以实际项目内容填充实验，篇幅大于65页”。先读PROJECT_MEMORY、既有论文设计/实施及当前项目记录，再写[本轮设计](../design/thesis-proposal-aligned-rewrite-2026-10-29.md)。本版替代此前35页、22条文献稿，旧文件保留作历史，不能继续把旧稿视为符合本次要求的交付。

## 实际改动

在`docs/research/thesis-rewrite-20261029/`重新提取原开题55个编号标题和73条参考文献。并行重写第1—2章、第3章和第4章，主任务完成第5章、摘要、整合、结论校订及格式。新稿题目《基于消费者偏好建模的绿色智能体设计与实现》，六章及全部编号小节保留，只有“绿绿色”重复字更正。4.2.2、5.2.1和5.3.3均保留原标题，正文分别说明设计模型与实现、合成试验与正式受试者设计、阶段组件验证与行为效果的区别。

产物位于`output/thesis-rewrite-20261029/`：可编辑DOCX、同源PDF、Markdown与引用键源、73条BibTeX、5图PNG/SVG、目录逐项对照、文献原条目与核验记录、实验说明与JSON、质量检查、SHA256清单和ZIP。Word最终导出86页：前置5页、六章正文77页、参考文献4页；正文65,697汉字（不含摘要、参考文献）。正文小四12pt、20pt固定行距、A4，未以放大字体或空白凑页。14表、5图、19个原生OMML可编辑公式、1份可更新目录。

开题73条全部保留原顺序并引用。题录核验台账区分24项原始出版/机构记录、15项预印本摘要、1项机构原文PDF、1项机构摘要、2项同文预印本但会议字段待核、2项明显冲突和28项未完成原刊逐字段核验。不声称73篇全文精读或全部字段查证。7项整理保留原条目/理由，p11/p12原刊冲突、p32页码、p66年份、p67会议版作者顺序与p70会议字段仍单列。不用旧稿22篇替换。

复用首阶段已发现、静态安装的21个项目级技能及既有nature/PaperSpine能力，本次未重复安装、未执行外部写作服务、未上传论文。实际写作采用证据与论点映射、研究写作、自然表达、引用核对、Word结构和图表方法；未强行运行全部审稿、选刊和定时流程。完整来源/固定提交见交付技能记录。唯一新增文档工具依赖为隔离到本轮`document-deps/`的latex2mathml 3.78.1，用于LaTeX→MathML→Office原生公式；没有修改应用依赖。

## 新执行的隔离实验

预建独立data/temp目录，设置DATA_DIR、TEMP、TMP、LLM_MOCK=true、HF_HUB_OFFLINE=1、TRANSFORMERS_OFFLINE=1，使用项目Python3.14.3、pytest9.1.1：

```powershell
./.venv/Scripts/python.exe -m pytest tests/test_context_pack_logic_20261023.py tests/test_tool_runtime_logic_20261023.py tests/test_profile_evidence_logic_20261023.py tests/test_profile_domains.py tests/test_p4d_stage_prompts.py tests/test_rag_reranker.py tests/test_rag_evidence_contract.py tests/test_energy_no_hallucination.py -q --basetemp D:/green-agent/.dev-run/thesis-rewrite-20261029/pytest --junitxml docs/research/thesis-rewrite-20261029/experiment-tests.xml
```

187项：186通过、1失败、0跳过、0错误，17条datetime告警，终端15.93秒（XML suite15.674秒，均非在线性能）。八组分别19、55、26、35、4、12、2、34，阶段组3过1失败。唯一失败为`test_chat_enhanced_injects_strategy`静态检查只看包装方法字符串，实际合并位于其调用的实现函数；存在提前返回分支，既不能判整个机制缺失，也不能据此证明所有路径有效。失败保留，未改业务代码或测试凑全绿。12项重排只证明配置/禁用原序/失败回退等，2项RAG接口为静态检查，34节能守卫为确定性输入规则，不替代自由问答语义分数。

补充执行`probe_stage_preferences.py`，全合成账户、无LLM/网络：五阶段形成5个不同提示（422/408/413/421/404字符），建议入口只有3种不同列表；通用建议先填满截断额度。重复节能主题输入兴趣分数0.3→0.6→约0.9，观察1/2/3，新进程读取一致，另一账户独立更新且不改变前者。6个源码SHA、原JSON与脚本保存。分数不是贝叶斯后验或学习准确率，探针不是自然人行为效果。交付适配脚本只改目录发现和新运行文件名，未重复执行适配版。

原100项与本轮存在重叠，不相加；10月22/28/29各版回归按日期和范围单述。最终稿补入当前操作记录所载34文件发布和追加地图出口修复，以及1166通过/5跳过/6版本合同排除的最终组合，不把排除算通过。本论文工作没有执行这些发布。

## 文档验证

生成器为`build_thesis.py`；`export_word.ps1`启动独立隐藏Word16，更新目录并导出PDF。捆绑LibreOffice不可用，采用Word导出再以捆绑Poppler90dpi逐页渲染，没有调用在线转换。Python/Poppler均使用Codex捆绑绝对路径；项目venv只用于应用实验。

```powershell
python docs/research/thesis-rewrite-20261029/build_thesis.py
./docs/research/thesis-rewrite-20261029/export_word.ps1
python C:/Users/25034/.agents/skills/paper-spine-audit/scripts/word_guard.py output/thesis-rewrite-20261029/论文初稿_开题框架修订版.docx --markdown --output docs/research/thesis-rewrite-20261029/word-guard.md
pdftoppm -png -r 90 output/thesis-rewrite-20261029/论文初稿_开题框架修订版.pdf docs/research/thesis-rewrite-20261029/verified-page
python docs/research/thesis-rewrite-20261029/prepare_delivery.py
python docs/research/thesis-rewrite-20261029/compare_renders.py
python docs/research/thesis-rewrite-20261029/finalize_package.py
```

三位协作者本轮可直接访问本机工具，实际分别逐页看1—29、30—58、59—86页原图，和上一阶段仅摘要审阅的边界不同；仍不是外部专家或同行评审。主任务复查前置、图表与公式。发现英文摘要溢页、参考文献稀疏尾页、封面继承蓝线，均修正。方法复核纠正重排过度表述、同日发布状态及引用片段仅在自称判断时移除的具体范围。最后导出与已目视版逐页PNG比较，变化页另复检。Word Guard PASS；55标题、73引用、19公式、14表和5图结构一致。

最终86张逐页PNG对比只有第1页封面和第49页门控精确表述变化，主任务重新看原图确认两页完整；其他84页与三位协作者已目视版本逐字节一致。Word Guard最终PASS；PDF文末编号1—73连续，正文1—77与目录一致。29文件ZIP共3,246,717字节，结构检查与ZIP CRC均PASS，清单SHA及结果见`package-verification.json`。归档SHA256为`073f94f0001a96d7c9960ed6e7fa1369185be4ebe6edc9221d2a160fd1b81c26`；DOCX为`9ed9cd6c77ddf09159ed02b9b0fc9d243325dfc1cb73d0fbe2e1721bea2c4e99`，PDF为`60c1a587771cc60e8b21a90f66934f465901a7545f166ef5880d8693e0278d8e`。独立QA记录见本轮research目录。原附件和旧稿均未覆盖。

## 部署、限制、回退和下一步

打包后独立读取ZIP内清单并对其中28个内容文件逐个核对SHA256，全部通过；加清单本身共29文件。已请求右侧PDF预览，工具返回queued，不据此声称预览已实际显示。

本轮仅编制论文及运行隔离研究验证；未改应用源代码、测试、检索参数、数据库或部署配置，未读取真实用户生产原始对话，未重启/部署/提交Git。没有自然人招募、独立未见语义准确率、实际减排或节能收益，正文与辅助说明均保留。学校正式模板未提供，采用通用硕士版式。20题先导审阅流程没有绕过；下一阶段按正式模板、题录疑点、独立语义题库及自然人研究补证据。

回退边界为本轮新增research/output目录；保留原附件、原35页稿和其他任务改动，本轮未执行删除回退。应用继续变化时，本稿实验只代表记录中的源码哈希与日期，不自动成为最新版本测试。
