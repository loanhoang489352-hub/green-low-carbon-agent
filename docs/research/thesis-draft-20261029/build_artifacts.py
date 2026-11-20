from pathlib import Path
import json, re, html, math, zipfile
from PIL import Image, ImageDraw, ImageFont
from docx import Document
from docx.shared import Pt, Cm, Inches, RGBColor
from docx.enum.text import WD_ALIGN_PARAGRAPH, WD_BREAK, WD_LINE_SPACING
from docx.enum.style import WD_STYLE_TYPE
from docx.enum.section import WD_SECTION_START
from docx.oxml import OxmlElement
from docx.oxml.ns import qn

ROOT=Path(__file__).resolve().parent
OUT=Path(r'D:/green-agent/output/thesis-20261029')
ASSETS=OUT/'assets'; ASSETS.mkdir(parents=True,exist_ok=True)
FONT=Path(r'C:/Windows/Fonts/msyh.ttc')

class Diagram:
 def __init__(self,w=1320,h=720):
  self.w=w;self.h=h;self.im=Image.new('RGB',(w*2,h*2),'white');self.d=ImageDraw.Draw(self.im)
  self.s=[f'<svg xmlns="http://www.w3.org/2000/svg" width="{w}" height="{h}" viewBox="0 0 {w} {h}">', '<rect width="100%" height="100%" fill="white"/>']
 def text(self,x,y,t,size=30,color='#18251f',anchor='mm'):
  lines=t.split('\n');f=ImageFont.truetype(str(FONT),size*2)
  for i,line in enumerate(lines):
   yy=y+(i-(len(lines)-1)/2)*(size*1.45)
   self.d.text((x*2,yy*2),line,font=f,fill=color,anchor=anchor)
   self.s.append(f'<text x="{x}" y="{yy}" dominant-baseline="middle" text-anchor="middle" font-family="Microsoft YaHei,SimSun,sans-serif" font-size="{size}" fill="{color}">{html.escape(line)}</text>')
 def box(self,x,y,w,h,t,fill='#edf5ef',stroke='#50715c',size=30,dash=False):
  self.d.rectangle((x*2,y*2,(x+w)*2,(y+h)*2),fill=fill,outline=stroke,width=3)
  self.s.append(f'<rect x="{x}" y="{y}" width="{w}" height="{h}" rx="4" fill="{fill}" stroke="{stroke}" stroke-width="1.5"'+(' stroke-dasharray="8 5"' if dash else '')+'/>')
  self.text(x+w/2,y+h/2,t,size)
 def arrow(self,pts,color='#496455',dash=False):
  xy=[(int(x*2),int(y*2)) for x,y in pts];self.d.line(xy,fill=color,width=4)
  (x0,y0),(x1,y1)=pts[-2:];a=math.atan2(y1-y0,x1-x0);n=12
  tri=[(x1,y1),(x1-n*math.cos(a-.45),y1-n*math.sin(a-.45)),(x1-n*math.cos(a+.45),y1-n*math.sin(a+.45))]
  self.d.polygon([(int(x*2),int(y*2)) for x,y in tri],fill=color)
  self.s.append('<polyline points="'+' '.join(f'{x},{y}' for x,y in pts)+f'" fill="none" stroke="{color}" stroke-width="2"'+(' stroke-dasharray="8 5"' if dash else '')+'/>')
  self.s.append('<polygon points="'+' '.join(f'{x},{y}' for x,y in tri)+f'" fill="{color}"/>')
 def save(self,name):
  self.im.save(ASSETS/(name+'.png'),dpi=(440,440));(ASSETS/(name+'.svg')).write_text('\n'.join(self.s+['</svg>']),encoding='utf-8')

