from pathlib import Path
from zipfile import ZipFile,ZIP_DEFLATED
from lxml import etree
from docx import Document
from pypdf import PdfReader
import json,re,hashlib,shutil,sys
ROOT=Path(__file__).resolve().parent;SRC=ROOT.parent/'thesis-rewrite-20261029'
C=ROOT/'candidate';OUT=Path('D:/green-agent/output/thesis-rewrite-20261029')
def sha(p):return hashlib.sha256(p.read_bytes()).hexdigest()
def dump(p,o):p.write_text(json.dumps(o,ensure_ascii=False,indent=2),encoding='utf-8',newline='')
doc=C/'论文初稿_开题框架修订版.docx';pdf=doc.with_suffix('.pdf')
bs=json.loads((ROOT/'build-stats.json').read_text(encoding='utf-8'))
word=json.loads((ROOT/'word-export.json').read_text(encoding='utf-8-sig'))
p=PdfReader(pdf);texts=[q.extract_text() or '' for q in p.pages]
assert len(p.pages)==word['pages']>65
refs=next(i+1 for i,t in enumerate(texts) if re.search(r'\n参考文献\s*\n',t))
appendix=next(i+1 for i,t in enumerate(texts) if i+1>refs and re.search(r'\n附录\s*A\s*核心代码摘录\s*\n',t))
body_start=word['headings'][0]['absolute_page'];body_pages=refs-body_start
assert body_pages>65
ref_numbers=[int(n) for n in re.findall(r'\[(\d+)\]','\n'.join(texts[refs-1:appendix-1]))]
assert ref_numbers==list(range(1,74))
source=(C/'引用键源稿.md').read_text(encoding='utf-8');body=source.split('# 第1章',1)[1].split('# 参考文献',1)[0]
actual=re.findall(r'^#{1,3}\s+(.+)$','# 第1章'+body,re.M)
expected=json.loads((SRC/'proposal-outline.json').read_text(encoding='utf-8'))
norm=lambda s:re.sub(r'\s','',s).replace('绿绿色','绿色')
assert len(actual)==55 and list(map(norm,actual))==list(map(norm,expected))
assert set(re.findall(r'\[@(p\d{2})\]',body))=={f'p{i:02d}' for i in range(1,74)}
ns={'w':'http://schemas.openxmlformats.org/wordprocessingml/2006/main','m':'http://schemas.openxmlformats.org/officeDocument/2006/math','a':'http://schemas.openxmlformats.org/drawingml/2006/main','r':'http://schemas.openxmlformats.org/officeDocument/2006/relationships'}
with ZipFile(doc) as z:
 xml=etree.fromstring(z.read('word/document.xml'));t=''.join(xml.xpath('//w:t/text()',namespaces=ns))
 assert len(xml.findall('.//m:oMath',ns))==19
 assert len(xml.findall('.//w:tbl',ns))==17
 assert len(Document(doc).inline_shapes)==11
 assert '\ufffd' not in t and '[@p' not in t and '\\tag{' not in t
 assert t.count('[[')==1 and 'Callable[[], Any]' in t
 rels={x.get('Id'):x.get('Target') for x in etree.fromstring(z.read('word/_rels/document.xml.rels'))}
 first=xml.find('.//a:blip',ns).get('{'+ns['r']+'}embed')
 embedded=z.read('word/'+rels[first])
 assert hashlib.sha256(embedded).hexdigest()=='71b55843e26eb4e2da5ec38863c8e7f4887359a35c68a8aa631cfd5cc3237536'
excerpts=json.loads((ROOT/'code-excerpts.json').read_text(encoding='utf-8'))
codeblocks=re.findall(r'```python\n(.*?)\n```',(ROOT/'appendix-a.md').read_text(encoding='utf-8'),re.S)
assert len(excerpts)==len(codeblocks)==6 and sum(x['lines'] for x in excerpts)==95
for x,block in zip(excerpts,codeblocks):
 f=ROOT/'source-snapshots'/x['source'];assert sha(f)==x['file_sha256']
 raw=''.join(f.read_bytes().decode('utf-8-sig').splitlines(keepends=True)[x['start_line']-1:x['end_line']])
 assert hashlib.sha256(raw.encode('utf-8')).hexdigest()==x['excerpt_sha256']
 assert (ROOT/'code'/x['excerpt_file']).read_bytes()==raw.encode('utf-8')
 assert block.splitlines()==raw.rstrip().splitlines()
