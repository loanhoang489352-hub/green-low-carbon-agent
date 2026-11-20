from pathlib import Path
from zipfile import ZipFile
import re, json, sys, shutil, importlib.util, copy
from lxml import etree
from docx import Document
from docx.shared import Pt, Cm, RGBColor
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.enum.section import WD_SECTION_START
from docx.enum.style import WD_STYLE_TYPE
from docx.oxml import OxmlElement
from docx.oxml.ns import qn

ROOT=Path(__file__).resolve().parent
SRC=ROOT.parent/'thesis-rewrite-20261029'
OUT=ROOT/'candidate'
OUT.mkdir(parents=True,exist_ok=True)
ASSETS=OUT/'assets';ASSETS.mkdir(exist_ok=True)
sys.path.insert(0,str(SRC/'document-deps'))
from latex2mathml.converter import convert
XSL=etree.XSLT(etree.parse('C:/Program Files/Microsoft Office/root/Office16/MML2OMML.XSL'))
MATH='http://schemas.openxmlformats.org/officeDocument/2006/math'

def font(st,size=12,cn='宋体',bold=False):
 st.font.name='Times New Roman';st.font.size=Pt(size);st.font.bold=bold;st.font.color.rgb=RGBColor(0,0,0)
 f=st.element.get_or_add_rPr().get_or_add_rFonts();f.set(qn('w:eastAsia'),cn);f.set(qn('w:ascii'),'Times New Roman');f.set(qn('w:hAnsi'),'Times New Roman')

def section(sec,fmt='decimal',start=None):
 sec.page_width=Cm(21);sec.page_height=Cm(29.7);sec.top_margin=Cm(2.5);sec.bottom_margin=Cm(2.5);sec.left_margin=Cm(3);sec.right_margin=Cm(2.5)
 sec.header_distance=Cm(1.4);sec.footer_distance=Cm(1.3);sec.header.is_linked_to_previous=False;sec.footer.is_linked_to_previous=False
 num=OxmlElement('w:pgNumType');num.set(qn('w:fmt'),fmt)
 if start is not None:num.set(qn('w:start'),str(start))
 sec._sectPr.append(num)
 h=sec.header.paragraphs[0];h.alignment=WD_ALIGN_PARAGRAPH.CENTER;h.paragraph_format.first_line_indent=Pt(0)
 h.add_run('基于消费者偏好建模的绿色智能体设计与实现').font.size=Pt(9)
 p=sec.footer.paragraphs[0];p.alignment=WD_ALIGN_PARAGRAPH.CENTER;p.paragraph_format.first_line_indent=Pt(0)
 r=p.add_run();fld=OxmlElement('w:fldSimple');fld.set(qn('w:instr'),'PAGE');r._r.append(fld);r.font.size=Pt(10.5)

def omath(tex):
 root=XSL(etree.fromstring(convert(tex.strip()).encode('utf-8'))).getroot()
 for r in root.findall('.//'+qn('m:r')):
  pr=OxmlElement('w:rPr');sz=OxmlElement('w:sz');sz.set(qn('w:val'),'22');pr.append(sz)
  fs=OxmlElement('w:rFonts');fs.set(qn('w:ascii'),'Cambria Math');fs.set(qn('w:hAnsi'),'Cambria Math');fs.set(qn('w:eastAsia'),'宋体');pr.append(fs);r.insert(0,pr)
 return root

def text(p,t):
 parts=re.split(r'(\[@p\d{2}\]|\*\*[^*]+\*\*|`[^`]+`|(?<!\$)\$(?!\$)[^$]+\$(?!\$))',t)
 for s in parts:
  if re.fullmatch(r'\[@p\d{2}\]',s):
   r=p.add_run('['+str(int(s[3:5]))+']');r.font.superscript=True;r.font.size=Pt(9)
  elif s.startswith('**') and s.endswith('**'):p.add_run(s[2:-2]).bold=True
  elif s.startswith('`') and s.endswith('`'):
   r=p.add_run(s[1:-1]);r.font.name='Consolas';r.font.size=Pt(10.5)
  elif s.startswith('$') and s.endswith('$'):
   p._p.append(omath(s[1:-1]))
  else:p.add_run(s)

