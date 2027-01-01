from pathlib import Path
import hashlib,re,json,docx,pypdfium2 as pdfium
here=Path(__file__).parent
src=next(Path("output/thesis-rewrite-20261029").glob("*.docx"))
pdf=Path.home()/'Desktop'/'论文初稿24120565(6).pdf'
a=pdfium.PdfDocument(pdf)
norm=lambda x:re.sub('[^一-龥a-zA-Z0-9]','',x)
t=''.join(norm(a[i].get_textpage().get_text_range()) for i in range(7,111))
d=docx.Document(src)
out=[];miss=[]
for i,p in enumerate(d.paragraphs):
 if i<95 or not p.text:continue
 s=norm(p.text)
 if len(s)>30 and not any(s[j:j+22] in t for j in range(0,len(s)-22,18)):miss.append(i)
 out.append(str(i)+' '+p.text[:34])
print('unmatched',miss)
(here/'align.json').write_text(json.dumps(dict(sha256={f.name:hashlib.sha256(f.read_bytes()).hexdigest() for f in (src,pdf)},unmatched=miss),indent=2,ensure_ascii=False),encoding='utf8')
print('\n'.join(out[:78]))
