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
        assert len(z.namelist())==len(set(z.namelist()))==71
        files={s.split('/')[1]:z.read(s) for s in z.namelist()}
        assert len(files)==71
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
        assert links==2*['https://doi.org/10.5281/zenodo.22829058']+['https://www.eib.org/en/surveys/climate-survey/all-resources']
        return dict(pages=len(pages),diagnostic_chunks_checked=sum(pages),links=len(links))
def paper(doc,pdf):
    c=j(W/'paper_check.json');stat=j(W/'manuscript_stats.json')
    assert sha(doc)==sha(F/'paper.docx')==c['docx_sha256']
    assert sha(pdf)==sha(F/'paper.pdf')==c['pdf_sha256']
    assert hashlib.sha256(read(F/'manuscript.md').encode()).hexdigest()==stat['sha256']
    assert c['issues']==[] and stat['cjk_body']==c['cjk_main']
    with fitz.open(pdf) as d,fitz.open(S/'word15.pdf') as raw:
        assert len(d)==len(raw)==c['pages']
        assert all(d[i].get_pixmap(matrix=fitz.Matrix(1,1)).digest==raw[i].get_pixmap(matrix=fitz.Matrix(1,1)).digest for i in range(len(d)))
        assert all(p.get_text() or p.number+1 in c['blank'] for p in d)
        t=[norm(p.get_text()) for p in d]
        heads=[k-1 for level,_,k in d.get_toc() if level==1]+[len(d)]
        assert heads[:3]==[2,3,c['first_body_page']-1] and len(heads)==12
        cn,en,*units=[''.join(t[lo:hi]) for lo,hi in zip(heads,heads[1:])]
        ch1,ch2,ch3,ch4,ch5,ch6,refs,apa,apb=units
        assert all('芈凌云' in p for p in (ch2,refs)) and '毕凌云' not in ''.join(t)
        assert '一组配置重合' in ch4 and '表11三个研究问题' in ch1
        page1=next(i-heads[2]+1 for i,p in enumerate(t) if i>=heads[2] and '表11三个研究问题' in p)
        assert f'第{page1}页表11' in norm(read(W/'diagnosis.md'))
        for s in ('中国居民家庭消费碳足迹近20年增长情况及未来趋势研究','芈凌云顾曼杨洁','生态人格及其对城市居民低碳消费行为的影响','石洪景低碳政策','肖寒琼','李鹏李晓珊朱心如','61 IMAI K LI M L Experimental evaluation','10.1080/01621459.2021.1923511'):
            assert norm(s) in refs,s
        for s in ['721名留出受访者','252种五题划分','0.62个百分点','0.29个百分点','19.92个百分点','20.01个百分点','探索性二次分析','192次判断','160次判断']:
            assert norm(s) in t[2],s
        for s in ['252 five-task splits','0.62 percentage points','0.29 points','19.92 percentage points','20.01 percentage points','721 held-out','1,152 removals']:
            assert norm(s) in t[3],s
        for s in ('373个','84个','457个','274人','278人','556个','25.84个','3.16个','式322','24次','134次','52','26','160次','换出','表516','181692','20535','15621','2380','6次为正24次为负','第三题组','48460次','695.91次','595.91次','仍少100次'):
            assert norm(s) in ch5,s
        assert 'caseinputscsv' in apb and 'matchingcheckpy' in apa
        assert all(x in ch3 for x in ('323','324','保持清单不变','接收者')) and '组内交换' in ch4
        assert all(q in ch6 for q in ('个人共同项','交换','消费','事后探索','本地家庭'))
        assert '图54同次数受访者之间交换清单前后的保留率差' in ch5 and '表a3同次数内交换清单的肯定回答计数' in apa
        assert all(norm(s) in refs for s in ('VIAPPIANI P, BOUTILIER C','10.2867/653713','climate-survey/all-resources'))
        assert all(norm(s) in ch3 for s in ('（3-25）','（3-26）','（3-27）','第二个位置应给谁'))
        assert all(norm(s) in ch4 for s in ('第二轮气候调查','第15题','第16题','在线配额','事后相同'))
        for s in ('图5-7','表5-17','少了70项','误读两次','多问218人','220项','173.47人','447.11人','439.97人','167.11人','两次较高'):
            assert norm(s) in ch5,s
        assert all(norm(s) in apa for s in ('wght1','96.65','97.77','98.90','98.28','420.39','253个','123个','home_check.py','mentions_check.py','353个总额'))
        for s in (cn,en,ch5,ch6):
            assert '175' in s and '172' in s and '176' in s
        home=j(W/'home_ceiling.json'); extra=j(W/'mentions.json')
        assert j(W/'home_check.json')['cases']==581
        assert j(W/'mentions_check.json')['small_triples']==1771
        for loc in ('CN','DE'):
            local=home[loc]['unweighted']
            wt=home[loc]['domestic_millionths']
            for k in ('X','Z'):
                assert norm(f"{wt['ceiling'][k]['first']*100/wt['totals']['positive']:.2f}") in apa
            assert norm(f"{min(a['ask_then_fallback'] for a in wt['order'].values())*100/wt['totals']['positive']:.2f}") in apa
            on=extra[loc]['results']['HCS']
            from fractions import Fraction
            assert norm(f"{float(Fraction(on['uniform'])):.2f}") in ch5+apa
            for k in ('X','Z'):
                expected=Fraction(on['ceilings'][k]['expected'])
                assert (norm(f"{float(expected):.2f}") if expected.denominator>1 else str(expected)) in ch5
                assert str(on['ceilings'][k]['minimum_to_match']) in apa
            assert on['confirm']==local['order']['HCS']['ask_then_fallback']
            assert str(on['extra']+local['totals']['eligible']) in ch5 if loc=='CN' else str(on['extra']) in ch5
        m=j(W/'matching.json'); ix=j(W/'matching_check.json')
        assert m['masks']==252 and m['repeats_per_answer']==126 and m['heldout_yes']==2234 and m['test_people']==721
        assert ix['literal_permutations']==4737 and ix['total'][0]==721*252
        assert all(abs(v-w)<1e-5 for v,w in zip(ix['total'][1:],m['totals']))
        for k in ('A','B','C','T','C_minus_T','T_minus_B','C_minus_B'):
            assert norm(f"{abs(100*m['point'][k]):.2f}") in ch5,k
            if '_' in k:
                for band in ('q025','q975'):
                    assert norm(f"{abs(100*m['bootstrap'][k][band]):.2f}") in ch5,(k,band)
        for k in ('C_minus_T','C_minus_B'):
            assert all(norm(f"{abs(100*m['point'][k]):.2f}") in s for s in (cn,en,ch5,ch6))
        k3=m['by_count']['3']
        assert round(k3['hits_B']-k3['hits_T'],2)==695.91 and round(k3['hits_C']-k3['hits_T'],2)==595.91
        assert k3['hits_B']-k3['hits_C']==100 and k3['yes']==48460
        for block in m['by_block']:
            assert norm(f"{100*block['scores']['C_minus_T']:.2f}") in ch5
        for key,ind in zip(('0','1','2','3','4','5','all'),ix['count_table'][:6]+[ix['total']]):
            row=m['by_count'][key]
            assert all(abs(v-row[k])<.00001 for v,k in zip(ind,['occurrences','yes','hits_A','hits_B','hits_C','hits_T']))
            assert all(str(round(v)) in apa for v in ind[:5]),key
            assert norm(f"{ind[-1]:.2f}") in apa,key
        assert m['split_range']['C_minus_T']['positive']==30 and m['split_range']['C_minus_B']['positive']==6
    return {k:v for k,v in c.items() if not k.endswith('sha256')}