def caption(doc,t,keep=True):
 p=doc.add_paragraph();p.alignment=WD_ALIGN_PARAGRAPH.CENTER;p.paragraph_format.first_line_indent=Pt(0);p.paragraph_format.line_spacing=1.15;p.paragraph_format.space_before=Pt(5);p.paragraph_format.space_after=Pt(5);p.paragraph_format.keep_with_next=keep
 r=p.add_run(t.strip('*'));r.font.size=Pt(10.5)
 return p

def table(doc,rows):
 rows=[[c.strip() for c in row.strip().strip('|').split('|')] for row in rows]
 rows=[r for r in rows if not all(re.fullmatch(r'[-: ]+',c or '-') for c in r)]
 n=len(rows[0]);tab=doc.add_table(rows=0,cols=n);tab.autofit=False
 widths=[15.5/n]*n
 if n==3:widths=[2.5,6.4,6.6]
 if n==4:widths=[3.5,3.7,3.9,4.4]
 if n==5:
  numeric=all(all(re.fullmatch(r'[0-9.]+',row[j]) for row in rows[1:]) for j in [1,2,3])
  widths=[3.7,1.15,1.15,1.15,8.35] if numeric else [2.4,3.2,2.7,2.8,4.4]
 for col,w in zip(tab.columns,widths):col.width=Cm(w)
 for i,data in enumerate(rows):
  row=tab.add_row();pr=row._tr.get_or_add_trPr();ns=OxmlElement('w:cantSplit');pr.append(ns)
  if i==0:pr.append(OxmlElement('w:tblHeader'))
  for j,cell in enumerate(row.cells):
   cell.width=Cm(widths[j]);p=cell.paragraphs[0];p.paragraph_format.first_line_indent=Pt(0);p.paragraph_format.line_spacing=1.15;p.paragraph_format.space_after=Pt(3);p.paragraph_format.space_before=Pt(3);p.paragraph_format.keep_with_next=False
   cell.vertical_alignment=1
   text(p,data[j] if j<len(data) else '')
   if i>0 and re.fullmatch(r'[0-9.]+',data[j]):p.alignment=WD_ALIGN_PARAGRAPH.CENTER
   if i==0:
    shade=OxmlElement('w:shd');shade.set(qn('w:fill'),'EEF3F6');cell._tc.get_or_add_tcPr().append(shade)
   for r in p.runs:r.font.size=Pt(10.5);r.bold=(i==0)
   cp=cell._tc.get_or_add_tcPr();b=OxmlElement('w:tcBorders')
   if i==0:
    for side in ['top','bottom']:
     x=OxmlElement('w:'+side);x.set(qn('w:val'),'single');x.set(qn('w:color'),'193E53');x.set(qn('w:sz'),'8' if side=='top' else '4');b.append(x)
   if i==len(rows)-1:
    x=OxmlElement('w:bottom');x.set(qn('w:val'),'single');x.set(qn('w:sz'),'8');b.append(x)
   cp.append(b)
   mar=OxmlElement('w:tcMar')
   for side in ['left','right']:
    x=OxmlElement('w:'+side);x.set(qn('w:w'),'85');x.set(qn('w:type'),'dxa');mar.append(x)
   cp.append(mar)
 doc.add_paragraph().paragraph_format.space_after=Pt(0)

def tokens(t):
 a=t.splitlines();i=0
 while i<len(a):
  s=a[i].strip()
  if not s:i+=1;continue
  if s.startswith('$$'):
   v=[];i+=1
   while i<len(a) and not a[i].strip().startswith('$$'):v.append(a[i]);i+=1
   i+=1;yield ('math','\n'.join(v));continue
  if s.startswith('```'):
   v=[];i+=1
   while i<len(a) and not a[i].strip().startswith('```'):v.append(a[i]);i+=1
   i+=1;yield ('code','\n'.join(v));continue
  if s.startswith('|'):
   v=[]
   while i<len(a) and a[i].strip().startswith('|'):v.append(a[i]);i+=1
   yield ('table',v);continue
  if re.match(r'^#{1,3} ',s):yield ('heading',s);i+=1;continue
  if re.fullmatch(r'!\[[^\]]+\]\([^)]+\)',s):yield ('image',s);i+=1;continue
  if re.match(r'^(?:\*\*)?(?:[表图](?:\d+|[ABC])-\d+|代码[ABC]-\d+)\s',s):yield ('caption',s);i+=1;continue
  if s.startswith('**') and s.endswith('**') and s.count('**')==2:yield ('topic',s[2:-2]);i+=1;continue
  v=[s];i+=1
  while i<len(a) and a[i].strip() and not re.match(r'^(?:#{1,3} |\$\$|\||!\[|```)',a[i].strip()):v.append(a[i].strip());i+=1
  yield ('paragraph',' '.join(v))

