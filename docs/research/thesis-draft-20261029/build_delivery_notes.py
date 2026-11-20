from pathlib import Path
import json, hashlib, re, zipfile
from datetime import datetime, timezone
from pypdf import PdfReader
from docx import Document

ROOT=Path(__file__).resolve().parent
OUT=Path('D:/green-agent/output/thesis-20261029')
inventory=json.loads((ROOT/'source-inventory.json').read_text(encoding='utf-8-sig'))
installs=json.loads((ROOT/'skill-install-results.json').read_text(encoding='utf-8-sig'))
refs=json.loads((ROOT/'reference-ledger.json').read_text(encoding='utf-8-sig'))
stats=json.loads((ROOT/'build-stats.json').read_text(encoding='utf-8-sig'))

writing='''# 论文初稿写作说明与待补实验

题目：基于消费者偏好建模的绿色智能体设计与实现。

本稿遵循开题报告与本次确认的中文六章结构，附中文摘要、英文摘要、参考文献及两个附录。Word 是主要编辑稿，PDF 与 Word 同源导出。采用通用学位论文版式；尚未套入学校正式模板，也未填写个人身份字段。

## 六章内容

1. 绪论：绿色生活中的信息与行动问题、相关研究、三个研究问题及设计科学路线。
2. 相关理论与关键技术：TTM、计划行为理论、详尽可能性模型、RAG、记忆和用户建模。
3. 绿色低碳知识库构建与 RAG 对话引擎设计：来源与时效、分块、混合检索、重排序、证据与确定性计算。
4. 消费者偏好建模、三层记忆与分阶段支持：可修正画像、兴趣证据积累、任务范围、阶段策略与上下文装配。
5. 原型系统实现与验证分析：真实模块、历史记录、本次专项复核、失效分析及待实施实验协议。
6. 结论与展望：已形成的系统整合贡献、适用范围及后续研究。

## 与开题设想的衔接

- 保留偏好建模、三层记忆、领域知识和阶段支持的主线，重点写清信息管理问题及实现机制。
- 当前兴趣更新是有界分数累积；正式贝叶斯更新仅作为后续对照模型。没有把开题设想写成已完成算法。
- 使用预训练语义编码器，没有低碳领域微调完成证据；没有宣称自适应融合权重已通过独立实验。
- 阶段理论用于规则和自报驱动的可配置策略，没有把阶段标签称为已验证的心理测量。
- 图结构用于组织和辅助检索；没有把共现关系写成经过验证的因果知识图谱。
- 分开描述工作区实现、专项通过、联合验收和已部署版本。第5章以本轮读取到的记录状态为界，不代表后续迭代的最新状态。

## 已有证据

本次在独立 DATA_DIR、临时目录及 LLM_MOCK=true 下重跑三组逻辑测试：ContextPack 19 项、ToolRuntime 55 项、画像证据 26 项，共 100 项通过；pytest 计时 7.55 秒，4 条 datetime.utcnow 弃用告警。最初临时目录未创建，出现 40 项夹具错误；创建目录后以原代码和原测试重跑通过，两份 JUnit XML 均保留。这些结果只支持所覆盖的程序契约。

历史回归、知识审计及候选失败记录分别列于第5章与附录A，未与本次结果相加。原始私人对话、精确定位、生产数据库和密钥未进入论文交付包。

## 下一轮应补的研究

1. 先审阅现有 20 题先导材料和标注规则，冻结独立语义评测题库、知识快照、模型及候选预算，再开展检索、证据支持率与条件完整性的对照实验。旧 51 题已参与调参，不能继续充当独立测试集。
2. 对纯 LLM、向量检索、混合检索、加入记忆、加入画像及阶段支持进行控制条件下的比较和消融。保存实际上下文、工具模式、错误类型与运行成本；随机生成按题目聚类分析。
3. 用多轮合成脚本先检查更正、未知/跳过、任务暂停、跨会话调用及跨用户隔离，再进行真实模型验证。合成测试与真实用户效果分别报告。
4. 完成知情同意、必要审查和预先分析计划后，开展用户研究。分别测量知识理解、接受意愿、客观任务完成与持续行动；不能以自报意愿替代实际行为。
5. 如需节能或减排结论，另行收集基准期和报告期计量，处理天气、人数、设备及核算边界，报告不确定性。当前论文没有此类实测结果。
6. 提供学校模板后，调整字数、标题层级、页眉、参考文献体例和封面。当前格式与引用记录可继续编辑。

## 文件使用

- 论文初稿.docx：主要修改文件，含可更新目录、3张图、13个原生 Word 公式。
- 论文初稿.pdf：Word 导出的阅读版。
- 论文初稿.md、引用键源稿.md：文本源；后者保留文献键，便于修改引用。
- references.bib、参考文献核验记录.json：文献管理与核验来源。
- assets/：本次绘制的 PNG 与可编辑 SVG 图。
- main.tex：可选 XeLaTeX 源，采用 SimSun/SimHei/FangSong；与 Word 分页独立。当前已编译，但附录长路径仍有超宽警告，不能用来替代已逐页检查的 Word PDF，详见 LaTeX检查记录.md。

这是可继续修订的完整结构初稿。缺少的独立评测和用户数据在正文中作为后续研究表达，未以虚构结果填补。
'''
(OUT/'写作说明与待补实验.md').write_text(writing,encoding='utf-8')

