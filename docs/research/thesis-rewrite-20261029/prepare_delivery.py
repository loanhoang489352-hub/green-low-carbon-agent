from pathlib import Path
import json, re, hashlib, shutil, collections, xml.etree.ElementTree as ET
from zipfile import ZipFile
from pypdf import PdfReader
from docx import Document

ROOT=Path(__file__).resolve().parent
OUT=Path('D:/green-agent/output/thesis-rewrite-20261029')
def write(name,text): (OUT/name).write_text(text,encoding='utf-8')
def sha(path): return hashlib.sha256(path.read_bytes()).hexdigest()
def dump(name,obj): write(name,json.dumps(obj,ensure_ascii=False,indent=2))

stats=json.loads((ROOT/'build-stats.json').read_text(encoding='utf-8-sig'))
word=json.loads((ROOT/'word-export.json').read_text(encoding='utf-8-sig'))
pdf=PdfReader(OUT/'论文初稿_开题框架修订版.pdf')
texts=[p.extract_text() or '' for p in pdf.pages]
assert len(pdf.pages)==word['pages']>65
assert '1166' in ''.join(texts), 'Final historical release status absent from PDF'
assert '受控排序、配置与回退检查通过' not in ''.join(texts)
refs_start=next(i+1 for i,t in enumerate(texts) if re.search(r'\n参考文献\s*\n',t))
body_start=word['headings'][0]['absolute_page']
body_pages=refs_start-body_start
assert body_pages>65
page_map=[]
for i,(p,t) in enumerate(zip(pdf.pages,texts),1):
 page_map.append({'page':i,'characters':len(t),'images':len(p.images),'start':t[:200],
 'tables':re.findall(r'表\s*\d+-\d+[^\n]*',t),
 'equation_tags':re.findall(r'[（(]\s*([345]-\d+)\s*[）)]',t),
 'reference_heading':i==refs_start})
(ROOT/'final-pdf-map.json').write_text(json.dumps(page_map,ensure_ascii=False,indent=2),encoding='utf-8')

source=(OUT/'引用键源稿.md').read_text(encoding='utf-8')
outline=json.loads((ROOT/'proposal-outline.json').read_text(encoding='utf-8'))
actual=re.findall(r'^#{1,3}\s+((?:第[1-6]章|\d+\.\d+)[^\n]*)',source,re.M)
def norm(t): return re.sub(r'\s+','',t).replace('绿绿色','绿色')
assert len(actual)==len(outline)==55
assert list(map(norm,actual))==list(map(norm,outline))
heading_lines=['# 开题目录逐项对照\n','开题报告六章及全部55个编号标题均保留。仅将第5章标题中的“绿绿色”更正为“绿色”；没有新增或删除编号小节。\n']
for n,(a,b) in enumerate(zip(outline,actual),1):
 heading_lines.append(f'{n}. 开题：{a}；初稿：{b}。'+('（重复字更正）' if a!=b else '（一致）'))
write('开题目录逐项对照.md','\n\n'.join(heading_lines)+'\n')
dump('开题目录逐项对照.json',[{'number':i,'proposal':a,'draft':b,'normalized_equal':norm(a)==norm(b)} for i,(a,b) in enumerate(zip(outline,actual),1)])

test_root=ET.parse(ROOT/'experiment-tests.xml').getroot()
cases=[]
groups=collections.defaultdict(lambda:collections.Counter())
for c in test_root.iter('testcase'):
 status='failed' if c.find('failure') is not None else 'error' if c.find('error') is not None else 'skipped' if c.find('skipped') is not None else 'passed'
 cases.append({'file_group':c.get('classname'),'test_id':c.get('name'),'status':status,'time_seconds':float(c.get('time','0'))})
 groups[c.get('classname')][status]+=1