def figures():
 d=Diagram(h=760)
 for j,(a,b,c) in enumerate([
  ('RQ1 证据充分','来源治理与混合检索','论断支持与证据完整\n独立语义评测待实施'),
  ('RQ2 状态可修正','主画像与三层记忆','更正、范围与隔离\n本轮契约专项已复核'),
  ('RQ3 行动可执行','约束筛选与阶段支持','任务适配与实际行动\n用户研究待实施')]):
  x=60+j*425;d.box(x,55,350,110,a,size=32);d.arrow([(x+175,165),(x+175,275)])
  d.box(x,275,350,130,b,fill='#eaf0f7',stroke='#536b85',size=28);d.arrow([(x+175,405),(x+175,515)])
  d.box(x,515,350,155,c,fill='#faf5e9',stroke='#88764f',size=25)
 d.save('research-route')

 d=Diagram(h=770)
 d.box(35,215,215,110,'用户输入\n账户 / 会话',size=29)
 d.box(330,215,240,110,'短期记忆\n会话消息 SQLite',size=28)
 d.box(665,85,270,110,'工作记忆\n任务范围 / JSON',size=28)
 d.box(665,345,270,110,'长期记忆\n持久记录 / 召回',size=28)
 d.box(1060,220,225,300,'上下文选择\n完整证据字段\n预算与省略标记',fill='#eaf0f7',stroke='#536b85',size=27)
 d.arrow([(250,270),(330,270)])
 d.arrow([(570,245),(615,245),(615,140),(665,140)])
 d.arrow([(570,295),(615,295),(615,400),(665,400)])
 d.arrow([(935,140),(1005,140),(1005,270),(1060,270)])
 d.arrow([(935,400),(1060,400)])
 d.box(330,590,270,110,'确认事实主画像\n来源 / 状态 / 修订',size=28)
 d.box(690,590,310,110,'图投影与私人 Wiki\n派生材料 / 异步总结',fill='#faf5e9',stroke='#88764f',size=27)
 d.arrow([(145,325),(145,645),(330,645)])
 d.arrow([(600,645),(690,645)])
 d.arrow([(1000,645),(1172,645),(1172,520)])
 d.arrow([(465,590),(465,520),(1035,520),(1035,450),(1060,450)])
 d.text(780,493,'确认事实直接投影',size=23)
 d.text(158,540,'明确更新',size=24)
 d.save('memory-profile')

 d=Diagram(h=900)
 d.box(60,45,320,110,'Web / HTTP 入口\n鉴权、身份与限流',size=29)
 d.box(500,45,320,110,'后台聊天任务\n有界并发 / 进程内状态',fill='#eaf0f7',stroke='#536b85',size=27)
 d.box(940,45,320,110,'GreenAgent 编排\n任务理解与业务分流',size=29)
 d.arrow([(380,100),(500,100)]);d.arrow([(820,100),(940,100)])
 d.box(60,300,350,150,'家庭节能\n公式 / 因子 / GUARD\n代码计算与语言解释',size=28)
 d.box(485,300,350,150,'出行服务\n实时导航 / 一般行程\n地图失败与恢复状态',size=28)
 d.box(910,300,350,150,'一般知识与建议\nReAct / 可选 LangGraph\n模型与受控工具',size=27)
 d.arrow([(1100,155),(1100,225),(235,225),(235,300)])
 d.arrow([(660,225),(660,300)])
 d.arrow([(1100,225),(1100,300)])
 d.box(150,565,1020,110,'共享资料服务：公共 Chroma / BM25 · 主画像 SQLite · 三层记忆 · 私人 Wiki',fill='#faf5e9',stroke='#88764f',size=26)
 for x in [235,660,1085]:d.arrow([(x,565),(x,450)])
 d.box(355,765,610,90,'回复与报告：来源、条件、估算及真实回执',size=29)
 d.arrow([(1260,100),(1300,100),(1300,810),(965,810)])
 d.save('system-architecture')

