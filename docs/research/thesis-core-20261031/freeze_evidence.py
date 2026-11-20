from pathlib import Path
import hashlib,json
R=Path(__file__).resolve().parent;P=R.parents[2]
files=[
 'docs/research/thesis-rewrite-20261029/proposal-outline.json',
 'docs/research/thesis-rewrite-20261029/proposal-references.json',
 'docs/research/thesis-rewrite-20261029/experiment-tests.xml',
 'docs/research/thesis-rewrite-20261029/probe-stage-preferences.json',
 'docs/research/thesis-visual-20261029/code-excerpts.json',
 'docs/research/thesis-visual-20261029/showcase/showcase-provenance.json',
 'docs/research/thesis-argument-diagnosis-20261030/诊断报告.md',
 'docs/research/thesis-argument-diagnosis-20261030/材料版本快照.json',
 'docs/operations/context-state-repair-2026-10-31.md',
]
rows=[]
for name in files:
 p=P/name
 rows.append({'path':name,'sha256':hashlib.sha256(p.read_bytes()).hexdigest(),'bytes':p.stat().st_size})
data={'manuscript_revision_date':'2026-10-31','new_experiment_executed':False,'rows':rows,'evidence_layers':[
 {'material':'187项检查','version':'2026-10-29 14:21 +08:00','unit':'测试项','result':'186通过/1静态失败','use':'所覆盖输入下的规则与载荷'},
 {'material':'偏好与阶段探针','version':'2026-10-29 14:27 +08:00','unit':'合成账户及兼容组件调用','result':'有界累积/隔离、五提示三列表','use':'组件机制观察，不代表全部实际路径'},
 {'material':'附录代码','version':'2026-10-30冻结','unit':'3段36行连续源码','use':'实现解释，不追认为旧实验全套版本'},
 {'material':'界面图片','version':'2026-10-30捕获复用','unit':'2张实际前端/合成API','use':'界面展示，无模型或用户效果'},
 {'material':'10月31日系统发布','version':'对应operations','use':'说明后续版本边界；不移作本稿新增实验'},
]}
(R/'evidence-versions.json').write_text(json.dumps(data,ensure_ascii=False,indent=2),encoding='utf-8')
print('Saved '+str(len(rows))+' evidence fingerprints')
