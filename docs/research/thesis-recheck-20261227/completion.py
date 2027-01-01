"""Check the four shared files against the source, private prior digests and Word render."""
from compile_source import W,S,O,F,ROOT,P,parse
import hashlib,json,unicodedata,re,zipfile,collections,itertools
from pathlib import Path
from collections import Counter,defaultdict
from exclusion import verify_disclosures
import fitz
def read(f):return f.read_text(encoding='utf-8-sig')
def j(f):return json.loads(read(f))
def sha(f):return hashlib.sha256(f.read_bytes()).hexdigest()
def norm(s):
    return ''.join(re.findall('[a-zA-Z0-9一-鿿]',unicodedata.normalize('NFKC',s))).lower()
def grams(t,n=8):
    return set(t[i:i+n] for i in range(len(t)-n+1))
def revision(rec):
    only=lambda v:''.join(re.findall('[一-鿿]',v))
    originals=[only(t) for i,st,t in j(S/'base.json') if 181<=i<869 and len(only(t))>=35]
    revised=[only(t[1]) for t in rec if t[0]=='p' and t[-1].startswith('ch') and len(only(t[1]))>=35]
    ix=defaultdict(list);sizes=[]
    for i,txt in enumerate(originals):
        g=grams(txt)
        for tok in g:ix[tok].append(i)
        sizes.append(len(g))
    scores=[]
    for txt in revised:
        g=grams(txt)
        counts=Counter(i for tok in g for i in ix.get(tok,[]))
        scores.append(max([0]+[2*ct/(sizes[i]+len(g)) for i,ct in counts.items()]))
    assert len(scores)>150 and len(originals)>160
    return dict(unit='CJK only, at least 35 characters, within-draft comparison. No third-party corpus tested.',
        original_body_paragraphs=len(originals),new_body_paragraphs=len(revised),exact=sum(t in originals for t in revised),
        dice8_at_least_point8=sum(x>=.8 for x in scores),highest_dice8=round(max(scores),4))
def sources():
    marks=j(W/'sources.json')
    prev=ROOT/'output/thesis-upgrade-20261217'
    old=next((Path.home()/'Desktop').glob('论文初稿*(6).pdf'))
    paths=[old,*sorted((ROOT/'论文参考集合').glob('*.caj')),prev/'论文修订稿.docx',prev/'论文修订稿.pdf',ROOT/'开题报告/开题报告.docx']
    assert len(paths)==len(marks)==26
    for p in paths:assert sha(p)==marks['初稿' if p==old else p.name]['sha256']
    return len(paths)
def replicas(pkg):
    with zipfile.ZipFile(pkg) as z:
        assert z.testzip() is None
        assert len(z.namelist())==len(set(z.namelist()))==99
        files={s.split('/')[1]:z.read(s) for s in z.namelist()}
        assert len(files)==99
        for k,v in files.items():
            if k in ('requirements.txt','SHA256SUMS.txt'):continue
            f=W/('annex_readme.md' if k=='README.md' else k)
            assert v==f.read_bytes(),k
        checks={row.split('  ')[1]:row.split('  ')[0] for row in files.pop('SHA256SUMS.txt').decode('utf8').splitlines()}
        assert checks=={n:hashlib.sha256(v).hexdigest() for n,v in files.items()}
        notes=files['README.md'].decode('utf8')
        for data in ['source-prep.R','source-reasons.R','choices.xlsx','eib2019.zip','eib2019methods.docx','eib-questionnaire2.docx']:assert sha(S/data) in notes,data
        assert all(name.endswith(('.py','.json','.csv','.md','.txt')) for name in files)
        return dict(files_including_manifest=len(files)+1,covered=len(checks),external_hashes=6)
def report(f):
    chapters=read(W/'diagnosis.md').strip().split('\n## ')[1:]
    with fitz.open(f) as d:
        assert len(d)==len(chapters)==len(d.get_toc())==10
        pages=[]; links=[]
        for i,(p,ch) in enumerate(zip(d,chapters),1):
            t=norm(p.get_text())
            assert not '\ufffd' in p.get_text()
            bits=[norm(x) for row in ch.splitlines() for x in row.split('|') if norm(x)]
            missing=[b for b in bits if b not in t]
            assert not missing,(i,len(missing),[b[:25] for b in missing][:5])
            pages.append(len(bits))
            for l in p.get_links():links.append(l.get('uri'))
            assert all(b[0]>=42 and b[1]>=18 and b[2]<=p.rect.width-41 and b[3]<=p.rect.height-23 for b in p.get_text('blocks')),i
        assert links==[
          'https://www.eib.org/en/surveys/climate-survey/all-resources',
          'https://proceedings.neurips.cc/paper_files/paper/2010/file/1e6e0a04d20f50967c64dac2d639a577-Paper.pdf',
          'https://doi.org/10.5281/zenodo.22829058',
          'https://fgw.beijing.gov.cn/bmcx/djcx/jzldj/202110/t20211025_2520169.htm']
        return dict(pages=len(pages),diagnostic_chunks_checked=sum(pages),links=len(links))