def references():
 rows=json.loads((ROOT/'crossref-verified.json').read_text(encoding='utf-8-sig'));refs={}
 for r in rows:
  if r['status']!='metadata_verified':continue
  m=r['message'];year=m.get('published',m.get('issued',{})).get('date-parts',[[None]])[0][0]
  authors=[(a.get('family','')+', '+a.get('given','')).strip(', ') for a in m.get('author',[])]
  refs[r['key']]={'key':r['key'],'title':m['title'][0],'authors':authors,'year':year,'container':(m.get('container-title')or[''])[0],'volume':m.get('volume',''),'number':m.get('issue',''),'pages':m.get('page',''),'doi':r['doi'],'url':'https://doi.org/'+r['doi'],'type':m.get('type','article'),'verification':'Crossref metadata plus primary abstract/publisher page; no full-text deep-read claim'}
 refs['ipcc2023'].update(title='Climate Change 2023: Synthesis Report',authors=['IPCC'],container='Geneva: IPCC',type='report')
 refs['petty1986'].update(volume='19',container='Advances in Experimental Social Psychology',type='incollection')
 refs['wang2022']['volume']='15'
 refs['reimers2019'].update(pages='3982-3992',verification='ACL Anthology D19-1410 original page/BibTeX overrides Crossref pages 3980-3990; checked 2026-10-29')
 extras=[
 ('statecouncil2021','国务院','国务院关于印发2030年前碳达峰行动方案的通知：国发〔2021〕23号',2021,'政策文件','https://www.mee.gov.cn/zcwj/gwywj/202110/t20211026_957879.shtml','report',''),
 ('lewis2020','Patrick Lewis|Ethan Perez|Aleksandra Piktus|Fabio Petroni|Vladimir Karpukhin|Naman Goyal|Heinrich Küttler|Mike Lewis|Wen-tau Yih|Tim Rocktäschel|Sebastian Riedel|Douwe Kiela','Retrieval-Augmented Generation for Knowledge-Intensive NLP Tasks',2020,'Advances in Neural Information Processing Systems 33','https://papers.nips.cc/paper/2020/hash/6b493230205f780e1bc26945df7481e5-Abstract.html','inproceedings','9459-9474'),
 ('packer2023','Charles Packer|Sarah Wooders|Kevin Lin|Vivian Fang|Shishir G. Patil|Ion Stoica|Joseph E. Gonzalez','MemGPT: Towards LLMs as Operating Systems',2023,'arXiv:2310.08560','https://arxiv.org/abs/2310.08560','misc',''),
 ('yao2023','Shunyu Yao|Jeffrey Zhao|Dian Yu|Nan Du|Izhak Shafran|Karthik Narasimhan|Yuan Cao','ReAct: Synergizing Reasoning and Acting in Language Models',2023,'International Conference on Learning Representations','https://arxiv.org/abs/2210.03629','inproceedings',''),
 ('wu2025','Di Wu|Hongwei Wang|Wenhao Yu|Yuwei Zhang|Kai-Wei Chang|Dong Yu','LongMemEval: Benchmarking Chat Assistants on Long-Term Interactive Memory',2025,'International Conference on Learning Representations','https://arxiv.org/abs/2410.10813','inproceedings',''),
 ('chhikara2025','Prateek Chhikara|Dev Khant|Saket Aryan|Taranjeet Singh|Deshraj Yadav','Mem0: Building Production-Ready AI Agents with Scalable Long-Term Memory',2025,'arXiv:2504.19413','https://arxiv.org/abs/2504.19413','misc',''),
 ('ipmvp2018','Efficiency Valuation Organization','IPMVP: Generally Accepted Principles',2018,'EVO','https://evo-world.org/images/corporate_documents/IPMVP-Generally-Accepted-Principles_Final_26OCT2018.pdf','report',''),
 ('robertson2009','Stephen Robertson|Hugo Zaragoza','The Probabilistic Relevance Framework: BM25 and Beyond',2009,'Foundations and Trends in Information Retrieval','https://www.nowpublishers.com/article/DownloadEBook/INR-019','article','333-389')]
 for key,a,t,y,c,u,ty,p in extras:
  refs[key]={'key':key,'title':t,'authors':a.split('|'),'year':y,'container':c,'url':u,'type':ty,'pages':p,'doi':'','volume':'','number':'','verification':'Verified primary article/report page or original publisher PDF; metadata manually transcribed'}
 refs['robertson2009'].update(doi='10.1561/1500000019',volume='3',number='4',verification='Crossref TLS lookup failed; original publisher PDF supports authors/title/3(4)/333-389; redirected publisher metadata can conflict')
 return refs