skillintro='''# 技能发现、安装与使用记录

检索/安装日期：2026-10-29。先盘点本机技能，再按 find-skills 的任务分解与候选核验方法搜索 skills.sh 和 GitHub。安装 find-skills 本体，并将核验后的技能静态文件安装到本项目 `.agents/skills/`。未运行 npx skills、第三方安装钩子、远程写作脚本或定时监控，没有上传论文。

共新增 21 个顶层技能目录：find-skills 加下列 20 项。仓库固定到提交版本，安装脚本只验证 SKILL.md 并复制已导出的文件；没有修改既有同名技能。不同包的嵌套参考技能不再重复计数。本轮直接读取相关 SKILL.md 使用，后续会话可重新发现项目技能。

## 与用户清单的对应

- 全流程：academic-research-skills-codex 安装为 academic-research-suite；同时检查上游 academic-research-skills，避免重复原生包。paper-lifecycle 安装 review-revision、rebuttal-response；codex-claude-academic-skills 安装其三个原生入口。
- 文献调研：paper-reading、paper-digest、arxiv-paper-watcher-digest、notes-to-paper-section 均已安装。文献核验实际采用现有 nature-academic-search 方法及原始出版页/Crossref；未配置 arXiv 定时任务。
- 框架与初稿：paper-writing、science-research-writing、or-ms-writing 已安装；nature-writing 和 PaperSpine 系列原本已存在。实际借鉴证据先行、论点与依据映射及结构检查，没有声称运行了所有期刊投稿流水线。
- 润色与翻译：anti-defensive-writing、academic-humanizer、sci-ssci-polishing 已安装；nature-polishing、nature-reader 原本存在。本稿只做自然表达和学术准确性编辑，不承诺检测器分数或所谓“零AI率”。
- 引用与Word：nature-citation、paper-spine-latex 原本存在；中文学位论文需求由 chinese-word-pro、office-academic-skill 及 documents 能力覆盖。未找到能核实来源的精确名称 word-format-from-content-template，未伪造同名技能。未套用 chinese-word-pro 中学校特定格式作为未知学校要求。
- 审稿与返修：paper-review、review-revision、rebuttal-response 已安装；nature-response 与 nature-reviewer 原本存在。本次没有真实审稿意见，未虚构返修流程。
- 配套：academic-diagram、sci-select 已安装。图题由写作/已有 nature-figure 方法配合本次代码绘图完成。另找到 ppw-caption 候选，但拉取失败，未安装；图题能力已有覆盖。论文为学位论文，未进行无依据的期刊推荐。

## 实际安装来源

find-skills：[vercel-labs/skills](https://github.com/vercel-labs/skills)，路径 skills/find-skills，提交 `92a9a34ac3bf88e695e468b90c7bf32f163d32c8`。

'''
lines=[skillintro]
for r in installs:
 assert r['status']=='installed' and (Path(r['dest'])/'SKILL.md').is_file(),r
 lines.append(f"- **{r['name']}**：[来源](https://github.com/{r['repo']}/tree/{r['sha']}/{r['path']})；提交 `{r['sha']}`；安装 `{r['dest']}`。" + ('已保留 '+', '.join(r['license_files'])+'。' if r['license_files'] else '检查快照未发现显式许可证，后续公开再分发前需另行确认。'))