assert len(cases)==187
counts=collections.Counter(x['status'] for x in cases)
assert counts=={'passed':186,'failed':1}
dump('本轮187项检查结果.json',{'source':'docs/research/thesis-rewrite-20261029/experiment-tests.xml','source_sha256':sha(ROOT/'experiment-tests.xml'),'counts':dict(counts),'groups':dict(groups),'cases':cases})
probe=json.loads((ROOT/'probe-stage-preferences.json').read_text(encoding='utf-8'))
for key in ['parent_pid','executable','isolation_root','DATA_DIR','TEMP','profile_db','learning_db']: probe.pop(key,None)
dump('偏好与阶段合成探针.json',probe)
probe_script=(ROOT/'probe_stage_preferences.py').read_text(encoding='utf-8')
probe_script=probe_script.replace('PROJECT = Path(__file__).resolve().parents[3]', 'PROJECT = next((p for p in Path(__file__).resolve().parents if (p / "src/user_profile").is_dir()), None)\nif PROJECT is None:\n    raise RuntimeError("请将此脚本放在green-agent项目内的目录后运行。")')
probe_script=probe_script.replace('with_name("probe-stage-preferences.json")','with_name("新运行_偏好与阶段探针.json")')
write('复现实验_偏好与阶段.py',probe_script)
shutil.copy2(ROOT/'word-guard.md',OUT/'Word结构检查.md')