def display_ref(r):
 a=r['authors'];s=', '.join(a[:3])+(', et al' if len(a)>3 else '')
 mark='J' if r['type'] in ['article','journal-article'] else ('C' if r['type'] in ['inproceedings','proceedings-article'] else ('M' if r['type']=='incollection' else 'R' if r['type']=='report' else 'EB/OL'))
 v=r.get('volume','');n=r.get('number','');p=r.get('pages','')
 detail=str(r['year'])+(', '+v if v else '')+('('+n+')' if n else '')+(': '+p if p else '')
 return f"{s}. {r['title']}[{mark}]. {r['container']}, {detail}. "+('DOI: '+r['doi']+'. ' if r.get('doi') else '')+r['url']+'.'

def setfont(style,cn='宋体',size=12,bold=False):
 style.font.name='Times New Roman';style.font.size=Pt(size);style.font.bold=bold;style.font.color.rgb=RGBColor(0,0,0)
 rf=style.element.get_or_add_rPr().get_or_add_rFonts();rf.set(qn('w:eastAsia'),cn);rf.set(qn('w:ascii'),'Times New Roman');rf.set(qn('w:hAnsi'),'Times New Roman')

def pagestyle(section,fmt,start=1):
 section.page_height=Cm(29.7);section.page_width=Cm(21);section.top_margin=Cm(2.54);section.bottom_margin=Cm(2.54);section.left_margin=Cm(3);section.right_margin=Cm(2.6)
 section.footer.is_linked_to_previous=False
 num=OxmlElement('w:pgNumType');num.set(qn('w:fmt'),fmt);num.set(qn('w:start'),str(start));section._sectPr.append(num)
 p=section.footer.paragraphs[0];p.alignment=WD_ALIGN_PARAGRAPH.CENTER
 r=p.add_run();fld=OxmlElement('w:fldSimple');fld.set(qn('w:instr'),'PAGE');r._r.append(fld);r.font.size=Pt(10.5)

def mathrun(t):
 r=OxmlElement('m:r');x=OxmlElement('m:t');x.text=t;r.append(x);return r
def frac(a,b):
 f=OxmlElement('m:f');n=OxmlElement('m:num');n.append(mathrun(a));d=OxmlElement('m:den');d.append(mathrun(b));f.extend([n,d]);return f
def nodes(x):
 return [mathrun(x)] if isinstance(x,str) else x if isinstance(x,list) else [x]
def sub(a,b):
 x=OxmlElement('m:sSub');e=OxmlElement('m:e');e.extend(nodes(a));s=OxmlElement('m:sub');s.extend(nodes(b));x.extend([e,s]);return x
def sup(a,b):
 x=OxmlElement('m:sSup');e=OxmlElement('m:e');e.extend(nodes(a));s=OxmlElement('m:sup');s.extend(nodes(b));x.extend([e,s]);return x
def subsup(a,b,c):
 x=OxmlElement('m:sSubSup')
 for tag,val in [('e',a),('sub',b),('sup',c)]:
  child=OxmlElement('m:'+tag);child.extend(nodes(val));x.append(child)
 return x
def fraction(a,b):
 x=OxmlElement('m:f')
 for tag,val in [('num',a),('den',b)]:
  child=OxmlElement('m:'+tag);child.extend(nodes(val));x.append(child)
 return x
