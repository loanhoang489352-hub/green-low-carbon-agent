from pathlib import Path
from zipfile import ZipFile,ZIP_DEFLATED
from lxml import etree
from docx import Document
from pypdf import PdfReader
import json,re,hashlib,shutil

ROOT=Path(__file__).resolve().parent
OUT=Path('D:/green-agent/output/thesis-rewrite-20261029')
doc_path=OUT/'论文初稿_开题框架修订版.docx'
pdf_path=doc_path.with_suffix('.pdf')
stats=json.loads((OUT/'交付统计.json').read_text(encoding='utf-8'))
pdf=PdfReader(pdf_path)
assert len(pdf.pages)==stats['pdf_pages']==86
assert stats['body_pages']==77
ref_text='\n'.join(p.extract_text() or '' for p in pdf.pages[stats['references_start_absolute_page']-1:])
numbers=[int(n) for n in re.findall(r'\[(\d+)\]',ref_text)]
assert numbers==list(range(1,74)), numbers
ns={'w':'http://schemas.openxmlformats.org/wordprocessingml/2006/main','m':'http://schemas.openxmlformats.org/officeDocument/2006/math'}
with ZipFile(doc_path) as z:
 xml=etree.fromstring(z.read('word/document.xml'))
 styles=etree.fromstring(z.read('word/styles.xml'))
 assert len(xml.findall('.//m:oMath',ns))==19
 assert not styles.xpath('//w:style[w:name/@w:val="Title"]/w:pPr/w:pBdr',namespaces=ns)
 assert len(xml.findall('.//w:tbl',ns))==14
 text=''.join(xml.xpath('//w:t/text()',namespaces=ns))
 assert '\ufffd' not in text and '[@p' not in text and '\\tag{' not in text
 assert '引用片段仅在自称判断时剔除' in text
 assert '1166通过' in text
 assert not re.search(r'\?{4,}',text)
assert len(Document(doc_path).inline_shapes)==5
restoration=json.loads((ROOT/'route-restoration/restoration-verification.json').read_text(encoding='utf-8'))
assert restoration['byte_identical'] and restoration['other_four_figures_unchanged']
assert (ROOT/'route-restoration/render-comparison.json').is_file()
for name in ['qa-pages-01-29.md','qa-pages-30-58.md','qa-pages-59-86.md','word-guard.md','render-comparison.json']:
 assert (ROOT/name).is_file(), name

qa='''# 最终质量检查记录

本版为开题框架修订版：86页，六章正文77页，约65,683个正文汉字。原55个编号标题逐项一致（第5章重复字修正），73条开题参考文献全部保留且均有文内引用；文末编号1—73连续完整。14张表、5张图和19个原生OMML可编辑公式，1份可更新目录。

使用捆绑Python及Office Math转换工具生成DOCX，由独立隐藏Word 16实例更新目录、分页并导出同源PDF；捆绑Poppler渲染90dpi逐页PNG。捆绑LibreOffice不可用，已采用Word导出替代。没有使用第三方在线文档转换。

三位协作者实际逐页查看原图，覆盖1—29、30—58、59—86页，主任务另复查摘要、目录、公式、图表和修订页。发现并修复英文摘要溢页、文末参考文献稀疏尾页和封面继承蓝色边框。最后一次修订精确了第4.1.2引用与自述门控的范围。重新导出后逐页图像SHA256比较，变化页由主任务再看原图，其余页面与已目视版本一致。完整范围记录与图像比较留在docs/research/thesis-rewrite-20261029/。

随后依用户纠正，图1-1恢复为开题报告原技术路线图；直接提取word/media/image1.png，保留文字、结构、箭头及透明背景，只适配图号和页面尺寸。原图、交付素材与最终DOCX内嵌图的SHA256一致，原始像素1002×692；四张其他图及正文其余内容保留。1.5首段同步原图研究流程，说明满意度和行为改变仍是待实测目标。恢复后重新Word导出、逐页渲染比较并复查变化页及其邻页，详见route-restoration记录。

检查后未见乱码、图像裁切、公式缺失、重叠或意外空白页；跨页表格重复表头。第69页少数英文组件名在窄列中自然折行，字未缺失；第51页图移至下页产生自然留白。目录含摘要和参考文献，正文页码1—77，参考文献78—81。未以放大字号或空白凑页数。

Word Guard为PASS，无占位引用键、原始显示公式或替换乱码。OpenXML结构复查通过：19公式、14表、5图，封面Title边框已移除；PDF参考文献编号连续、最终发布统计和门控精确表述存在于最终文件。

这项质量检查是本次编制的版面与证据核对，不是校方格式认证、73篇全文核验或同行评审。学校正式模板尚未提供，按通用硕士论文版式编制；未核题录状态在专门记录中保留。
'''
(OUT/'质量检查记录.md').write_text(qa,encoding='utf-8')
(ROOT/'final-quality-check.md').write_text(qa,encoding='utf-8')
allowed={'.docx','.pdf','.md','.json','.bib','.py','.png','.svg'}
files=sorted(p for p in OUT.rglob('*') if p.is_file() and p.suffix.lower() in allowed and p.name!='文件清单与SHA256.json')
manifest={'date':'2026-10-29','purpose':'开题框架修订版论文完整包','note':'清单不列自身哈希；ZIP校验另存项目research记录。','files':[{'path':p.relative_to(OUT).as_posix(),'bytes':p.stat().st_size,'sha256':hashlib.sha256(p.read_bytes()).hexdigest()} for p in files]}
mf=OUT/'文件清单与SHA256.json';mf.write_text(json.dumps(manifest,ensure_ascii=False,indent=2),encoding='utf-8')
zip_path=OUT/'论文初稿_开题框架修订版_完整包.zip'
with ZipFile(zip_path,'w',compression=ZIP_DEFLATED) as z:
 for p in files+[mf]: z.write(p,p.relative_to(OUT).as_posix())
with ZipFile(zip_path) as z: assert z.testzip() is None
result={'files':len(files)+1,'zip':str(zip_path),'zip_bytes':zip_path.stat().st_size,'zip_sha256':hashlib.sha256(zip_path.read_bytes()).hexdigest(),'docx_sha256':hashlib.sha256(doc_path.read_bytes()).hexdigest(),'pdf_sha256':hashlib.sha256(pdf_path.read_bytes()).hexdigest(),'structural_checks':'PASS','zip_crc':'PASS'}
(ROOT/'package-verification.json').write_text(json.dumps(result,ensure_ascii=False,indent=2),encoding='utf-8')
print(json.dumps(result,ensure_ascii=False))