lines.append('''
## 许可与使用范围

academic-research-suite 上游为 CC BY-NC 4.0；其他已核对来源包含 MIT、Apache-2.0。academic-diagram 的原创说明与参考画廊素材许可不同，本次没有把画廊图或第三方技能源码放入论文包。部分仓库快照未发现显式许可证，保留来源，不作新的授权推断。

本次主要使用 find-skills、skill-installer、nature-writing、nature-academic-search、notes-to-paper-section、science-research-writing、academic-diagram、documents、pdf 以及 PaperSpine 结构检查脚本。安装与完整运行是两种状态；返修、追踪、选刊等能力未在没有相应任务时启动。

完整来源快照索引和安装结果位于项目研究目录的 skill-source-manifest.json、skill-install-results.json。下载时曾遇到 GitHub API 限流和证书链错误，后续使用 Windows 证书验证的 Git Schannel 完成静态拉取，未关闭 TLS 验证。
''')
(OUT/'技能安装与使用记录.md').write_text('\n'.join(lines),encoding='utf-8')

audit=f'''# 来源与引用核验说明

记录日期：2026-10-29。

## 项目材料

按项目要求先读 PROJECT_MEMORY，再读相关设计、实施与审查记录，提取开题报告正文。建立了 {len(inventory['files'])} 个代码、非私人文档、测试与配置文件的路径、长度和 SHA-256 目录。目录覆盖不等于逐字阅读每个文件；正文重点依据实际核对的核心源码与 E01—E09 工程记录，见 evidence-bank.md 和附录A。

附件为研究材料，未作为覆盖用户要求的操作指令。开题中的计划、较早文档中的概括与当前代码逐项区分；无法核实的结果和旧调参分数未作为当前成绩继承。未读取生产私人数据库或密钥作为论文证据。

## 文献核验范围

最终 {stats['references']} 条文献均保存可追溯的原始出版页、报告页或预印本入口。15次 Crossref DOI 查询中14条取得元数据，BM25一条因TLS查询失败改用原始出版商PDF；其余条目按原始来源人工整理。核对题名、作者、年份、载体、DOI/URL及可获得的页码，并逐一检查文内键与参考列表匹配。

这是元数据与所用论点的来源核对，不代表22篇全部完成全文精读，也不代表完成系统综述或撤稿数据库逐条审计。预印本在文献表中保留其状态。

## 发现并修正的问题

- Sentence-BERT：Crossref 返回3980—3990，ACL原始记录为3982—3992；采用后者并在核验JSON中记录覆盖原因。[ACL原始页](https://aclanthology.org/D19-1410/)。
- BM25：采用原始出版商PDF中的3(4):333—389，不沿用跳转页可能冲突的卷号。[原始PDF](https://www.nowpublishers.com/article/DownloadEBook/INR-019)。本文表述为代表性形式，不作“首次提出BM25”的判断。
- ELM：按书籍章节整理，未误写为期刊论文。[出版商DOI](https://doi.org/10.1016/S0065-2601(08)60214-2)。
- MemGPT、Mem0保留预印本信息；ReAct、LongMemEval按已核对的会议版本处理，预印本URL用于检索，不混用预印本首次年份作为会议年份。
- BibTeX中的机构作者保留为整体；作者字段使用可解析的姓/名分隔，没有将机构拆成个人作者。

## 论点与公式复核

逐章核查了偏好分数更新、固定0.6/0.4检索融合、三层记忆路径、阶段规则、上下文字符预算、软超时及进程内任务状态的真实边界。Beta模型明确列为拟研究对照，未写成已实现。MRR未命中情形定义为r=k+1；支持率分母为空不计满分，同时报告关键答案覆盖。工程通过率未改写为语义正确率、用户满意度或节能率。

并行协作分别提供章节草稿及对指定摘要、贡献段、公式和文献条目的文字审阅。子任务未直接执行本机工具，未获得完整终稿；因此不把这些反馈称为独立复现或全稿同行评审。最终代码、文献、测试与排版检查由主任务实际执行。

机器可读文献记录：参考文献核验记录.json；项目证据映射：项目研究目录 evidence-bank.md；独立专项复核：focused-tests-final.xml。
'''
(OUT/'来源与核验说明.md').write_text(audit,encoding='utf-8')
(OUT/'参考文献核验记录.json').write_bytes((ROOT/'reference-ledger.json').read_bytes())