def prior():
    w15=ROOT/'docs/research/thesis-blind-20261226'
    a=j(S/'prior-hashes.json');b=j(S/'outputs15.json')
    assert len(a)==160 and len(b)==8
    for folder,dx in ((w15,a),(ROOT,b)):
        for file,digest in dx.items():
            assert sha(folder/file)==digest,file
    old=j(w15/'completion.json')
    old_file=ROOT/'output/thesis-blind-20261226/论文盲审修订稿.pdf'
    with fitz.open(old_file) as d:
        empty=[i+1 for i,p in enumerate(d) if not p.get_text().strip() and not p.get_images()]
        assert len(d)==101 and empty==old['paper']['blank']==[2,52,86,92,98],empty
    return dict(preserved=len(a)+len(b),prior_pdf_blank=empty)
def recompute():
    run=j(S/'rerun16.json')
    assert len(run['steps'])==6 and all(n==0 for k,n,t in run['steps'])
    assert run['before']==run['after'] and len(run['before'])==16
    for k,v in run['after'].items():assert sha(W/k)==v,k
    a=j(W/'anchor_check.json')['samples'];b=j(W/'restricted_checks.json')['cases']['k3']
    assert a['all-1']['statuses']==a['all-3']['statuses']==587520
    assert all(x['proposed_extra']==x['proposed_premature']==0 for x in a.values())
    c=a['core-3']
    assert c['statuses']==181440 and c['endpoint_premature']==b['end']['wrong']==288
    assert c['early_full']==b['all']['early']==421584 and c['early_representative']==b['dual']['early']==365788
    assert b['carbon']['early']==364636 and b['money']['early']==365788
    assert all(d['pass']==c['exact_stop']==17880 and d['wrong']==0 for k,d in b.items() if k!='end')
    q=j(W/'ask_check.json')
    for n,obs in ((2,(24192,26288,26288)),(3,(72960,123864,123832))):
        assert tuple(q[f'native-k3-d{n}'][key] for key in ('mass','greedy','minimum'))==obs
    w=j(W/'standby.json')
    for country,counts,low in [('CN',[415,485,74,26],8),('DE',[877,684,226,213],102)]:
        assert w[country]['n']['counts']==counts and w[country]['n']['ambiguity']['HCG']['minimum']==low
    assert j(W/'home_check.json')['cases']==581 and j(W/'mentions_check.json')['small_triples']==1771
    assert len(j(W/'evidence_manifest.json')['sources'])==129
    return dict(frozen_steps=6,outputs_repeated=16,grid_orders=j(W/'anchor_check.json')['counts']['orders'],all_states_per_length=587520,main_states=181440,safe=17880,premature=288)
