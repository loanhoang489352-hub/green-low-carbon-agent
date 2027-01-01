"""Read-only examination of the 118-page manuscript and its archived synthetic outputs.
Post hoc, using the same planner. This is not an out-of-sample predictive experiment.
"""
from pathlib import Path
from collections import Counter
import json, hashlib, re, fitz, docx
here=Path(__file__).resolve().parent
root=here.parents[2]
old=here.parent/'thesis-dynamic-20261213'
out=root/'output'/old.name
def load(f):return json.loads((old/f).read_text(encoding='utf8'))
def sha(p):return hashlib.sha256(p.read_bytes()).hexdigest()
def norm(s):return re.sub(r'\s+','',s)
keys=['energy/results.json','energy/extra.json','profile/results.json','memory/results.json']
val=load('validation.json')
hashes={p:sha(old/p) for p in keys}
for n,v in val['hashes'].items():
    hashes[n]=sha(out/n)
    assert hashes[n]==v
pdf=fitz.open(out/'论文修订稿.pdf')
d=docx.Document(out/'论文修订稿.docx')
assert len(pdf)==118
pages=[norm(p.get_text()) for p in pdf]
for title,n in val['sections'].items():assert norm(title) in pages[n+7]
q=d.paragraphs
start=next(i for i,p in enumerate(q) if p.style.name=='Heading 1' and p.text.startswith('第1章'))
end=next(i for i,p in enumerate(q) if p.style.name=='Heading 1' and p.text=='参考文献')
body='\n'.join(p.text for p in q[start:end])
assert list(dict.fromkeys(map(int,re.findall(r'\[(\d+)\]',body))))==list(range(1,82))
for i in range(1,82):assert q[end+i].text.startswith(f'[{i}] ')
section_counts={}
for p in q[start:end]:
    if p.style.name in ('Heading 1','Heading 2'):key=p.text.split()[0];section_counts[key]=0
    section_counts[key]+=len(re.findall('[一-龥]',p.text))
assert section_counts==val['section_chars']
anchors={14:'现实条件允许且用户未明确排除的集合为F',20:'F表示实施条件',47:'并不读取个体化的未来解除日期',
         77:'表5-11',79:'表5-13',81:'表5-15',82:'表5-16',83:'表5-17',84:'表5-18',85:'表5-19',86:'三次已核实收益均为空',90:'6.3.1主要贡献'}
for n,s in anchors.items():assert s in pages[n+7],(n,s)
text='\n'.join(p.text for p in q)+'\n'+'\n'.join(c.text for t in d.tables for r in t.rows for c in r.cells)
report={'hashes':hashes,'pages':len(pdf),'references':81,'toc':len(val['sections']),
        'body_chars':sum(section_counts.values()),'section_counts':section_counts,
        'literature_keyword_hits':{w:len(re.findall(w,text,re.I)) for w in ['Rasch','Oonk','Starke','Knijnenburg']},
        'markers':{w:text.count(w) for w in ['TODO','FIXME','待填写','待确认','待作者']}}
e=load(keys[0])
# Index the extra static setting by EXOGENOUS experimental assignment, never by the observed priority.
lookup={(r['people'],r['devices'],r['setting']):r for r in e['extra']}
target='washer_full_load'
assert len(lookup)==30
eq=Counter()
states=set()
ordered=set()
top=set()
families=set()
sigs=set()
for r in e['cases']:
    n,d=r['people'],r['devices']
    families.add((n,d))
    arms=r['conditions']
    sigs.add(tuple(tuple(arms[s]['all']) for s in ['00','01','10','11']))
    for a,v in arms.items():
        current=r['new'] if a[0]=='1' else r['initial']
        has_record=a[1]=='1'
        states.add((n,d,current,has_record))
        raw=lookup[n,d,current]['choices']['all']
        approx=[x for x in raw if not (has_record and x==target)]
        ordered.add(tuple(v['all']))
        top.add(tuple(v['first3']))
        eq['all']+=1
        eq['full_match']+=int(approx==v['all'])
        eq['first3_match']+=int(approx[:3]==v['first3'])
        eq['direct_without_feedback_match']+=int(not has_record and raw==v['all'])
        eq['removal_only_match']+=int(has_record and approx==v['all'])
        eq['correction_match']+=int(has_record and raw==v['correction']['all'])
        if has_record:assert [x for x in arms[a[0]+'0']['all'] if x!=target]==v['all']
