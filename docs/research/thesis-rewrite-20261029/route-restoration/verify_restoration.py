from pathlib import Path
from zipfile import ZipFile
from lxml import etree
from pypdf import PdfReader
import json,hashlib

ROOT=Path(__file__).resolve().parent
OUT=Path('D:/green-agent/output/thesis-rewrite-20261029')
proposal=Path('C:/Users/25034/.codex/attachments/5b0ead4c-d18e-4a2d-8808-9d8b25215e93/开题报告.docx')
def sha(b): return hashlib.sha256(b).hexdigest()
ns={'w':'http://schemas.openxmlformats.org/wordprocessingml/2006/main','a':'http://schemas.openxmlformats.org/drawingml/2006/main','r':'http://schemas.openxmlformats.org/officeDocument/2006/relationships','wp':'http://schemas.openxmlformats.org/drawingml/2006/wordprocessingDrawing','p':'http://schemas.openxmlformats.org/package/2006/relationships'}
def media(z):
 xml=etree.fromstring(z.read('word/document.xml'))
 rels={x.get('Id'):x.get('Target') for x in etree.fromstring(z.read('word/_rels/document.xml.rels'))}
 return [z.read('word/'+rels[x.get('{'+ns['r']+'}embed')]) for x in xml.findall('.//a:blip',ns)],xml
with ZipFile(proposal) as z: original=z.read('word/media/image1.png')
with ZipFile(OUT/'论文初稿_开题框架修订版.docx') as z: current,xml=media(z)
with ZipFile(ROOT/'before/论文初稿_开题框架修订版.docx') as z: previous,_=media(z)
asset=(OUT/'assets/research-route-proposal.png').read_bytes()
assert len(current)==len(previous)==5
assert sha(original)==sha(asset)==sha(current[0])
assert all(sha(a)==sha(b) for a,b in zip(previous[1:],current[1:]))
caption=''.join(xml.xpath('//w:t/text()',namespaces=ns))
assert '图1-1 技术路线图' in caption
assert '研究内容、系统设计与工程验证的对应路线' not in caption
pdf=PdfReader(OUT/'论文初稿_开题框架修订版.pdf')
pages=[i+1 for i,p in enumerate(pdf.pages) if '技术路线图' in (p.extract_text() or '') and '图1-1' in (p.extract_text() or '').replace(' ','')]
assert pages
report={'date':'2026-10-29','original_attachment':'开题报告.docx','original_part':'word/media/image1.png','original_relationship':'rId4','original_image_sha256':sha(original),'output_asset_sha256':sha(asset),'docx_embedded_sha256':sha(current[0]),'byte_identical':True,'pixels':[1002,692],'caption':'图1-1 技术路线图','pdf_pages':len(pdf.pages),'figure_pages':pages,'other_four_figures_unchanged':True,'previous_figure_sha256':sha(previous[0])}
(ROOT/'restoration-verification.json').write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding='utf-8')
(OUT/'技术路线图来源记录.json').write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding='utf-8')
print(json.dumps(report,ensure_ascii=False))