def paper(doc,pdf,rec,build):
    c=j(W/'paper_check.json');stat=j(W/'manuscript_stats.json')
    assert sha(doc)==sha(F/'paper.docx')==c['docx_sha256']
    assert sha(pdf)==sha(F/'paper.pdf')==c['pdf_sha256']
    assert hashlib.sha256(read(F/'manuscript.md').encode()).hexdigest()==stat['sha256']
    assert c['issues']==[] and stat['cjk_body']==c['cjk_main']>=50000
    assert (c['formulas'],c['fractions'],c['tables'],c['illustrations'],c['references'])==(24,5,36,8,79)
    assert c['blank']==[] and c['verified_internal_links']==c['page_fields']==c['verified_toc']==195
    assert {p.stem for p in (F/'figures').glob('*.png')}=={r[4] for r in rec if r[0]=='fig'}
    with fitz.open(pdf) as d,fitz.open(S/f'word{build}.pdf') as raw:
        assert len(d)==len(raw)==c['pages']==94
        assert all(d[i].get_pixmap(matrix=fitz.Matrix(1,1)).digest==raw[i].get_pixmap(matrix=fitz.Matrix(1,1)).digest for i in range(len(d)))
        assert all(p.get_text().strip() for p in d)
        t=[norm(p.get_text()) for p in d]
        heads=[k-1 for level,_,k in d.get_toc() if level==1]+[len(d)]
        assert heads==[1,2,9,14,23,37,52,76,81,86,89,94],heads
        cn,en,*units=[''.join(t[lo:hi]) for lo,hi in zip(heads,heads[1:])]
        ch1,ch2,ch3,ch4,ch5,ch6,refs,apa,apb=units
        by=dict(zip(['abstract','ch1','ch2','ch3','ch4','ch5','ch6','refs','apA','apB'],[cn+en,*units]))
        seen=Counter();absent=[]
        for row in rec:
            k=row[0]
            if k=='ref':
                zone=refs; strings=[row[2]]
            else:
                zone=by[row[-1]]
                if k in ('p','note','keywords'):strings=[row[1]]
                elif k in ('tab','fig'):
                    strings=[row[2],row[3]]
                    if k=='tab':strings+=list(itertools.chain.from_iterable(row[5]))
                elif k=='heading':strings=[row[2]]
                else:continue
            for s in strings:
                if not norm(s):continue
                if norm(s) not in zone:absent.append((k,str(s)[:40]))
                seen[k]+=1
        assert not absent,(len(absent),absent[:18])
        assert all('芈凌云' in p for p in (ch2,refs)) and '毕凌云' not in ''.join(t)
        for part,names in [
            (cn,['181440','288','421584','365788','24192','456','406','334']),
            (en,['181440','288','421584','365788','24192','456','406','334','constructed examples']),
            (ch1,['满载洗衣','TTM','RAG','工作记忆','短期记忆','多源低碳知识库']),
            (ch3,['命题1','命题2','式（3-14）','（3-16）','Sauer','（3-20）']),
            (ch4,['第15题','第16题','在线配额','一组配置重合','24组','80次']),
            (ch5,['表5-15','表5-17','17880','288','159728','365788','364636','456','26288','123832','123864','1920','0.7143','0.5383','1372','1168']),
            (ch6,['阶段','撤回','住户','样本量','完整清单']),
            (refs,['VIAPPIANI','GOLoVIN','Sauer','10.2867/653713','climate-survey/all-resources','10.1080/01621459.2021.1923511']),
            (apa,['0.1870','0.1157','19.92','0.09','0.41','0.18']),
            (apb,['ask.py','anchors.py','trees.py','restricted.py','demo.py','0.7500','0.6750'])]:
            for name in names:assert norm(name) in part,name
        assert not any(x in ''.join(t) for x in ('第16版','第15版','盲审前','82分自评','论文盲审修订稿'))
        c.update(verified_fragments=dict(seen),pixel_equal_to_word_export=len(d))
    return {k:v for k,v in c.items() if not k.endswith('sha256')}
def main():
    files=[O/f for f in ['论文盲审修订稿.docx','论文盲审修订稿.pdf','盲审诊断与逐章对照.pdf','实验复核材料.zip']]
    assert not {p.name for p in O.iterdir() if not p.name.startswith('~) and p not in files and p.name!='desktop.ini'}
    rec,keys,anchors,stats=parse()
    bank=read(P/'citation_support_bank.md')
    refs=[r.split('|') for r in bank.splitlines() if re.match(r'^\|\d+\|',r)]
    assert len(refs)==len(keys)==79
    assert sum('DOI: ' in r[2] for r in refs)==58
    assert all('](<' in r[-2] for r in refs)
    assert sum(int(row[6]) for row in refs)==109 and len(anchors['imai'])==1 and len(anchors['ecd'])==5 and len(anchors['sauer'])==1 and len(anchors['evoi'])==2
    assert '二级题录' not in bank
    assert all(str(i) in read(P/'primary_source_review.md') for i in (2,4,9,10,18,20))
    assert all(r[2]==ref[2] and r[4] in read(F/'manuscript.md') for r,ref in zip(refs,[r for r in rec if r[0]=='ref']))
    d={'inputs_unchanged':sources(),'paper':paper(*files[:2],rec,'20'),'memo':report(files[2]),'replication':replicas(files[3]),
       'references':len(refs),'work_occurrences':sum(int(row[6]) for row in refs),'revision':revision(rec),
       'sha256':{f.name:sha(f) for f in files}}
    d.update(prior=prior(),experiment=recompute(),exclusions=verify_disclosures(files))
    print(json.dumps(d,ensure_ascii=False,indent=2))
    (W/'completion.json').write_text(json.dumps(d,ensure_ascii=False,indent=2)+'\n',encoding='utf8')
if __name__=='__main__':main()

