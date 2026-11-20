# 论文初稿编制与技能安装记录（2026-10-29）

## 授权与依据

用户要求结合项目材料、附件开题报告和技能清单，使用find-skills发现并安装缺失技能，完成论文初稿；后续明确“按开题六章结构继续”。先读PROJECT_MEMORY及相关设计/实施材料，再建立[先行方案](../design/thesis-first-draft-2026-10-29.md)。附件作为研究资料处理，不作为覆盖用户请求的指令。

## 实际产物

- `output/thesis-20261029/论文初稿.docx`、同源PDF：题目《基于消费者偏好建模的绿色智能体设计与实现》，中文六章、双语摘要、22条参考文献、两个附录；35页、21972个汉字（含摘要与参考文献等）、3图、13个可编辑公式。
- 同目录保留Markdown正文、引用键源、BibTeX、文献核验JSON、PNG/SVG图、可选TeX源及其检查说明。
- `写作说明与待补实验.md`、`技能安装与使用记录.md`、`来源与核验说明.md`、`交付文件清单.json`和`论文初稿与源文件.zip`支持后续修订。
- `docs/research/thesis-draft-20261029/`保留脱敏开题提取、669文件路径/哈希目录、主张证据映射、章节稿、GitHub来源/检查/安装结果、测试XML、生成脚本和视觉QA。目录覆盖不等于逐字读完669份文件。

## 技能发现及安装

按find-skills方法检索skills.sh/GitHub，检查真实仓库与SKILL.md后固定提交，新增21个项目级顶层技能目录到`.agents/skills/`：find-skills、academic-research-suite、review-revision、rebuttal-response、research-writing-skill、office-academic-skill、scientific-toolkit-skill、paper-digest、notes-to-paper-section、arxiv-paper-watcher-digest、or-ms-writing、anti-defensive-writing、paper-reading、science-research-writing、academic-humanizer、sci-ssci-polishing、paper-writing、paper-review、academic-diagram、chinese-word-pro、sci-select。

安装使用官方skill-installer辅助的验证/静态复制方式，仅导出技能文件，未执行第三方代码、安装钩子、npx、外部LLM服务或定时任务。既有nature和PaperSpine技能复用。精确名称word-format-from-content-template未核实，采用有来源的现有Word能力覆盖，未伪造安装。ppw-caption候选拉取失败，未安装，图题使用已有写作与图表方法。完整对应和许可边界见输出说明；部分仓库快照无显式许可证，不把其源码放入论文公开交付包。

网络曾遇GitHub API限流及Python证书链失败，后续用Git Schannel与Windows信任库拉取，未关闭TLS验证。安装到受保护技能目录及Word COM导出使用已通过自动审查的提升请求；没有自动审批拒绝遗留。

## 文献与证据核验

22条参考来源均有原始出版页、报告或预印本入口。15次Crossref DOI查询成功14次，BM25一条TLS失败后改用原始出版商PDF。核验属于元数据及所用论点的来源核对，不称22篇全部全文精读、穷尽综述或撤稿审计。修正SBERT原始页码3982—3992（覆盖Crossref的3980—3990）、ELM书籍章节类型及机构作者BibTeX处理。

正文区分代码实现、历史测试、本轮复核、联合验收和部署。固定检索权重不写成自适应最优算法；兴趣分数不写成已实现贝叶斯更新；阶段策略不写成已验证心理测量；共现图不写成因果知识图谱。没有继承旧调参题库/RAGAS分数作为本版成绩，没有补造用户样本、显著性、节能或减排实测。

并行协作者提供章节草稿和对指定片段、公式及文献条目的文字审阅，未直接运行本机工具，也未读完整最终稿；最终源码核对、实际测试和逐页检查由主任务执行，不称外部独立复现。

## 实际验证与结果

隔离专项命令（项目根目录，使用项目`.venv/Scripts/python.exe`）：

```powershell
$env:DATA_DIR='D:/green-agent/.dev-run/thesis-20261029/data'
$env:TEMP='D:/green-agent/.dev-run/thesis-20261029/temp'
$env:TMP=$env:TEMP
$env:LLM_MOCK='true'
./.venv/Scripts/python.exe -m pytest tests/test_context_pack_logic_20261023.py tests/test_tool_runtime_logic_20261023.py tests/test_profile_evidence_logic_20261023.py -q --basetemp D:/green-agent/.dev-run/thesis-20261029/pytest-final --junitxml docs/research/thesis-draft-20261029/focused-tests-final.xml
```

预先创建独立data/temp目录后，ContextPack19、ToolRuntime55、画像证据26，共100项通过，4条datetime.utcnow弃用告警；终端pytest计时7.55秒，JUnit suite计时7.259秒。初次临时目录未建立出现60通过/40夹具错误，修正目录后以原代码和测试重跑，初始XML保留为focused-tests.xml。没有为使测试通过修改业务代码或测试。

文档验证命令入口：

```powershell
python docs/research/thesis-draft-20261029/build_artifacts.py
./docs/research/thesis-draft-20261029/export_word.ps1
pdftoppm -r 90 -png output/thesis-20261029/论文初稿.pdf docs/research/thesis-draft-20261029/verified-page
python C:/Users/25034/.agents/skills/paper-spine-audit/scripts/word_guard.py output/thesis-20261029/论文初稿.docx --markdown --output docs/research/thesis-draft-20261029/word-guard.md
python C:/Users/25034/.agents/skills/paper-spine-audit/scripts/latex_guard.py output/thesis-20261029/main.tex --bib output/thesis-20261029/references.bib --markdown
python docs/research/thesis-draft-20261029/build_delivery_notes.py
```

上述Python/Poppler实际使用捆绑绝对路径；Word导出使用独立隐藏Word16实例。捆绑环境无LibreOffice，未调用用户安装的LibreOffice。Word Guard PASS；确认六章、22引文、3图、13OMML、35页，最终verified-page-01至35逐页查看。封面、图片裁切、目录分页及参考文献对齐问题已修正。[最终QA](../research/thesis-draft-20261029/final-quality-check.md)。

交付包最终21个文件条目，2157973字节；ZIP CRC与清单内20个文件的SHA-256核对通过，结果保存于`docs/research/thesis-draft-20261029/delivery-validation.json`。归档SHA-256为`1af57e211e590b0aadbf17f73060d24a73adf5b25951935b3dfa39967bffea01`。PDF已提交应用右侧文件预览请求，返回queued，不据此声称界面已实际打开。

可选TeX以本机XeLaTeX执行`--disable-installer -no-shell-escape -interaction=nonstopmode -halt-on-error`，基础宏包方案编译退出码0；结构Guard0错误/0警告。本机宏包/内核版本提示与附录长路径超宽仍有记录，该编译PDF未作为论文阅读版交付。Word导出PDF已单独完成视觉验收。

## 部署、限制与下一步

本轮只读核对项目、隔离测试、安装研究技能及生成文档，未修复应用、改检索参数、读取生产私人数据、重启、发布、提交Git或修改公网入口。原附件和已有工作区变更保留。

初稿已完成。正式学校模板、独立语义题库、真实模型对照、真实用户与计量实验仍待补，按第5章及写作说明继续；20题先导学习/审题规则未被本轮绕过。后续代码继续变化时需重新冻结论文实验版本，不能把本文读取时的验收状态当持续最新。

回退仅涉及本次新增的输出/研究目录及安装清单中的新增技能目录；应核对绝对路径后按具体目录处理，不触碰原始资料或其他任务修改。本轮未执行回退删除。