def summation(lo,hi,body):
 x=OxmlElement('m:nary');pr=OxmlElement('m:naryPr')
 for tag,val in [('chr','∑'),('limLoc','subSup'),('supHide','0' if hi else '1')]:
  y=OxmlElement('m:'+tag);y.set(qn('m:val'),val);pr.append(y)
 x.append(pr)
 for tag,val in [('sub',lo),('sup',hi),('e',body)]:
  y=OxmlElement('m:'+tag);y.extend(nodes(val));x.append(y)
 return x
def native_equation(key):
 # Direct OMML avoids Word UnicodeMath treating @ as an equation-array separator.
 maps={
 '3-1':[sub('D','i'),mathrun(' = (idᵢ, textᵢ, sourceᵢ, publisherᵢ, regionᵢ, tᵢ, hᵢ, eᵢ)')],
 '3-2':[sub('S','B'),mathrun('(q,d) = '),summation('w∈q','',[mathrun('IDF(w) · '),fraction('f(w,d)(k₁+1)','f(w,d)+k₁(1−b+b|d|/avgdl)')])],
 '3-3':[sub('S','H'),mathrun('(q,d) = 0.6 '),sub('S','V'),mathrun('(q,d) + 0.4 '),sub('S','B'),mathrun('(q,d)')],
 '3-4':[mathrun('C = '),summation('j','',[sub('A','j'),mathrun(' '),sub('EF','j')])],
 '4-1':[mathrun('F = (value, source, status, confidence, unit, period, revision, time)')],
 '4-2':[mathrun('s = min(0.3mw, 1)')],
 '4-3':[sub('p','t+1'),mathrun(' = max(0, min(1, '),sub('p','t'),mathrun(' + '),sub('Δ','t'),mathrun('))')],
 '4-4':[mathrun('θ | '),sub('y','1:n'),mathrun(' ∼ Beta(α + '),summation('i=1','n',sub('y','i')),mathrun(', β + n − '),summation('i=1','n',sub('y','i')),mathrun(')')],
 '4-5':[mathrun('I = min(1, b + 0.2 min('),fraction('l','200'),mathrun(', 1))')],
 '4-6':[sub('I','t+1'),mathrun(' = max(0.05, '),sub('I','t'),mathrun(' · '),sup('2',[mathrun('−'),fraction(sub('d','t'),'h')]),mathrun(')')],
 '5-1':[mathrun('Hit@k = '),fraction('1','N'),mathrun(' '),summation('i=1','N',[mathrun('1('),subsup('R','i','k'),mathrun(' ∩ '),sub('G','i'),mathrun(' ≠ ∅)')])],
 '5-2':[mathrun('MRR@k = '),fraction('1','N'),mathrun(' '),summation('i=1','N',fraction([mathrun('1('),sub('r','i'),mathrun(' ≤ k)')],sub('r','i')))],
 '5-3':[mathrun('Support = '),fraction('具有充分证据的可核查论断数','全部可核查论断数')],
 }
 return maps[key]
EQUATIONS={
 '3-1':['Dᵢ = (idᵢ, textᵢ, sourceᵢ, publisherᵢ, regionᵢ, tᵢ, hᵢ, eᵢ)'],
 '3-2':['S_B(q,d) = ∑_(w∈q) IDF(w) · ',('frac','f(w,d)(k₁+1)','f(w,d)+k₁(1−b+b|d|/avgdl)')],
 '3-3':['S_H(q,d) = 0.6 S_V(q,d) + 0.4 S_B(q,d)'],
 '3-4':['C = ∑_j A_j EF_j'],
 '4-1':['F = (value, source, status, confidence, unit, period, revision, time)'],
 '4-2':['s = min(0.3mw, 1)'],
 '4-3':['p_(t+1) = max(0, min(1, p_t + Δ_t))'],
 '4-4':['θ | y_(1:n) ∼ Beta(α + ∑_i y_i, β + n − ∑_i y_i)'],
 '4-5':['I = min(1, b + 0.2 min(l/200, 1))'],
 '4-6':['I_(t+1) = max(0.05, I_t · 2^(−d_t/h))'],
 '5-1':['Hit@k = ',('frac','1','N'),' ∑_(i=1)^N 1(Rᵢᵏ ∩ Gᵢ ≠ ∅)'],
 '5-2':['MRR@k = ',('frac','1','N'),' ∑_(i=1)^N ',('frac','1(rᵢ ≤ k)','rᵢ')],
 '5-3':['Support = ',('frac','具有充分证据的可核查论断数','全部可核查论断数')],
}
def equation(doc,raw):
 key=re.search(r'\\tag\{([^}]+)\}',raw).group(1)
 p=doc.add_paragraph();p.alignment=WD_ALIGN_PARAGRAPH.CENTER;p.paragraph_format.first_line_indent=Pt(0);p.paragraph_format.line_spacing=1.25;p.paragraph_format.space_before=Pt(6);p.paragraph_format.space_after=Pt(6)
 om=OxmlElement('m:oMath')
 for x in native_equation(key):om.append(x)
 p._p.append(om);p.add_run('    （'+key+'）')

