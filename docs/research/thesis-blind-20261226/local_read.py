"""Look up unencrypted page objects in the user's CAJ-format material. No source copies distributed."""
from pathlib import Path
import re,fitz,hashlib,json
W=Path(__file__).resolve().parent
ROOT=W.parents[2]
S=ROOT/'.dev-run'/W.name
fitz.TOOLS.mupdf_display_errors(False);fitz.TOOLS.mupdf_display_warnings(False)
stats={}
for p in (ROOT/'论文参考集合').glob('*.caj'):
    b=p.read_bytes()
    author=p.stem.split('_')[-1]
    if not b.startswith(b'CAJ'):continue
    objs=list(re.finditer(rb'(\d+)\s+0\s+obj\b',b))
    pages=[o for o in objs if re.search(rb'/Type\s*/Page\b',b[o.start():o.start()+65])]
    if not pages:continue
    # Synthesize a temporary directory of the existing unencrypted page objects in source order for text lookup.
    new_num=max(int(m[1]) for m in objs)+1
    kids=b' '.join(m[1]+b' 0 R' for m in pages)
    doc=b'%PDF-1.5\n'+b[objs[0].start():b.rfind(b'endobj')+6]+b'\n'+str(new_num).encode()+b' 0 obj\n<</Type/Pages/Count '+str(len(pages)).encode()+b'/Kids ['+kids+b']>>\nendobj\n'+str(new_num+1).encode()+b' 0 obj\n<</Type/Catalog/Pages '+str(new_num).encode()+b' 0 R>>\nendobj\ntrailer\n<</Root '+str(new_num+1).encode()+b' 0 R>>\n%%EOF'
    try:
        with fitz.open(stream=doc,filetype='pdf') as f:
            texts=[re.sub(r'\s+','',page.get_text()) for page in f]
    except Exception as e: print(author,type(e).__name__);continue
    stats[author]={'pages':len(texts),'CJK':sum(len(re.findall('[一-龥]',t)) for t in texts)}
    print(author,stats[author],texts[0][:24])
    if author in ['刘月','李小雨','杨莉娜','刘荣','刘雪纯']:
        (S/(author+'.txt')).write_text('\n'.join(f'{j+1} {s}' for j,s in enumerate(texts)),encoding='utf8')
(W/'reading_coverage.json').write_text(json.dumps(stats,ensure_ascii=False,indent=2),encoding='utf8')