assert eq['all']==eq['full_match']==eq['first3_match']==144
report['reconstruction']={**eq,'terminal_combinations':len(states),'unique_full_orders':len(ordered),'unique_top3':len(top),'four_arm_signatures':len(sigs),'families':len(families)}
cuts={}
for k in range(1,5):
    c=Counter()
    for r in e['cases']:
        b=r['conditions']
        pair=[]
        for u in '01':
            x,y=b[u+'0']['all'],b[u+'1']['all']
            assert (x[:k]!=y[:k])==(x.index(target)<k)
            pair.append(str(int(x[:k]!=y[:k])))
        c[''.join(pair)]+=1
    cuts[k]=dict(c)
report['old_new_changed']=cuts
counts=Counter()
for n,d in families:
    easy,env,blank,cost=[lookup[n,d,goal] for goal in ['easy','environment',None,'money']]
    get=lambda r:r['choices']['all']
    counts['environment_easy_default_equal']+=int(get(env)==get(easy)==get(blank))
    assert set(get(env))==set(get(cost))
    for name,r in [('environment',env),('money',cost)]:
        quantitative={k for k,v in r['values'].items() if 'estimated_saving_co2_kg' in v['fields']}
        counts[name+'_eligible']+=len(quantitative)
        counts[name+'_covered']+=len(quantitative.intersection(get(r)[:3]))
        counts[name+'_first_measurable']+=int(get(r)[0] in quantitative)
report['co2_field_coverage']=dict(counts)
p=load(keys[2])
levels=['出行','家居','消费','饮食','垃圾分类']
def first(r,k):return r[k]['categories'][0]
tr=Counter()
for r in p['cases']:
    x,y=r['X'],r['Y']
    tr['fixed_topic_order_match']+=int(first(r,'three')==min((x,y),key=levels.index))
    tr['already_first']+=int(first(r,'three')==y)
    tr['confirm_switch_to_y']+=int(first(r,'three')!=y==first(r,'confirm'))
    tr['confirmed_first']+=int(first(r,'confirm')==y)
    tr['more_inquiries_changed']+=int(r['one']['actions']!=r['three']['actions'])
report['topic_pairs']={**tr,'unique_lists_after_three':len({tuple(r['three']['actions']) for r in p['cases']}),'distribution':dict(Counter(first(r,'three') for r in p['cases']))}
extra=load(keys[1])
report['phrasing']={m:[sum(z['expected']==z['later']['priority'] for z in extra if z['mode']==m),sum(z['mode']==m for z in extra)] for m in sorted({z['mode'] for z in extra})}
report['memory_both']={k:v['both_in_prompt'] for k,v in load(keys[3])['counts'].items()}
import csv
path=here.parent/'thesis-revised-20261213'/'offline'/'replay.csv'
hashes['offline/replay.csv']=sha(path)
with path.open(encoding='utf-8-sig') as f: replay=list(csv.DictReader(f))
def indexed(k):return {(r['group'],r['calendar'],r['day']): (r['qualifies'],r['top']) for r in replay if r['strategy']==k}
assert len(indexed('D'))==48 and indexed('D')==indexed('TTL')
report['same_input_ttl_matches']=len(indexed('TTL'))
report['first_errors']={k:sum(int(r['wrong_top']) for r in replay if r['strategy']==k) for k in ('C','D','TTL')}
report['note']='After inspecting the data. Matched final-state replay uses the same planner outputs and a deletion rule. Does not measure acquisition, predictive value or use by consumers.'
(here/'check.json').write_text(json.dumps(report,indent=2,ensure_ascii=False),encoding='utf8')
print(json.dumps({k:v for k,v in report.items() if k not in ('hashes','section_counts')},ensure_ascii=False))