def main():
 figures();refs=references()
 files=['front-matter.md','chapters1-2.md','chapter3.md','chapter4.md','chapter5.md','chapter6.md']
 source='\n\n'.join((ROOT/x).read_text(encoding='utf-8').strip() for x in files)
 keys=[]
 for group in re.findall(r'\[([^\]]*@[a-z0-9][^\]]*)\]',source):
  for k in re.findall(r'@([a-z][a-z0-9]+)',group):
   if k not in keys:keys.append(k)
 missing=set(keys)-set(refs)
 if missing:raise ValueError('Unresolved citations '+str(missing))
 nums={k:i+1 for i,k in enumerate(keys)}
 def replace_cite(m):return '['+','.join(str(nums[k]) for k in re.findall(r'@([a-z][a-z0-9]+)',m.group(0)))+']'
 manuscript=re.sub(r'\[[^\]]*@[a-z0-9][^\]]*\]',replace_cite,source)
 reference_text='\n\n# 参考文献\n\n'+'\n\n'.join(f'[{nums[k]}] '+display_ref(refs[k]) for k in keys)
 manuscript+=reference_text+'\n\n'+(ROOT/'appendices.md').read_text(encoding='utf-8')
 (OUT/'论文初稿.md').write_text(manuscript,encoding='utf-8')
 (OUT/'引用键源稿.md').write_text(source+'\n\n'+(ROOT/'appendices.md').read_text(encoding='utf-8'),encoding='utf-8')
 (ROOT/'reference-ledger.json').write_text(json.dumps([dict(refs[k],number=nums[k]) for k in keys],ensure_ascii=False,indent=2),encoding='utf-8')
 bib=[]
 for k in keys:
  r=refs[k];ty=r['type'];ty=ty if ty in ['article','inproceedings','incollection','report','misc'] else ('inproceedings' if ty=='proceedings-article' else 'article')
  author_field=' and '.join(r['authors'])
  if k in ['ipcc2023','statecouncil2021','ipmvp2018']:author_field='{'+author_field+'}'
  fields={'title':r['title'],'author':author_field,'year':str(r['year']),'url':r['url']}
  fields['journal' if ty=='article' else 'booktitle' if ty in ['inproceedings','incollection'] else 'institution' if ty=='report' else 'howpublished']=r['container']
  for f in ['volume','number','pages','doi']:
   if r.get(f):fields[f]=r[f].replace('-','--') if f=='pages' else r[f]
  bib.append('@'+ty+'{'+k+',\n'+',\n'.join('  '+f+' = {'+v.replace('&',r'\&')+'}' for f,v in fields.items())+'\n}')
 (OUT/'references.bib').write_text('\n\n'.join(bib),encoding='utf-8')
 doc=Document();s=doc.sections[0];pagestyle(s,'decimal');s.different_first_page_header_footer=True
 setfont(doc.styles['Normal']);n=doc.styles['Normal'].paragraph_format;n.first_line_indent=Pt(24);n.line_spacing=Pt(18);n.space_after=Pt(0)
 for name,size in [('Heading 1',16),('Heading 2',14),('Heading 3',12)]:
  setfont(doc.styles[name],'黑体',size,True);p=doc.styles[name].paragraph_format;p.first_line_indent=Pt(0);p.keep_with_next=True;p.space_before=Pt(14 if name!='Heading 3' else 10);p.space_after=Pt(8)
 doc.styles['Heading 1'].paragraph_format.page_break_before=True
 for level in [1,2]:
  name='toc '+str(level)
  st=doc.styles[name] if name in doc.styles else doc.styles.add_style(name,WD_STYLE_TYPE.PARAGRAPH)
  setfont(st,'宋体',10.5);pf=st.paragraph_format;pf.first_line_indent=Pt(0);pf.left_indent=Cm(0 if level==1 else .6);pf.line_spacing=Pt(15);pf.space_before=Pt(0);pf.space_after=Pt(0)
 setfont(doc.styles['Caption'],'宋体',10.5);doc.styles['Caption'].paragraph_format.first_line_indent=Pt(0)
 p=doc.add_paragraph();p.paragraph_format.space_before=Pt(135);p.paragraph_format.first_line_indent=Pt(0);p.paragraph_format.line_spacing=Pt(30);p.alignment=WD_ALIGN_PARAGRAPH.CENTER
 r=p.add_run('基于消费者偏好建模的\n绿色智能体设计与实现');r.font.size=Pt(22);r.bold=True;r._element.get_or_add_rPr().get_or_add_rFonts().set(qn('w:eastAsia'),'黑体')
 for t,space in [('信息管理',70),('学术型硕士学位论文初稿',18),('2026年10月',100)]:
  p=doc.add_paragraph();p.alignment=WD_ALIGN_PARAGRAPH.CENTER;p.paragraph_format.first_line_indent=Pt(0);p.paragraph_format.space_before=Pt(space);p.add_run(t).font.size=Pt(15)
 front=doc.add_section(WD_SECTION_START.NEW_PAGE);front.different_first_page_header_footer=False;pagestyle(front,'lowerRoman')
 blocks=re.split(r'\n\s*\n',manuscript)
 # The first three cover paragraphs have already been typeset.
 start=next(i for i,b in enumerate(blocks) if b.strip()=='# 摘要')
 inrefs=False;body=False
 for b in blocks[start:]:
  b=b.strip()
  if not b:continue
  if b.startswith('# 第1章') and not body:
   p=doc.add_paragraph('目录','Heading 1');p.alignment=WD_ALIGN_PARAGRAPH.CENTER
   f=OxmlElement('w:fldSimple');f.set(qn('w:instr'),'TOC \\o "1-2" \\h \\z \\u');p2=doc.add_paragraph();p2._p.append(f)
   sec=doc.add_section(WD_SECTION_START.NEW_PAGE);pagestyle(sec,'decimal');body=True
  if b.startswith('$$'):
   equation(doc,b);continue
  img=re.fullmatch(r'!\[([^\]]+)\]\(([^)]+)\)',b)
  if img:
   p=doc.add_paragraph();p.paragraph_format.first_line_indent=Pt(0);p.alignment=WD_ALIGN_PARAGRAPH.CENTER;p.paragraph_format.keep_with_next=True;p.paragraph_format.line_spacing=1.0
   p.add_run().add_picture(str(OUT/img.group(2)),width=Cm(15.4))
   cap=doc.add_paragraph(img.group(1),'Caption');cap.alignment=WD_ALIGN_PARAGRAPH.CENTER;continue
  h=re.match(r'^(#{1,3}) (.+)$',b,re.S)
  if h:
   title=h.group(2);inrefs=title=='参考文献'
   if title.startswith('附录'):inrefs=False
   p=doc.add_paragraph(title,'Heading '+str(len(h.group(1))))
   if len(h.group(1))==1:p.alignment=WD_ALIGN_PARAGRAPH.CENTER
   continue
  p=doc.add_paragraph();p.alignment=WD_ALIGN_PARAGRAPH.JUSTIFY
  p.add_run(b.replace('\n',' '))
  if inrefs:
   p.alignment=WD_ALIGN_PARAGRAPH.LEFT
   p.paragraph_format.left_indent=Cm(.7);p.paragraph_format.first_line_indent=Cm(-.7);p.paragraph_format.line_spacing=Pt(16);p.paragraph_format.space_after=Pt(5)
   for r in p.runs:r.font.size=Pt(10.5)
  if b.startswith(('关键词：','Keywords:')):p.paragraph_format.first_line_indent=Pt(0)
 doc.core_properties.title='基于消费者偏好建模的绿色智能体设计与实现';doc.core_properties.author='';doc.core_properties.last_modified_by='';doc.core_properties.subject='信息管理硕士学位论文初稿'
 update=OxmlElement('w:updateFields');update.set(qn('w:val'),'true');doc.settings.element.append(update)
 output=OUT/'论文初稿.docx';doc.save(output)
 # Preserve a self-contained XeLaTeX source; Word is the canonical rendered output.
 tex=[r'\documentclass[12pt,a4paper]{article}',r'\usepackage[margin=2.6cm]{geometry}',r'\usepackage{xeCJK}',r'\setCJKmainfont[AutoFakeBold=true]{SimSun}',r'\setCJKsansfont{SimHei}',r'\setCJKmonofont{FangSong}',r'\usepackage{graphicx,amsmath,amssymb,hyperref}',r'\setcounter{secnumdepth}{0}',r'\emergencystretch=2em',r'\begin{document}']
 def esc(t):
  parts=re.split(r'(https?://[^\s]+|(?:docs|tests)/[A-Za-z0-9_./-]+|source-inventory\.json|evidence-bank\.md)',t)
  out=[]
  for part in parts:
   if part.startswith(('https://','http://')):
    end='.' if part.endswith('.') else '';out.append(r'\url{'+part.rstrip('.')+'}'+end)
   elif part.startswith(('docs/','tests/')) or part in ['source-inventory.json','evidence-bank.md']:
    out.append(r'\path{'+part+'}')
   else:out.append(part.replace('\\',r'\textbackslash{}').replace('&',r'\&').replace('%',r'\%').replace('_',r'\_').replace('#',r'\#'))
  return ''.join(out)
 for b in blocks:
  b=b.strip()
  if not b:continue
  if b.startswith('$$'):
   tex.append(r'\begin{equation}'+b.strip('$').strip()+r'\end{equation}');continue
  img=re.fullmatch(r'!\[([^\]]+)\]\(([^)]+)\)',b)
  if img:
   tex.append(r'\begin{figure}[htbp]\centering\includegraphics[width=\linewidth]{'+img.group(2)+r'}\par\small '+esc(img.group(1))+r'\end{figure}');continue
  h=re.match(r'^(#{1,3}) (.+)$',b,re.S)
  if h:
   tex.append(('\\clearpage\n' if len(h.group(1))==1 else '')+'\\'+{1:'section',2:'subsection',3:'subsubsection'}[len(h.group(1))]+'*{'+esc(h.group(2))+'}')
  else:tex.append(esc(b))
 tex.append(r'\end{document}')
 (OUT/'main.tex').write_text('\n\n'.join(tex),encoding='utf-8')
 stats={'han_characters':len(re.findall(r'[\u4e00-\u9fff]',manuscript)),'characters':len(manuscript),'references':len(keys),'equations':len(re.findall(r'\\tag\{',manuscript)),'figures':len(re.findall(r'!\[',manuscript)),'docx_paragraphs':len(doc.paragraphs),'citation_keys':keys}
 (ROOT/'build-stats.json').write_text(json.dumps(stats,ensure_ascii=False,indent=2),encoding='utf-8');print(json.dumps(stats,ensure_ascii=False))

if __name__=='__main__':main()