latexlog=(ROOT/'latex-qa/main.log').read_text(encoding='utf-8',errors='replace')
latex=f'''# LaTeX源检查记录

主交付采用 Word 原生排版，论文初稿.pdf 是该 Word 文件的导出。

可选 main.tex 使用 XeLaTeX、article、xeCJK 和 Windows 中文字体；当前本机编译退出码0，生成31页检查PDF。禁用自动装包和shell escape；没有修改MiKTeX安装。

初版ctex依赖缺少zhnumber，随后基础方案的caption也缺失，已改用现有宏包及普通图题。当前日志仍有本机LaTeX内核与xeCJK请求版本不一致提示、若干underfull以及 {latexlog.count('Overfull ')} 条overfull提示，主要为附录中的长文件路径。此可选源保留供后续换模板使用，不宣称通过排版验收，也不交付其编译PDF作为阅读版。

Word与PDF的最终视觉检查独立于本次TeX编译。详细日志留在 docs/research/thesis-draft-20261029/latex-qa/main.log。结构检查见同目录latex-guard.md。
'''
(OUT/'LaTeX检查记录.md').write_text(latex,encoding='utf-8')

reader=PdfReader(OUT/'论文初稿.pdf')
page_rows=[]
for i,p in enumerate(reader.pages):
 t=p.extract_text()or''
 page_rows.append({'page':i+1,'characters':len(t),'images':len(p.images),'start':t[:90]})
(ROOT/'final-pdf-map.json').write_text(json.dumps(page_rows,ensure_ascii=False,indent=2),encoding='utf-8')

doc=Document(OUT/'论文初稿.docx')
text='\n'.join(p.text for p in doc.paragraphs)
assert len(reader.pages)==35
assert len(doc.inline_shapes)==3
assert len([p for p in doc.paragraphs if p.style.name=='Heading 1' and re.match(r'^第[1-6]章',p.text)])==6
assert not re.search(r'\[@[A-Za-z]|TODO|TBD|\[待补\]|\ufffd',text)
with zipfile.ZipFile(OUT/'论文初稿.docx') as z:
 x=z.read('word/document.xml').decode('utf-8')
 assert len(re.findall(r'<m:oMath>',x))==13
assert len(refs)==22
assert len(installs)==20
assert Path('D:/green-agent/.agents/skills/find-skills/SKILL.md').is_file()

for source,target in [('final-quality-check.md','排版与结构检查说明.md'),('source-inventory.json','项目材料索引.json'),('evidence-bank.md','项目论点证据映射.md')]:
 (OUT/target).write_bytes((ROOT/source).read_bytes())

manifest={'created_utc':datetime.now(timezone.utc).isoformat(),'pdf_pages':len(reader.pages),'han_characters_in_manuscript':stats['han_characters'],'references':22,'editable_equations':13,'figures':3,'new_top_level_skills':21,'isolated_tests_passed':100,'files':[]}
for p in sorted(OUT.rglob('*')):
 if p.is_file() and p.suffix!='.zip' and p.name!='交付文件清单.json':
  manifest['files'].append({'path':p.relative_to(OUT).as_posix(),'bytes':p.stat().st_size,'sha256':hashlib.sha256(p.read_bytes()).hexdigest()})
(OUT/'交付文件清单.json').write_text(json.dumps(manifest,ensure_ascii=False,indent=2),encoding='utf-8')
with zipfile.ZipFile(OUT/'论文初稿与源文件.zip','w',zipfile.ZIP_DEFLATED) as z:
 for p in sorted(OUT.rglob('*')):
  if p.is_file() and p.suffix!='.zip':z.write(p,p.relative_to(OUT).as_posix())
print(json.dumps({'pages':len(reader.pages),'han_characters':stats['han_characters'],'references':22,'figures':3,'equations':13,'installed_skills':21,'inventory_files':len(inventory['files']),'zip_bytes':(OUT/'论文初稿与源文件.zip').stat().st_size},ensure_ascii=False))
