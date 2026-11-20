from pathlib import Path
from zipfile import ZipFile,ZIP_DEFLATED
import shutil,json,hashlib
R=Path(__file__).resolve().parent
C=R/'candidate';O=Path('D:/green-agent/output/thesis-core-20261031')
old=Path('D:/green-agent/output/thesis-rewrite-20261029')
def sha(p):return hashlib.sha256(p.read_bytes()).hexdigest()
stats=json.loads((R/'verification.json').read_text(encoding='utf-8'))
assert stats['pdf_verified'] and 78<=stats['pdf_pages']<=82
assert (R/'final-quality-check.md').is_file()
O.mkdir(exist_ok=True)
for p in C.rglob('*'):
    if p.is_file():
        q=O/p.relative_to(C);q.parent.mkdir(parents=True,exist_ok=True);shutil.copy2(p,q)
for name in ['本轮187项检查结果.json','偏好与阶段合成探针.json','文献核验说明.md','文献原条目与核验记录.json','技能安装与使用记录.md','复现实验_偏好与阶段.py','capture_showcase.cjs']:
    shutil.copy2(old/name,O/name)
shutil.copy2(R/'code-excerpts.json',O/'核心代码来源与校验.json')
shutil.copy2(R/'verification.json',O/'交付统计.json')
shutil.copy2(R/'final-quality-check.md',O/'质量检查记录.md')
shutil.copy2(R/'revision-map.md',O/'核心论证与修改对照.md')
shutil.copy2(R/'contribution-evidence.md',O/'贡献与证据台账.md')
shutil.copy2(R/'evidence-versions.json',O/'材料版本台账.json')
(O/'核心代码摘录').mkdir(exist_ok=True)
for p in (R/'code').glob('*.py'):shutil.copy2(p,O/'核心代码摘录'/p.name)
provenance=json.loads((old/'界面展示来源与校验.json').read_text(encoding='utf-8'))
provenance['included_in_current_manuscript']={'showcase-chat.png':'图5-2','showcase-graph.png':'图5-3'}
provenance['current_revision_note']='复用2026-10-30原始捕获，不新增用户样本或模型调用；另两张历史捕获不在当前正文。'
(O/'界面展示来源与校验.json').write_text(json.dumps(provenance,ensure_ascii=False,indent=2),encoding='utf-8')
(O/'技术路线图来源记录.json').write_text(json.dumps({'original':'开题报告.docx/word/media/image1.png','sha256':'71b55843e26eb4e2da5ec38863c8e7f4887359a35c68a8aa631cfd5cc3237536','byte_identical':True,'figure':'图1-1'},ensure_ascii=False,indent=2),encoding='utf-8')
(O/'实验来源与结果说明.md').write_text('''# 实验来源与结果说明

本轮2026年10月31日只修订论文和分析既有记录，未执行新测试、模型或自然用户研究。187项实验和偏好/阶段合成探针仍对应2026年10月29日14:21及14:27，各自计数和代码指纹见原始台账，不与历史回归、后续发布或当前代码相加。186项通过和1项静态失败均保留。

正文将工作量统计压缩为工程基线，重点按已有测试用例的输入条件、状态规则和载荷观察组织机制分析。用例对照是原断言及已存结果的重述，不是新消融或真实模型质量比较。五种兼容提示/三类建议不代表活动普通生成路径完整消费阶段策略；0.3/0.6/约0.9只表示有界兴趣累积及持久化/隔离。两张界面图为实际前端加合成API的复用截图。

附录源码冻结于2026年10月30日，只选3段36行用于解释核心逻辑；不等同于10月29日受测全套实现。2026年10月30/31日后续发布另有独立记录，不能将其模型或工程结果追认为本稿偏好/阶段/知识语义效果。本次没有增加贝叶斯后验实验、自然人行为或实测节能收益。

原73篇参考文献与未核/冲突状态保留。参数来源可追溯不等于已完成外部校准；独立语义评价继续20题先审标注再冻结的既定流程。研究数据、源码版本和候选修改应分别保存，新执行结果另立记录。
''',encoding='utf-8')
files=sorted(p for p in O.rglob('*') if p.is_file() and p.suffix.lower() in {'.docx','.pdf','.md','.json','.bib','.py','.png','.svg','.cjs'} and p.name!='文件清单与SHA256.json')
manifest={'revision':'核心论证与约80页修订版','date':'2026-10-31','files':[{'path':p.relative_to(O).as_posix(),'bytes':p.stat().st_size,'sha256':sha(p)} for p in files]}
mf=O/'文件清单与SHA256.json';mf.write_text(json.dumps(manifest,ensure_ascii=False,indent=2),encoding='utf-8')
archive=O/'论文初稿_核心论证修订版_完整包.zip'
with ZipFile(archive,'w',ZIP_DEFLATED) as z:
    for p in files+[mf]:z.write(p,p.relative_to(O).as_posix())
with ZipFile(archive) as z:
    assert z.testzip() is None
    assert all(hashlib.sha256(z.read(x['path'])).hexdigest()==x['sha256'] for x in manifest['files'])
result={'files':len(files)+1,'zip_bytes':archive.stat().st_size,'zip_sha256':sha(archive),'crc_and_sha':'PASS','docx_sha256':sha(O/'论文初稿_核心论证修订版.docx'),'pdf_sha256':sha(O/'论文初稿_核心论证修订版.pdf')}
(R/'package-verification.json').write_text(json.dumps(result,ensure_ascii=False,indent=2),encoding='utf-8')
print(json.dumps(result,ensure_ascii=False))