def draw_figures():
 # Generated and visually checked in the separate vector and chart builders.
 for name in ['research-route-proposal','theory-mapping','knowledge-pipeline','memory-profile','system-architecture','experiment-status','interest-evidence','showcase-welcome','showcase-chat','showcase-profile','showcase-graph']:
  assert (ASSETS/(name+'.png')).is_file(),name

def enrich_chapters():
 names=['chapters1-2.md','chapter3.md','chapter4.md','chapter5.md','chapter6.md']
 chunks=[(SRC/n).read_text(encoding='utf-8') for n in names]
 chunks[0]=chunks[0].replace('# 第2章', '![图1-1 技术路线图](assets/research-route-proposal.png)\n\n# 第2章',1)
 chunks[0]+='\n\n![图2-1 三种行为理论与系统设计变量的对应关系](assets/theory-mapping.png)\n'
 chunks[1]=chunks[1].replace('## 3.3 ', '![图3-1 知识治理、双路召回与答案证据衔接流程](assets/knowledge-pipeline.png)\n\n## 3.3 ',1)
 chunks[3]=chunks[3].replace('## 5.2 ',(ROOT/'showcase-section.md').read_text(encoding='utf-8')+'\n\n## 5.2 ',1)
 chunks[3]=chunks[3].replace('### 5.3.1 ', '图5-6将表5-3的本轮计数可视化，各组分母不同，只表示所选工程检查的状态。阶段组的一项失败仍保留，图中没有把检查通过比例解释为知识准确率。\n\n![图5-6 八组工程检查的实际通过与失败计数](assets/experiment-status.png)\n\n### 5.3.1 ',1)
 chunks[3]=chunks[3].replace('### 5.3.3 ', '图5-7呈现同一合成账户的三次重复主题观察。横轴是输入顺序，纵轴是有界兴趣证据分数，连线仅帮助阅读状态累积，不代表自然人学习曲线。\n\n![图5-7 重复主题输入下的有界兴趣证据累积（合成探针）](assets/interest-evidence.png)\n\n### 5.3.3 ',1)
 return '\n\n'.join(chunks)

def bib_entry(r):
 v=r['display'];m=re.match(r'(.+?)\.(.+?)\[([^\]]+)\]\.(.*)',v)
 author,title,kind,rest=m.groups() if m else ('',v,'','')
 yr=re.search(r'(?:19|20)\d{2}',rest);year=yr.group() if yr else ''
 ty='article' if kind=='J' and 'arXiv' not in rest else 'inproceedings' if kind=='C' else 'phdthesis' if kind=='D' else 'incollection' if kind=='M' else 'misc'
 fields={'author':' and '.join(x.strip() for x in author.split(',') if x.strip()),'title':title.strip(),'year':year,'note':v}
 if r.get('url'):fields['url']=r['url']
 if r.get('doi'):fields['doi']=r['doi']
 if ty=='phdthesis':fields['school']='Universität Osnabrück'
 return '@'+ty+'{'+r['key']+',\n'+',\n'.join('  '+k+' = {'+s.replace('&',r'\&').replace('%',r'\%')+'}' for k,s in fields.items() if s)+'\n}'