def main():
    files=[O/f for f in ['论文盲审修订稿.docx','论文盲审修订稿.pdf','盲审诊断与逐章对照.pdf','实验复核材料.zip']]
    assert not {p.name for p in O.iterdir() if not p.name.startswith('~$') and p not in files and p.name!='desktop.ini'}
    rec,keys,anchors,stats=parse()
    bank=read(P/'citation_support_bank.md')
    refs=[r.split('|') for r in bank.splitlines() if re.match(r'^\|\d+\|',r)]
    assert len(refs)==len(keys)==70
    assert sum('DOI: ' in r[2] for r in refs)==51
    assert all('](<' in r[-2] for r in refs)
    assert sum(int(row[6]) for row in refs)==106 and len(anchors['imai'])==2 and len(anchors['evoi'])==2
    assert '二级题录' not in bank
    assert all(str(i) in read(P/'primary_source_review.md') for i in (2,4,9,10,18,20))
    assert all(r[2]==ref[2] and r[4] in read(F/'manuscript.md') for r,ref in zip(refs,[r for r in rec if r[0]=='ref']))
    d={'inputs_unchanged':sources(),'paper':paper(*files[:2]),'memo':report(files[2]),'replication':replicas(files[3]),
       'references':len(refs),'work_occurrences':sum(int(row[6]) for row in refs),'revision':revision(rec),
       'sha256':{f.name:sha(f) for f in files}}
    d['exclusions']=verify_disclosures(files)
    print(json.dumps(d,ensure_ascii=False,indent=2))
    (W/'completion.json').write_text(json.dumps(d,ensure_ascii=False,indent=2)+'\n',encoding='utf8')
if __name__=='__main__':main()

