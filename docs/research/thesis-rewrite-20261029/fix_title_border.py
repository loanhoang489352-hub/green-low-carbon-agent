from pathlib import Path
from zipfile import ZipFile
from lxml import etree
import os
p=Path('D:/green-agent/output/thesis-rewrite-20261029/论文初稿_开题框架修订版.docx')
tmp=p.with_suffix('.border-fix.docx')
ns={'w':'http://schemas.openxmlformats.org/wordprocessingml/2006/main'}
with ZipFile(p) as src, ZipFile(tmp,'w') as dst:
 for entry in src.infolist():
  data=src.read(entry.filename)
  if entry.filename=='word/styles.xml':
   root=etree.fromstring(data)
   for border in root.xpath('//w:style[w:name/@w:val="Title"]/w:pPr/w:pBdr',namespaces=ns): border.getparent().remove(border)
   data=etree.tostring(root,encoding='UTF-8',xml_declaration=True,standalone=True)
  dst.writestr(entry,data)
os.replace(tmp,p)
print('Removed inherited Title border; all other ZIP parts preserved.')