def main():
 draw_figures()
 refs=json.loads((SRC/'proposal-references.json').read_text(encoding='utf-8'))
 body=enrich_chapters();front=(SRC/'front-matter.md').read_text(encoding='utf-8')
 actual=re.findall(r'^#{1,3} (.+)$',body,re.M);expected=json.loads((SRC/'proposal-outline.json').read_text(encoding='utf-8'))
 expected=[x.replace('绿绿色','绿色') for x in expected]
 norm=lambda s:re.sub(r'\s','',s)
 assert [norm(x) for x in actual]==[norm(x) for x in expected],(actual,expected)
 cites=set(re.findall(r'\[@(p\d{2})\]',body));assert cites=={r['key'] for r in refs},sorted({r['key'] for r in refs}-cites)
 reftext='# 参考文献\n\n'+'\n\n'.join('['+str(r['number'])+'] '+r['display'] for r in refs)
 appendices='\n\n'.join((ROOT/n).read_text(encoding='utf-8') for n in ['appendix-a.md','appendix-b.md','appendix-c.md'])
 source=front+'\n\n'+body+'\n\n'+reftext+'\n\n'+appendices
 (OUT/'引用键源稿.md').write_text(source,encoding='utf-8')
 materialized=re.sub(r'\[@p(\d{2})\]',lambda m:'['+str(int(m.group(1)))+']',source)
 (OUT/'论文初稿.md').write_text(materialized,encoding='utf-8')
 (OUT/'references.bib').write_text('\n\n'.join(bib_entry(r) for r in refs),encoding='utf-8')
 doc=Document();section(doc.sections[0]);doc.sections[0].different_first_page_header_footer=True
 font(doc.styles['Normal']);p=doc.styles['Normal'].paragraph_format;p.first_line_indent=Pt(24);p.line_spacing=Pt(20);p.space_after=Pt(0);p.widow_control=True
 for level,size in [(1,16),(2,14),(3,12)]:
  st=doc.styles['Heading '+str(level)];font(st,size,'黑体',True);p=st.paragraph_format;p.first_line_indent=Pt(0);p.line_spacing=1.3;p.space_before=Pt(0 if level==1 else 12);p.space_after=Pt(10 if level==1 else 6);p.keep_with_next=True;p.page_break_before=(level==1)
 for n in range(1,4):
  key='toc '+str(n);st=doc.styles[key] if key in doc.styles else doc.styles.add_style(key,WD_STYLE_TYPE.PARAGRAPH)
  font(st,10.5);pf=st.paragraph_format;pf.first_line_indent=Pt(0);pf.left_indent=Cm((n-1)*.6);pf.line_spacing=Pt(16);pf.space_after=Pt(0);pf.space_before=Pt(0)
 font(doc.styles['Title'],22,'黑体',True)
 for border in list(doc.styles['Title'].element.iter(qn('w:pBdr'))): border.getparent().remove(border)
 p=doc.add_paragraph(style='Title');p.alignment=WD_ALIGN_PARAGRAPH.CENTER;p.paragraph_format.first_line_indent=Pt(0);p.paragraph_format.space_before=Pt(135);p.paragraph_format.line_spacing=Pt(32)
 r=p.add_run('基于消费者偏好建模的\n绿色智能体设计与实现');r.font.size=Pt(22);r.bold=True;r._element.get_or_add_rPr().get_or_add_rFonts().set(qn('w:eastAsia'),'黑体')
 for title,before in [('信息管理',72),('学术型硕士学位论文初稿',22),('2026年10月',100)]:
  p=doc.add_paragraph();p.alignment=WD_ALIGN_PARAGRAPH.CENTER;p.paragraph_format.first_line_indent=Pt(0);p.paragraph_format.space_before=Pt(before);p.add_run(title).font.size=Pt(15)
 sec=doc.add_section(WD_SECTION_START.NEW_PAGE);section(sec,'lowerRoman',1);sec.different_first_page_header_footer=False
 inrefs=False;body_started=False;eqs=[];table_count=0;figure_count=0
 for kind,val in tokens(source):
  if kind=='heading':
   match=re.match(r'^(#{1,3}) (.+)$',val);level=len(match.group(1));title=match.group(2)
   if title.startswith('第1章') and not body_started:
    p=doc.add_paragraph('目录','Heading 1');p.alignment=WD_ALIGN_PARAGRAPH.CENTER
    fld=OxmlElement('w:fldSimple');fld.set(qn('w:instr'),'TOC \\o "1-3" \\h \\z \\u');doc.add_paragraph()._p.append(fld)
    sec=doc.add_section(WD_SECTION_START.NEW_PAGE);section(sec,'decimal',1);body_started=True
   inrefs=(title=='参考文献') if level==1 else inrefs
   p=doc.add_paragraph(title,'Heading '+str(level))
   if level==1:p.alignment=WD_ALIGN_PARAGRAPH.CENTER
  elif kind=='math':
   match=re.search(r'\\tag\{([^}]+)\}',val);tag=match.group(1) if match else ''
   tex=re.sub(r'\\tag\{[^}]+\}','',val).strip();p=doc.add_paragraph();p.alignment=WD_ALIGN_PARAGRAPH.CENTER;p.paragraph_format.first_line_indent=Pt(0);p.paragraph_format.line_spacing=1.25;p.paragraph_format.space_before=Pt(6);p.paragraph_format.space_after=Pt(6);p._p.append(omath(tex));p.add_run('　（'+tag+'）');eqs.append(tag)
  elif kind=='table':table(doc,val);table_count+=1
  elif kind=='image':
   match=re.fullmatch(r'!\[([^\]]+)\]\(([^)]+)\)',val);p=doc.add_paragraph();p.alignment=WD_ALIGN_PARAGRAPH.CENTER;p.paragraph_format.first_line_indent=Pt(0);p.paragraph_format.line_spacing=1;p.paragraph_format.keep_with_next=True
   p.add_run().add_picture(str(OUT/match.group(2)),width=Cm(15.2));caption(doc,match.group(1),False);figure_count+=1
  elif kind=='caption':caption(doc,val)
  elif kind=='topic':
   p=doc.add_paragraph();p.paragraph_format.first_line_indent=Pt(0);p.paragraph_format.space_before=Pt(8);p.paragraph_format.space_after=Pt(4);p.paragraph_format.keep_with_next=True;p.add_run(val).bold=True
  elif kind=='code':
   lines=val.splitlines()
   for i,line in enumerate(lines):
    p=doc.add_paragraph();pf=p.paragraph_format;pf.first_line_indent=Pt(0);pf.left_indent=Pt(5);pf.right_indent=Pt(5);pf.line_spacing=Pt(12);pf.space_before=Pt(0);pf.space_after=Pt(0);pf.keep_with_next=i<len(lines)-1
    shade=OxmlElement('w:shd');shade.set(qn('w:fill'),'F3F6F7');p._p.get_or_add_pPr().append(shade)
    r=p.add_run(line if line else ' ');r.font.name='Consolas';r.font.size=Pt(9);r._element.get_or_add_rPr().get_or_add_rFonts().set(qn('w:eastAsia'),'宋体')
  else:
   p=doc.add_paragraph();p.alignment=WD_ALIGN_PARAGRAPH.JUSTIFY;text(p,val)
   if inrefs:
    p.alignment=WD_ALIGN_PARAGRAPH.LEFT;p.paragraph_format.left_indent=Cm(.8);p.paragraph_format.first_line_indent=Cm(-.8);p.paragraph_format.line_spacing=Pt(16);p.paragraph_format.space_after=Pt(4)
    for r in p.runs:r.font.size=Pt(10.5)
   if val.startswith(('关键词','Keywords')):p.paragraph_format.first_line_indent=Pt(0)
 doc.core_properties.title='基于消费者偏好建模的绿色智能体设计与实现';doc.core_properties.author='';doc.core_properties.last_modified_by='';doc.core_properties.subject='按开题报告原框架重写的硕士论文初稿'
 field=OxmlElement('w:updateFields');field.set(qn('w:val'),'true');doc.settings.element.append(field)
 doc.save(OUT/'论文初稿_开题框架修订版.docx')
 stats={'body_han':len(re.findall(r'[\u4e00-\u9fff]',body)),'body_characters':len(body),'appendix_han':len(re.findall(r'[\u4e00-\u9fff]',appendices)),'all_han':len(re.findall(r'[\u4e00-\u9fff]',source)),'all_characters':len(source),'original_numbered_headings':len(actual),'references':len(refs),'citation_keys':sorted(cites),'equations':eqs,'tables':table_count,'figures':figure_count,'format':{'paper':'A4','body_font':'SimSun / Times New Roman','body_pt':12,'line_spacing_pt':20,'margins_cm':[2.5,2.5,3,2.5]}}
 (ROOT/'build-stats.json').write_text(json.dumps(stats,ensure_ascii=False,indent=2),encoding='utf-8');print(json.dumps(stats,ensure_ascii=False))

if __name__=='__main__':main()
