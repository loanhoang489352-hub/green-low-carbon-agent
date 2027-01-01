from pathlib import Path
from zipfile import ZipFile,ZIP_DEFLATED
import json,hashlib,sys,re,tempfile,subprocess
d=Path(__file__).resolve().parent
root=d.parents[2]
o=root/'output/thesis-revised-20261213'
old=root/'output/thesis-rewrite-20261029'
archive=o/'实验复算与文献对照.zip'
files={}
def add(p,n=None):
    files[n or p.relative_to(root).as_posix()]=p.read_bytes()
def note(name,txt):
    files[name]=txt.encode('utf8')
def data(n,x):
    note(n,json.dumps(x,ensure_ascii=False,indent=2))
def load(p):
    return json.loads(p.read_text(encoding='utf8'))
for n in ['component.py','component.json','offline/replay.py','offline/replay.csv','offline/wrong_end.csv','offline/results.json','offline/protocol.md','offline/README.md','offline/cost.py','offline/cost.json']:add(d/n)
for n in ['src/llm/response_generator.py','src/agent/energy/weekly.py','LICENSE']:add(root/n)
add(d/'verify_bundle.py','复算.py')
phase='docs/research/thesis-comparison-20261213/probe.py'
note(phase,(root/phase).read_text(encoding='utf8').replace('表 5-8','表 5-12'))
pr='docs/research/thesis-rewrite-20261029/probe-stage-preferences.json'
record=load(root/pr)
assert record['synthetic_only'] and record['llm_or_network_calls']==0
data(pr,{k:record[k] for k in ['recorded_at','synthetic_only','llm_or_network_calls','source_hashes','stage_probe','unique_prompt_count','unique_suggestion_list_count','suggestion_list_stage_groups']})
for n in ['核心代码来源与校验.json','界面展示来源与校验.json','本轮187项检查结果.json']:
    add(old/n,'原型记录/'+n)
js=(old/'capture_showcase.cjs').read_text(encoding='utf8')
js=re.sub(r"require\('C:/[^']+/playwright'\)","require('playwright')",js).replace("root='D:/green-agent'","root=path.resolve(__dirname,'..')")
note('原型记录/capture_showcase.cjs',js)
add(d/'sources.md','文献/补充文献依据.md')
ref=load(d/'mapping.json')
original=load(d/'original-map.json')
titles=load(d/'original-refs.json')
titles.update(dict(re.findall(r'^\[(7[4-9])\] (.*)$',(d/'sources.md').read_text(encoding='utf8'),re.M)))
note('文献/编号对照.md','# 文献编号对照\n\n前两列对应答辩稿和修订稿。补充文献的工作编号见第三列。修订稿按正文首次引用排序。\n\n|114页答辩稿|修订稿|工作编号|题录|\n|---|---|---|---|\n'+'\n'.join(f'|{original.get(k,"新增")}|{v}|{k}|{titles[k]}|' for k,v in sorted(ref.items(),key=lambda p:p[1])))
add(d/'ref-check.md','文献/重点核对说明.md')
note('先读我.md','''# 第 5 章的独立复算

解压到空目录。在包含本说明的目录中运行 python -X utf8 复算.py 。建议 Python 3.11 及以上。仅使用标准库，不需要联网、配置密钥或安装本项目。程序先核对 SHA256.json，在临时副本内重算并与存档逐行比较，不覆盖原文件。

## 文件与结果

- docs/research/thesis-revised-20261213/offline 的 protocol.md 给出设定，README.md 给出解释。replay.csv 是表5-7、表5-8的明细，7 种规则各 48 行。筛选 strategy 后才能计数。wrong_end.csv 是另 48 种故意误录的条件，见图5-8。results.json 包含权重、半衰期和扣分变动。cost.py 与 cost.json 是 5.4.5 的事后敏感性分析，另列于最初方案之外。
- 同一上级目录中的 component.py 仅取周行动源码中的排除函数和字段集合。component.json 中 entries 的 4 组各 36 行，共 144 行。每行比较两个日期，且各自交换两条记录的次序，合计 576 次调用。grid 为表5-9的权重网格。
- docs/research/thesis-comparison-20261213/probe.py 读取归档的五份合成建议，核对来源指纹，重排后打印表5-12的数字。归档节选仅保留复核这些建议的字段，脚本说明中的表号按本稿更新。
- src 中两份文件为核对所需版本。只由脚本解析，未启动应用。原型记录收录 10 月已有的测试摘要、源码摘录、界面来源和演示脚本。186 通过、1 失败为当时结果，未重新运行这 187 项。演示脚本只替换机器相关路径以便阅读，来源 JSON 的脚本哈希对应当时原件。重新截屏需另备原版本 web 资源、Edge 和 Playwright，不在复算程序内。
- 文献文件夹给出答辩稿与修订稿的编号对应、六条新增题录的证据位置和存疑条目的处理。
- 全部新增结果仅限结构化合成条件。不能作为自然人选择预测的正确率、阶段支持的实际效果或节能量估计。''')
for n,v in files.items():
    if re.search(r'(?i)C:[/\\]+Users[/\\]+|sk-[A-Za-z0-9]{20,}|D:[/\\]+green-agent',v.decode('utf8')):
        raise ValueError('machine-specific content '+n)
data('SHA256.json',{k:hashlib.sha256(v).hexdigest() for k,v in files.items()})
with ZipFile(archive,'w',ZIP_DEFLATED) as z:
    for k,v in files.items():z.writestr(k,v)
with ZipFile(archive) as z, tempfile.TemporaryDirectory(dir=o/'_work') as work:
    assert z.testzip() is None
    z.extractall(work)
    result=subprocess.check_output([sys.executable,'-X','utf8','复算.py'],cwd=work,encoding='utf8')
    print(result)
    (d/'bundle-check.txt').write_text(result,encoding='utf8')
print(len(files),archive.stat().st_size)