prov=json.loads((ROOT/'showcase/showcase-provenance.json').read_text(encoding='utf-8'))
assert prov['synthetic_api'] and prov['llm_calls']==prov['external_network_calls']==0
assert prov['script_sha256']==sha(ROOT/'capture_showcase.cjs')
for x in prov['images']:assert sha(ROOT/'showcase'/x['file'])==x['sha256']==sha(C/'assets'/x['file'])
fig_pages=[{'page':i+1,'labels':re.findall(r'图\s*[2345]-\d+[^\n]*',t)} for i,(q,t) in enumerate(zip(p.pages,texts)) if len(q.images)]
stat={'date_completed':'2026-10-30','pdf_pages':len(p.pages),'front_pages':body_start-1,'body_pages':body_pages,'reference_pages':appendix-refs,'appendix_pages':len(p.pages)-appendix+1,'reference_start':refs,'appendix_start':appendix,'body_han':bs['body_han'],'appendix_han':bs['appendix_han'],'original_headings':55,'references':73,'figures':11,'tables':17,'equations':19,'code_excerpts':6,'code_lines':95,'screenshots':4,'checks':'PASS','word_guard':'one checked false positive: Callable[[], Any] in exact source excerpt'}
dump(ROOT/'verification.json',stat);dump(ROOT/'pdf-map.json',[{'page':i+1,'chars':len(t),'images':len(q.images),'start':t[:190],'text_sha256':hashlib.sha256(t.encode()).hexdigest()} for i,(q,t) in enumerate(zip(p.pages,texts))])
print(json.dumps(stat,ensure_ascii=False))
if '--promote' not in sys.argv:sys.exit(0)
for n in ['qa-pages-001-034.md','qa-pages-035-068.md','qa-pages-069-101.md']:
 assert (ROOT/n).is_file(),n
for f in C.iterdir():
 if f.is_file() and f.suffix in {'.docx','.pdf','.md','.bib'}:shutil.copy2(f,OUT/f.name)
