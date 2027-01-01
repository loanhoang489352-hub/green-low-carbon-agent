"""Validate saved files, ordering, section anchors and results. Local files only."""
from pathlib import Path
import fitz,docx,hashlib,json,re,zipfile
from docx.oxml.ns import qn
here=Path(__file__).resolve().parent
root=here.parents[2]
target=root/'output/thesis-revised-20261213'
pdf=target/'论文修订稿.pdf'
word=target/'论文修订稿.docx'
title='基于消费者偏好建模的绿色智能体设计与实现'
sha=lambda x:hashlib.sha256(x.read_bytes()).hexdigest()
norm=lambda t:re.sub(r'\s+','',t)
j=lambda x:json.loads(x.read_text(encoding='utf8'))
src_map=j(here/'align.json')['sha256']
for f in (Path.home()/'Desktop'/'论文初稿24120565(6).pdf',next((root/'output/thesis-rewrite-20261029').glob('*.docx'))):
    assert sha(f)==src_map[f.name]
with zipfile.ZipFile(word) as z:
    assert z.testzip() is None
    original=next(hashlib.sha256(z.read(n)).hexdigest() for n in z.namelist() if n.startswith('word/media/') and hashlib.sha256(z.read(n)).hexdigest().startswith('71b55843'))
d=docx.Document(word)
P=fitz.open(pdf)
text=[norm(p.get_text()) for p in P]
assert title in text[0] and d.core_properties.title==title
assert '论文总页数*'+str(len(text)) in text[-1]
assert not any(s in ''.join(text) for s in ('错误!','错误！','书签未定义','未找到引用源','�','待更新','???'))
q=d.paragraphs
toc=[p.text.rsplit('\t',1) for p in q if p.style.name.lower().startswith('toc ')]
pages={n:int(k) for n,k in toc if k.isdigit()}
missing=[(n,k) for n,k in pages.items() if norm(n) not in text[k+6]]
print('toc pages',len(pages),'unmatched',missing)
start=next(i for i,p in enumerate(q) if p.style.name=='Heading 1' and p.text.startswith('第1章'))
stop=next(i for i,p in enumerate(q) if p.style.name=='Heading 1' and p.text=='参考文献')
body='\n'.join(p.text for p in q[start:stop])
captions=[p.text for p in q[start:] if re.match(r'^[图表][1-6A-D]-\d+ ',p.text)]
cap_pages={c:[i+1 for i,p in enumerate(text[7:],7) if norm(c) in p] for c in captions}
print('captions',len(captions),'not unique',[(c,p) for c,p in cap_pages.items() if len(p)!=1])
order=list(dict.fromkeys(map(int,re.findall(r'\[(\d+)\]',body))))
print('ref order',order==list(range(1,80)))
assert set(order)==set(range(1,80))
for i in range(1,80): assert q[stop+i].text.startswith(f'[{i}] ')
assert len(q[stop+80].text)<40
assert len(d.tables)==28 and len(d.inline_shapes)==13 and len(d._element.xpath('.//m:oMath'))==21
tables=[[[cell.text for cell in row.cells] for row in tab.rows] for tab in d.tables[:-1]]
test=j(here/'offline/results.json')
fields='temporary_omitted temporary_lost_top temporary_illegal_top refusal_top revision_wrong_top wrong_top'.split()
assert tables[17][1:]==[[s]+[str(test['main'][s][f]) for f in fields] for s in 'ABCD']
assert tables[18][-1][1:]==['6','10','4']
assert tables[22][1][1:]==['0/10','0/10','0/10','7/10','15/17']
assert tables[22][2][1:]==['10/10']*4+['12/17']
assert '29、15、11和4次' in text[2] and '29,15,11and4' in text[3]
splits={}
for idx,t in enumerate(tables):
    loc=[i+1 for i,p in enumerate(text) if norm(''.join(t[0])) in p]
    if len(loc)>1:
        splits[idx]=loc
        assert norm(t[1][0]) in text[loc[0]-1],(idx,loc)
print('tables with repeated header',splits)
stats=dict(hashes={x.name:sha(x) for x in [word,pdf,target/'实验复算与文献对照.zip']},unchanged=src_map,roadmap=original,physical_pages=len(text),body_chars=len(re.findall('[一-龥]',body)),toc_matched=len(pages)-len(missing),toc_missing=missing,reference_count=len(order),first_reference_order=order==list(range(1,80)),embedded_images=len(d.inline_shapes),word_tables=len(d.tables),equations=len(d._element.xpath('.//m:oMath')),chapters={n:k for n,k in pages.items() if n.startswith('第') or n.startswith('附录') or n=='参考文献'},sections=pages,caption_pdf_pages=cap_pages,split_headers=splits)
print({k:v for k,v in stats.items() if k not in ['sections','caption_pdf_pages']})
(here/'validation.json').write_text(json.dumps(stats,ensure_ascii=False,indent=2),encoding='utf8')
assert not missing and stats['first_reference_order']
