from pathlib import Path
import json, shutil, hashlib
R=Path(__file__).resolve().parent
V=R.parent/'thesis-visual-20261029'
OLD=Path('D:/green-agent/output/thesis-rewrite-20261029')
(R/'before').mkdir(exist_ok=True)
for name in ['论文初稿_开题框架修订版.docx','论文初稿_开题框架修订版.pdf','论文初稿_开题框架修订版_完整包.zip']:
    target=R/'before'/name
    if not target.exists(): shutil.copy2(OLD/name,target)
C=R/'candidate';(C/'assets').mkdir(parents=True,exist_ok=True)
for stem in ['research-route-proposal','theory-mapping','knowledge-pipeline','memory-profile','system-architecture','showcase-chat','showcase-graph']:
    for ext in ['.png','.svg']:
        p=V/'candidate/assets'/(stem+ext)
        if p.exists():shutil.copy2(p,C/'assets'/p.name)
excerpts=json.loads((V/'code-excerpts.json').read_text(encoding='utf-8'))
chosen=[x for x in excerpts if x['id'] in ['A-1','A-2','A-5']]
(R/'code').mkdir(exist_ok=True)
texts=['# 附录A 核心代码摘录\n\n以下连续源码片段冻结于2026年10月30日，用于解释第4章的证据组织、范围门控及有界兴趣累积。片段不是完整算法，也不追认为10月29日187项实验的全部受测版本。完整文件与摘录SHA256见随稿来源台账。\n']
descriptions=[('证据候选的整体组织','此片段构建完整字段候选，按状态安排选择优先级。后续按预算装配或省略，正文的整体选择约束须结合完整函数理解。'),('账户与会话范围门控','带账户标识的材料必须匹配当前用户；启用会话检查时，同时匹配当前会话。未标识的字符串仍需由调用方使用隔离读取接口。'),('兴趣分数的原子更新','分数在数据库内累加并截断至零到一，同时增加观察次数。这是当前有界累积实现，不维护Beta后验充分统计量。')]
for i,(x,(title,desc)) in enumerate(zip(chosen,descriptions),1):
    raw=(V/'code'/x['excerpt_file']).read_bytes()
    assert hashlib.sha256(raw).hexdigest()==x['excerpt_sha256']
    shutil.copy2(V/'code'/x['excerpt_file'],R/'code'/x['excerpt_file'])
    texts.append(f'## A.{i} {title}\n\n{desc}\n\n来源：`{x["source"]}`，第{x["start_line"]}—{x["end_line"]}行。\n\n代码A-{i} {title}\n\n```python\n{raw.decode("utf-8").rstrip()}\n```\n')
(R/'appendix-a.md').write_text('\n'.join(texts),encoding='utf-8')
(R/'code-excerpts.json').write_text(json.dumps(chosen,ensure_ascii=False,indent=2),encoding='utf-8')
print(json.dumps({'code_excerpts':len(chosen),'code_lines':sum(x['lines'] for x in chosen)},ensure_ascii=False))
