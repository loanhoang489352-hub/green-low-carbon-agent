from pathlib import Path
from zipfile import ZipFile
import re,json,hashlib
from lxml import etree
from docx import Document
from pypdf import PdfReader
R=Path(__file__).resolve().parent
S=R.parent/'thesis-rewrite-20261029'
C=R/'candidate'
def sha(p):return hashlib.sha256(p.read_bytes()).hexdigest()
source=(C/'引用键源稿.md').read_text(encoding='utf-8')
body=source[source.index('# 第1章'):source.index('# 参考文献')]
expected=json.loads((S/'proposal-outline.json').read_text(encoding='utf-8'))
normal=lambda x:re.sub(r'\s','',x).replace('绿绿色','绿色')
actual=re.findall(r'^#{1,3} (.+)$',body,re.M)
assert list(map(normal,actual))==list(map(normal,expected))
assert set(re.findall(r'\[@(p\d{2})\]',body))=={f'p{i:02d}' for i in range(1,74)}
original_refs=json.loads((S/'proposal-references.json').read_text(encoding='utf-8'))
for x in original_refs:assert '['+str(x['number'])+'] '+x['display'] in source
docx=C/'论文初稿_核心论证修订版.docx';pdf=docx.with_suffix('.pdf')
ns={'w':'http://schemas.openxmlformats.org/wordprocessingml/2006/main','m':'http://schemas.openxmlformats.org/officeDocument/2006/math','a':'http://schemas.openxmlformats.org/drawingml/2006/main','r':'http://schemas.openxmlformats.org/officeDocument/2006/relationships'}
with ZipFile(docx) as z:
    xml=etree.fromstring(z.read('word/document.xml'))
    text=''.join(xml.xpath('//w:t/text()',namespaces=ns))
    assert '\ufffd' not in text and '[@p' not in text and '\\tag{' not in text
    assert '[[' not in text
    rels={x.get('Id'):x.get('Target') for x in etree.fromstring(z.read('word/_rels/document.xml.rels'))}
    first=xml.find('.//a:blip',ns).get('{'+ns['r']+'}embed')
    assert hashlib.sha256(z.read('word/'+rels[first])).hexdigest()=='71b55843e26eb4e2da5ec38863c8e7f4887359a35c68a8aa631cfd5cc3237536'
    equations=len(xml.findall('.//m:oMath',ns));tables=len(xml.findall('.//w:tbl',ns))
code=json.loads((R/'code-excerpts.json').read_text(encoding='utf-8'))
blocks=re.findall(r'```python\n(.*?)\n```',(R/'appendix-a.md').read_text(encoding='utf-8'),re.S)
assert len(blocks)==len(code)==3
for x,block in zip(code,blocks):
    p=R/'code'/x['excerpt_file'];assert sha(p)==x['excerpt_sha256']
    assert block.splitlines()==p.read_text(encoding='utf-8').rstrip().splitlines()
chapters=[]
for file in ['chapters1-2.md','chapter3.md','chapter4.md','chapter5.md','chapter6.md']:
    content=(R/file).read_text(encoding='utf-8')
    chapters.append({'source':file,'han':len(re.findall(r'[\u4e00-\u9fff]',content)),'sha256':sha(R/file)})
result={'date':'2026-10-31','headings':len(actual),'references':73,'figures':len(Document(docx).inline_shapes),'tables':tables,'native_math_objects':equations,'code_excerpts':3,'code_lines':sum(x['lines'] for x in code),'chapters':chapters,'docx_sha256':sha(docx),'pdf_verified':False}
if pdf.exists():
    pages=[q.extract_text() or '' for q in PdfReader(pdf).pages]
    def find(pattern,after=0):return next(i+1 for i,t in enumerate(pages) if i+1>after and re.search(pattern,t))
    body_start=find(r'\n第\s*1\s*章\s*绪论\s*\n')
    refs=find(r'\n参考文献\s*\n',body_start)
    appendix=find(r'\n附录\s*A\s*核心代码摘录\s*\n',refs)
    numbers=[int(x) for x in re.findall(r'\[(\d+)\]','\n'.join(pages[refs-1:appendix-1]))]
    assert numbers==list(range(1,74))
    result.update({'pdf_pages':len(pages),'front_pages':body_start-1,'body_pages':refs-body_start,'reference_pages':appendix-refs,'appendix_pages':len(pages)-appendix+1,'pdf_verified':True,'pdf_sha256':sha(pdf)})
    page_map=[{'page':i+1,'chars':len(t),'start':t[:180]} for i,t in enumerate(pages)]
    (R/'pdf-map.json').write_text(json.dumps(page_map,ensure_ascii=False,indent=2),encoding='utf-8')
    assert 78<=len(pages)<=82, f'Page budget: {len(pages)}'
(R/'verification.json').write_text(json.dumps(result,ensure_ascii=False,indent=2),encoding='utf-8')
print(json.dumps(result,ensure_ascii=False))