write('实验来源与结果说明.md','''# 实验来源与结果说明

本稿以2026年10月29日实际项目材料编制。新执行的实验使用独立DATA_DIR、TEMP和合成账户，LLM_MOCK=true，HF_HUB_OFFLINE=1、TRANSFORMERS_OFFLINE=1；没有使用真实用户原始对话、定位或生产数据库。项目Python为3.14.3、pytest为9.1.1。本次没有修改业务源码和既有测试。

## 新执行的八组检查

- ContextPack逻辑：19通过。
- ToolRuntime逻辑：55通过。
- 画像证据逻辑：26通过。
- 画像领域与学习：35通过。
- 阶段策略与提示：3通过、1失败。
- RAG重排组件：12通过，覆盖配置、禁用原序、失败回退、统计和组件接口，不证明成功的模型重排推理或真实检索调用。
- RAG证据接口：2通过，属于源码静态检查。
- 家庭节能数值守卫：34通过，属于受控输入下的规则与数值检查。

合计187项，186通过、1失败、0跳过、0错误；终端记录15.93秒、17条datetime相关警告。与旧稿100项检查存在重叠，不能相加。逐项状态与原XML的SHA256保存在“本轮187项检查结果.json”。

唯一失败为test_chat_enhanced_injects_strategy：静态测试只查看chat_enhanced包装方法是否包含focus字面量；实际合并位于其调用的_chat_enhanced_impl。这个发现说明该断言观察范围过窄，同时部分提前返回分支仍需单独验证，不能据此宣称阶段机制完全失效或全路径已证明有效。失败如实保留。

## 偏好与阶段合成探针

五种阶段形成五种不同系统提示（422、408、413、421、404字符），但建议入口仅有三类不同列表：无意向、意向、维持阶段相同，准备和行动阶段各有额外入口。通用建议先加入后截取，会削弱配置差异的呈现。

重复输入相同节能主题后，有界兴趣分数依次为0.3、0.6、约0.9；独立新进程读取保持一致，另一账户独立更新且不改变原账户。这是重复证据、持久化和隔离的函数观察，不是偏好识别准确率、校准概率或贝叶斯后验实测。探针没有LLM或网络调用，源码哈希、提示与状态见“偏好与阶段合成探针.json”。复现脚本使用项目环境及其依赖，应保留在green-agent项目内运行。交付脚本仅适配项目根目录发现及新运行输出名，未更改探针算法；本次记录仍来自原始脚本，适配版没有另行重跑。

本轮原命令为：设置独立DATA_DIR、TEMP、TMP、LLM_MOCK=true、HF_HUB_OFFLINE=1及TRANSFORMERS_OFFLINE=1后，用项目.venv/Scripts/python.exe执行`-m pytest tests/test_context_pack_logic_20261023.py tests/test_tool_runtime_logic_20261023.py tests/test_profile_evidence_logic_20261023.py tests/test_profile_domains.py tests/test_p4d_stage_prompts.py tests/test_rag_reranker.py tests/test_rag_evidence_contract.py tests/test_energy_no_hallucination.py -q --basetemp D:/green-agent/.dev-run/thesis-rewrite-20261029/pytest --junitxml docs/research/thesis-rewrite-20261029/experiment-tests.xml`。文件已经变化时，新执行结果应独立记录，不能覆盖或冒充本次成绩。

## 历史结果分开解释

10月22日组合为525通过、3跳过，另有9组隔离Edge交互；10月28日候选为1124通过、25失败、4跳过。10月29日初版候选为1159通过、6失败、5跳过，最终组合为1166通过、5跳过、6项其他交通因子版本合同明确排除（1177收集、1171选中），后续发布及地图出口修复各有独立记录。新187项不与这些历史组相加。界面测试采用合成API，不代表真实手机、独立专家或自然人长期行为验收。

历史依据为docs/operations/profile-context-repair-2026-10-22.md、project-progress-check-2026-10-29.md、deep-experience-renovation-2026-10-29.md、amap-egress-repair-2026-10-29.md。论文仅摘录脱敏聚合结果，未包装原始私密证据。

## 尚不能得出的结论

没有招募自然人、没有独立未见语义题库成绩、没有实际减排或节能收益追踪。本稿保留开题5.2.1和5.3.3标题，分别写明现有合成实验、正式受试者流程设计及阶段机制验证边界。原4.2.2贝叶斯标题同样保留，区分模型推导和当前实现。
''')
write('编制说明与修改对照.md',f'''# 编制说明与修改对照

本版依据用户纠正，重新按原开题报告撰写，替代此前35页、22条自选文献版本。旧稿保留作为历史文件，本次交付请使用“论文初稿_开题框架修订版”。

- Word同源PDF实际{len(pdf.pages)}页。封面、摘要和目录共{body_start-1}页；六章正文{body_pages}页（打印页码1—{body_pages}）；参考文献{len(pdf.pages)-refs_start+1}页。正文自身已超过65页。
- 六章及55个编号标题逐项对照开题，仅修正第5章“绿绿色”的重复字。第4.2.2、5.2.1、5.3.3等原标题保留。
- 开题73条参考文献全部保留原顺序并在文中引用。可核实的同一文献字段作有限整理，原文、修订、来源和未核状态一并保存；没有用旧稿22篇替换，也没有声称73篇均完成全文精读或逐字段核验。
- 六章正文约{stats['body_han']:,}个汉字；{stats['tables']}张表、{stats['figures']}张图、{len(stats['equations'])}个可编辑Word公式。图1-1直接沿用开题报告中的原技术路线图，保留其研究流程和评价目标；其余图说明实际结构或设计映射，不虚构效果曲线。
- 第5章用项目实现、隔离检查、合成偏好与阶段探针及带日期的历史回归填充，结果保留失败、版本和结论边界。没有虚构受试者、满意度、语义准确率或减排收益。
- A4，正文宋体/Times New Roman小四12pt、固定20pt行距，页边距上/下2.5cm、左3cm、右2.5cm；目录为Word可更新域，正文独立从1编号。未提供学校正式模板，未擅填作者、导师或学号。

## 文件使用

DOCX为可继续修改的主稿，PDF为已导出分页的阅读版；论文初稿.md为数字引用源稿，引用键源稿.md保留p01—p73键；references.bib保留73篇导入条目及原始题录，未核字段应参考核验记录后再作正式投稿导入。assets内四张后绘图的SVG可编辑、PNG用于Word插图；research-route-proposal.png为开题DOCX无损提取的原图，没有另造一个声称为开题原图的SVG。

“文献核验说明”“实验来源与结果说明”和两份JSON解释证据范围；“开题目录逐项对照”用于快速核对框架。完成前已检查目录、公式、图表、引用和逐页版面，最终证据见“质量检查记录”。

本轮只完成论文编制及隔离研究验证，没有部署、重启或修改应用；最新项目发布状态来源于已有operations记录。
''')
dump('交付统计.json',{'pdf_pages':len(pdf.pages),'front_pages':body_start-1,'body_pages':body_pages,'references_start_absolute_page':refs_start,'reference_pages':len(pdf.pages)-refs_start+1,'body_han':stats['body_han'],'headings':55,'references':73,'equations':19,'tables':14,'figures':5,'test_counts':dict(counts),'word_export':word})
skill_record=Path('D:/green-agent/output/thesis-20261029/技能安装与使用记录.md').read_text(encoding='utf-8')
write('技能安装与使用记录.md','本记录沿用本任务首阶段已执行的技能检索与静态安装结果；本次开题框架重写复用这些能力，没有重复安装，也没有将所有技能都声称为已执行流水线。\n\n'+skill_record)
print(json.dumps({'pdf_pages':len(pdf.pages),'body_pages':body_pages,'references_start':refs_start,'special_pages':[p['page'] for p in page_map if p['tables'] or p['images'] or p['equation_tags']],'low_density':[(p['page'],p['characters']) for p in page_map if p['characters']<400]},ensure_ascii=False))
