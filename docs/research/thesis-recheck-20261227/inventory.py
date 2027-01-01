"""Read-only source inventory. Private text extracts stay in the ignored work area."""
from pathlib import Path
import re, sys, json, hashlib, shutil, zipfile
import docx
from docx.oxml.ns import qn
W=Path(__file__).resolve().parent
ROOT=W.parents[2]
S=ROOT/'.dev-run'/W.name
S.mkdir(parents=True,exist_ok=True)
M=ROOT/'docs/PROJECT_MEMORY.md'
if not (S/'PROJECT_MEMORY.before.md').exists():shutil.copyfile(M,S/'PROJECT_MEMORY.before.md')
base=ROOT/'output/thesis-upgrade-20261217'
def sha(p):return hashlib.sha256(p.read_bytes()).hexdigest()
old=next(p for p in (Path.home()/'Desktop').glob('论文初稿*(6).pdf'))
marks=(ROOT/'docs/research/thesis-comparison-20261213/reading.md').read_text(encoding='utf8')
arch=(ROOT/'docs/research/thesis-upgrade-20261217/validation.json').read_text(encoding='utf8')
hashes={}
for p in [old,*sorted((ROOT/'论文参考集合').glob('*.caj')),*sorted(base.glob('*.docx')),*sorted(base.glob('*.pdf')),ROOT/'开题报告/开题报告.docx']:
    sig=sha(p)
    key='初稿' if p==old else p.name
    hashes[key]=dict(sha256=sig,prior_match=sig in marks+arch,kind=p.read_bytes()[:4].hex())
print(len(hashes),sum(x['prior_match'] for x in hashes.values()))
if (W/'sources.json').exists():assert hashes==json.loads((W/'sources.json').read_text(encoding='utf8'))
(W/'sources.json').write_text(json.dumps(hashes,ensure_ascii=False,indent=2),encoding='utf8')
if '--pdf' in sys.argv:
    import fitz
    for name,p in [('old',old),('base',base/'论文修订稿.pdf')]:
        with fitz.open(p) as f:
            (S/(name+'pdf.txt')).write_text(''.join(f"\n#physical {i+1}\n"+page.get_text() for i,page in enumerate(f)),encoding='utf8')
            print(name,len(f))
    sys.exit()
def mapdoc(p,name):
    d=docx.Document(p); lines=[]; cts={}; h='front'; rows=[]; refs=[]
    for i,p in enumerate(d.paragraphs):
        t=p.text.strip(); style=p.style.name
        lines.append(f'{i} {style} {t}')
        if style in ['Heading 1','Heading 2']:
            h=t;cts[h]=[i,0]
        if h in cts:cts[h][1]+=len(re.findall('[一-龥]',t))
        if re.match(r'^\[\d+\]',t):refs.append(t)
        rows.append((i,style,t))
    (S/(name+'.txt')).write_text('\n'.join(lines),encoding='utf8')
    (S/(name+'.json')).write_text(json.dumps(rows,ensure_ascii=False,indent=1),encoding='utf8')
    (S/(name+'_tables.txt')).write_text('\n'.join(f'{i} ({len(t.rows)}x{len(t.columns)})\n'+'\n'.join(' | '.join(dict.fromkeys(c.text for c in row.cells)) for row in t.rows) for i,t in enumerate(d.tables)),encoding='utf8')
    if name=='base':
        (S/'oldrefs.txt').write_text('\n'.join(refs),encoding='utf8')
        (W/'distribution.json').write_text(json.dumps(cts,ensure_ascii=False,indent=1),encoding='utf8')
        print('\n'.join(f'{i:<4} {h} {n}' for h,(i,n) in cts.items()))
    print(name,'paragraphs',len(d.paragraphs),'sections',len(d.sections),'tables',len(d.tables),'figs',len(d.inline_shapes),'references',len(refs))
mapdoc(base/'论文修订稿.docx','base')
mapdoc(ROOT/'开题报告/开题报告.docx','proposal')

