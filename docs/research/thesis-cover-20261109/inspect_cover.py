from pathlib import Path
import json
import pdfplumber,pypdfium2 as pdfium
from pypdf import PdfReader
P=Path('D:/应用软件/WeChat/xwechat_files/wxid_8r3pbv461qj022_94de/msg/file/2026-11/论文初稿24120565(6).pdf')
R=Path(__file__).resolve().parent
reader=PdfReader(P)
print('pages',len(reader.pages))
page=reader.pages[0]
with pdfplumber.open(P) as d:
    words=d.pages[0].extract_words(extra_attrs=['fontname','size'])
    print(json.dumps([x for x in words if 400<x['top']<580],ensure_ascii=False,indent=2))
    (R/'cover-chars.json').write_text(json.dumps(d.pages[0].chars,ensure_ascii=False,indent=2,default=str),encoding='utf-8')
ops=page.get_contents().operations
selected=[]
for i,(args,op) in enumerate(ops):
    if op in [b'Tj',b'TJ',b'Tf',b'Tm',b'Td',b'TD']:
        selected.append({'i':i,'operator':op.decode(),'args':str(args)})
(R/'cover-operations.json').write_text(json.dumps(selected,ensure_ascii=False,indent=2),encoding='utf-8')
pdf=pdfium.PdfDocument(str(P));pdf[0].render(scale=1.5).to_pil().save(R/'before-cover.png')
print('PDFium page methods', [x for x in dir(pdf[0]) if any(t in x for t in ['obj','content'])])
print('text',page.extract_text()[-450:])