for f in (C/'assets').iterdir():shutil.copy2(f,OUT/'assets'/f.name)
dump(OUT/'交付统计.json',stat)
dump(OUT/'核心代码来源与校验.json',excerpts)
dump(OUT/'界面展示来源与校验.json',prov)
codeout=OUT/'核心代码摘录';codeout.mkdir(exist_ok=True)
for f in (ROOT/'code').glob('A-*.py'):shutil.copy2(f,codeout/f.name)
shutil.copy2(ROOT/'capture_showcase.cjs',OUT/'capture_showcase.cjs')
shutil.copy2(ROOT/'word-guard.md',OUT/'Word结构检查.md')
dump(OUT/'技术路线图来源记录.json',{'original_attachment':'开题报告.docx','part':'word/media/image1.png','original_and_embedded_sha256':hashlib.sha256(embedded).hexdigest(),'byte_identical':True,'current_revision':'图表、附录与原型展示增强','other_figures':'四张已按相同科学内容重新设计','figure_pages':fig_pages})
(OUT/'技术路线图恢复说明.md').write_text('''# 开题原技术路线图保留说明

本增强版继续直接嵌入开题原PNG，文字、结构和箭头不重绘；仅按论文图号及尺寸放置。原图和Word内嵌图逐字节一致，SHA见技术路线图来源记录。其余四张示意图按用户新要求重做视觉设计，另外增加四张实际前端合成场景截图和两张既有实验结果图。
''',encoding='utf-8')
(OUT/'编制说明与修改对照.md').write_text(f'''# 图表、附录与智能体展示增强版

完成日期：2026年10月30日。共{stat['pdf_pages']}页：前置{stat['front_pages']}页、六章正文{stat['body_pages']}页、参考文献{stat['reference_pages']}页、附录{stat['appendix_pages']}页。正文{stat['body_han']:,}汉字，附录约{stat['appendix_han']:,}汉字。

沿用开题六章55个编号标题和73条参考文献，开题原技术路线图保持原样。四张自绘图采用统一深蓝、墨绿与铜色角色，重做分组、数据流、字体、端口和留白；17张表统一三线边框与表头，数值列按内容分配宽度。

第5.1加入四张实际前端截图：对话入口、家庭节能建议、分域画像、画像图谱。页面和操作为真实前端，账户、资料、回复与接口均为合成演示；没有访问生产、真实用户或外部模型。第5.3加入八组检查计数图和兴趣证据累积图，沿用原187项结果及已有合成探针，不增加虚构实验。

附录A包含6段95行核心代码，保留连续源码和哈希；附录B介绍架构、存储边界与8个关键入口；附录C介绍展示条件和复现。代码源于冻结快照，不等同于此前187项受测源码或已发布版本。完整文件快照留在项目研究目录，交付仅含必要摘录。

现共有11幅图、17张表、19个可编辑Word公式。SVG为6张后绘矢量图的编辑源，开题PNG及四张界面截图保留其来源像素。DOCX/PDF、Markdown和BibTeX为活动版本，源稿/附录/结果来源、质量记录与清单一并交付。学校正式模板未提供，沿用A4、正文小四12pt和固定20pt行距；代码以9pt等宽体呈现，长源码行仅由Word软换行，不篡改语句。

原73篇题录待核项目见文献核验说明。测试、模型或用户效果的边界见实验来源与结果说明。本轮未改业务源码、测试、生产数据、检索参数或部署；未重跑187项实验，也没有自然人效果数据。
''',encoding='utf-8')
qa=f'''# 最终质量检查

本增强版{stat['pdf_pages']}页、正文{stat['body_pages']}页，55个原编号标题和73条文献保留，11图17表19原生公式，附录A/B/C及6段95行代码。通过Word更新目录并导出同源PDF，以Poppler90dpi渲染全部页面。三段逐页原图检查覆盖1—34、35—68、69—101页，主任务另查图、截图、表格和代码长行；修订页另行复检。

原开题图SHA与最终内嵌图一致；6片代码与冻结快照、JSON、摘录文件和Markdown逐行/字节匹配；4张截图与捕获脚本的哈希和1920×1440尺寸对应，真实前端和合成API明确。附录B的表和入口来源均按本轮实现范围描述。没有未解析引文、乱码、缺图或公式缺失。

原始Word Guard报告只有一项“[[”命中：精确源码中的Callable[[], Any]类型标注，属于已逐处确认的误报；全文只有这一个命中，没有未替换占位符。未改写工具原始FAIL报告，结构复查和人工核对单列通过。

此检查不等同于校方模板认证、73篇全文核验、自然人研究或线上模型效果验收。详细逐页和方法复核记录保留在docs/research/thesis-visual-20261029/。
'''
(OUT/'质量检查记录.md').write_text(qa,encoding='utf-8');(ROOT/'final-quality-check.md').write_text(qa,encoding='utf-8')
(OUT/'新增图表与附录说明.md').write_text('''# 新增材料来源

四张架构/机制图为原创可编辑SVG，参考本地论文图集的分组与留白，不复制其研究结论或原图片。两张结果图从既有187项检查及0.3/0.6/约0.9合成探针绘制，无新增用户分数。四张界面图由capture_showcase.cjs加载实际前端、独立合成账户和固定API捕获。核心代码由冻结源码提取并保留行号和SHA。旧版文件在项目research/thesis-visual-20261029/before中备份。
''',encoding='utf-8')
allowed={'.docx','.pdf','.md','.json','.bib','.py','.png','.svg','.cjs'}
files=sorted(f for f in OUT.rglob('*') if f.is_file() and f.suffix.lower() in allowed and f.name!='文件清单与SHA256.json')
manifest={'date':'2026-10-30','revision':'图表、附录与智能体展示增强版','files':[{'path':f.relative_to(OUT).as_posix(),'bytes':f.stat().st_size,'sha256':sha(f)} for f in files]}
mf=OUT/'文件清单与SHA256.json';dump(mf,manifest)
archive=OUT/'论文初稿_开题框架修订版_完整包.zip'
with ZipFile(archive,'w',ZIP_DEFLATED) as z:
 for f in files+[mf]:z.write(f,f.relative_to(OUT).as_posix())
with ZipFile(archive) as z:
 assert z.testzip() is None
 assert all(hashlib.sha256(z.read(x['path'])).hexdigest()==x['sha256'] for x in manifest['files'])
result={'files':len(files)+1,'zip_bytes':archive.stat().st_size,'zip_sha256':sha(archive),'docx_sha256':sha(OUT/doc.name),'pdf_sha256':sha(OUT/pdf.name),'crc_and_manifest':'PASS'}
dump(ROOT/'package-verification.json',result);print(json.dumps(result,ensure_ascii=False))
