"""Word build for the anonymous reading copy. All content originates in source/*.md."""
from compile_source import *
from word_math import el,make_math
from docx import Document
from docx.shared import Pt,Mm,RGBColor
from docx.enum.style import WD_STYLE_TYPE
from docx.enum.section import WD_SECTION
from docx.enum.text import WD_ALIGN_PARAGRAPH as A, WD_TAB_ALIGNMENT as TA, WD_TAB_LEADER as TL
from docx.enum.table import WD_CELL_VERTICAL_ALIGNMENT as VA, WD_TABLE_ALIGNMENT as HA
from docx.oxml.ns import qn
from datetime import datetime
from collections import defaultdict
import os,zipfile,io
compile()
records,keys,anchors,stats=parse()
doc=Document()
doc.core_properties.author=''
doc.core_properties.title=cn
doc.core_properties.subject='硕士学位论文'
doc.core_properties.comments=''
doc.core_properties.last_modified_by=''
doc.core_properties.keywords=''
doc.core_properties.revision=1
doc.core_properties.created=doc.core_properties.modified=datetime(2026,12,26)
styl=doc.styles;bodyfont='宋体';titlefont='黑体';enfont='Times New Roman'
def attrs(node,props):
    for k,v in props.items():node.set(qn(k),str(v))
def child(node,k):
    c=node.find(qn(k))
    if c is None:c=el(k);node.append(c)
    return c
def font(st,size,ch=bodyfont,bold=False,west=enfont):
    st.font.name=west;st.font.size=Pt(size);st.font.bold=bold;st.font.italic=False;st.font.color.rgb=RGBColor(0,0,0)
    rp=st._element.get_or_add_rPr();rf=child(rp,'w:rFonts')
    for k in list(rf.attrib.keys()):
        if k.lower().endswith('theme'):del rf.attrib[k]
    attrs(rf,{'w:eastAsia':ch,'w:ascii':west,'w:hAnsi':west,'w:cs':west})
    child(rp,'w:lang').set(qn('w:eastAsia'),'zh-CN')
def fmt(p,ls=20,before=0,after=0,align=A.JUSTIFY,first=0,next=False,together=False,widow=False):
    f=p.paragraph_format
    f.line_spacing=Pt(ls) if ls>=3 else ls
    f.space_before=Pt(before);f.space_after=Pt(after)
    f.first_line_indent=Pt(first);f.alignment=align;f.keep_with_next=next
    f.keep_together=together;f.widow_control=widow
    pp=p._element.get_or_add_pPr()
    child(pp,'w:snapToGrid').set(qn('w:val'),'0')
    return p
def make_style(name,sz,ls=20,before=0,after=0,align=A.JUSTIFY,first=0,ch=bodyfont,bold=False,next=False,together=False,widow=False):
    s=styl[name] if name in styl else styl.add_style(name,WD_STYLE_TYPE.PARAGRAPH)
    if name!='Normal':s.base_style=styl['Normal']
    s.hidden=False
    font(s,sz,ch,bold)
    fmt(s,ls,before,after,align,first,next,together,widow)
    return s
make_style('Normal',12,20,first=24,widow=True)
for n,sz in enumerate([16,15,14],1):
    make_style('Heading '+str(n),sz,1.0,[24,16,10][n-1],[18,10,6][n-1],A.CENTER if n==1 else A.LEFT,0,titlefont,n==1,True,True)
make_style('Unlisted',16,1,24,18,A.CENTER,0,titlefont,True,True,True)
make_style('FigCN',10.5,15,3,0,A.CENTER,0,next=True,together=True)
make_style('TabCN',10.5,15,7,0,A.CENTER,0,next=True,together=True)
make_style('FigEN',10.5,14,0,6,A.CENTER,0,next=False,together=True)
make_style('TabEN',10.5,14,0,4,A.CENTER,0,next=True,together=True)
make_style('PaperNote',9,14,3,6,A.JUSTIFY,0,together=True)
make_style('PaperRef',10.5,16,0,0,A.JUSTIFY,0,together=True)
make_style('PaperRunning',10.5,16,0,0,A.CENTER)
make_style('PaperNumber',9,14,0,0,A.CENTER)
make_style('EquationLine',12,1,5,5,A.LEFT,0,together=True)
make_style('KeywordsPaper',12,20,6,0,A.LEFT,0,together=True)
make_style('CellBody',10.5,15,0,0,A.CENTER,0,together=True)
make_style('AbstractEnglish',12,20,0,0,A.JUSTIFY,24,widow=True)
for i in [1,2,3]:
    ts=make_style('TOC '+str(i),12,1,6,0,A.JUSTIFY,0,bodyfont,False,False,True)
    if i in (1,2,3):child(ts._element.get_or_add_pPr(),'w:contextualSpacing').set(qn('w:val'),'1')
    ts.paragraph_format.left_indent=Pt(14*(i-1))
    ts.paragraph_format.tab_stops.add_tab_stop(Mm(149.7),TA.RIGHT,TL.DOTS)
    ts._element.set(qn('w:customStyle'),'0')
    ts._element.set(qn('w:styleId'),'TOC'+str(i))
    child(ts._element,'w:name').set(qn('w:val'),'toc '+str(i))
for s in ['Hyperlink','FollowedHyperlink']:
    h=styl[s] if s in styl else styl.add_style(s,WD_STYLE_TYPE.CHARACTER)
    h.font.color.rgb=RGBColor(0,0,0);h.font.underline=False
settings=doc.settings.element
for node in ['w:mirrorMargins','w:evenAndOddHeaders','w:doNotHyphenateInCaps','w:doNotTrackMoves']:
    child(settings,node).set(qn('w:val'),'1')
child(settings,'w:autoHyphenation').set(qn('w:val'),'0')
for item in settings.iter(qn('w:compatSetting')):
    if item.get(qn('w:name'))=='compatibilityMode':item.set(qn('w:val'),'15')
def field(p,code,cache='1',lock=False):
    r=p.add_run();b=el('w:fldChar',fldCharType='begin');r._r.append(b)
    if lock:b.set(qn('w:fldLock'),'true')
    instr=el('w:instrText');instr.set(qn('xml:space'),'preserve');instr.text=' '+code+' ';r._r.append(instr)
    r._r.append(el('w:fldChar',fldCharType='separate'));p.add_run(cache)
    p.add_run()._r.append(el('w:fldChar',fldCharType='end'))
def section(name='',number='decimal',start=None,typ=WD_SECTION.NEW_PAGE,cover=False):
    if not cover:
        sec=doc.add_section(typ)
        p=doc.paragraphs[-1];fmt(p,1,0,0,A.LEFT,0);child(p._p.get_or_add_pPr(),'w:spacing').set(qn('w:lineRule'),'exact')
        child(p._p.get_or_add_pPr(),'w:spacing').set(qn('w:line'),'20')
        child(child(p._p.get_or_add_pPr(),'w:rPr'),'w:sz').set(qn('w:val'),'2')
    else:sec=doc.sections[0]
    sec.page_width=Mm(210);sec.page_height=Mm(297)
    sec.top_margin=Mm(30);sec.bottom_margin=Mm(25);sec.left_margin=Mm(25);sec.right_margin=Mm(25);sec.gutter=Mm(10)
    sec.header_distance=Mm(16);sec.footer_distance=Mm(15)
    sp=sec._sectPr
    dg=sp.find(qn('w:docGrid'))
    if dg is not None:sp.remove(dg)
    k=child(sp,'w:pgNumType');k.set(qn('w:fmt'),number)
    if start is not None:k.set(qn('w:start'),str(start))
    else:k.attrib.pop(qn('w:start'),None)
    if cover:return
    for obj,n in [(sec.header,name),(sec.even_page_header,'北京交通大学硕士学位论文')]:
        obj.is_linked_to_previous=False
        p=obj.paragraphs[0];p.style='PaperRunning'
        p.add_run(n)
        child(p._p.get_or_add_pPr(),'w:pBdr').append(el('w:bottom',val='single',sz=6,space=4,color='000000'))
    for o in [sec.footer,sec.even_page_footer]:
        o.is_linked_to_previous=False;p=o.paragraphs[0];p.style='PaperNumber';field(p,'PAGE','1')
def add_text(p,s,scholarly=True):
    for t in re.split(r'(\[\d+(?:[,-]\d+)*\])',s):
        if not t:continue
        if t.startswith('[') and t.endswith(']') and re.match(r'^\[\d',t) and scholarly:
            r=p.add_run(t);r.font.superscript=True
            r.font.name=enfont;r.font.size=Pt(11)
        else:
            for v in re.split(r'((?<![a-zA-Z])[a-zA-Zα-ωΑ-Ω](?![a-zA-Z]))',t):
                if not v:continue
                r=p.add_run(v)
                if len(v)==1 and (re.match('[a-zA-Zα-ωΑ-Ω]',v)) and not s.startswith(('For ','In ','The ','A ','Knowing ','Of ','Past ')) and v not in ('A','B','C','D','K','R') and re.search('[一-鿿]',s):r.italic=True
def cover():
    section(cover=True)
    def box(t,sz,bef,ls,ch=bodyfont,b=False):
        p=doc.add_paragraph()
        fmt(p,ls,bef,0,A.CENTER,0,together=True)
        r=p.add_run(t);font(r,sz,ch,b)
        return p
    logo=S/'base1.png'
    if not logo.is_file():
        with zipfile.ZipFile(ROOT/'output/thesis-upgrade-20261217/论文修订稿.docx') as z:logo.write_bytes(z.read('word/media/image1.png'))
    p=doc.add_paragraph();fmt(p,1,28,0,A.CENTER,0)
    r=p.add_run().add_picture(str(logo),width=Mm(78));r._inline.docPr.set('descr','北京交通大学')
    box('硕士学位论文',25,28,40,titlefont)
    box(cn,18,79,33,titlefont,True)
    box('Design and Implementation of a Green Agent\\nBased on Consumer Preference Modeling'.replace('\\n','\n'),16,15,23,bodyfont,True)
    box('学术学位',15,120,25,bodyfont)
    box('二〇二六年十二月',14,58,24,bodyfont)
def toc():
    for i,(name,instr) in enumerate([('目　录',r'TOC \o "1-3" \h \z'),('图清单',r'TOC \h \z \t "FigCN,1"'),('表清单',r'TOC \h \z \t "TabCN,1"')]):
        section(name,'upperRoman')
        doc.add_paragraph(name,style='Unlisted')
        p=doc.add_paragraph();fmt(p,1.0,0,0,A.LEFT,0);field(p,instr,'1')

def cap(k,num,cn,en):
    kind='Fig' if k=='fig' else 'Tab'
    title=('图' if k=='fig' else '表')+num+'　'+cn
    et=('Figure ' if k=='fig' else 'Table ')+num+'  '+en
    doc.add_paragraph(title,style=kind+'CN');doc.add_paragraph(et,style=kind+'EN')
def table(num,name,en,widths,cells,withnote):
    cap('tab',num,name,en)
    ws=[Mm(149.65*int(x)/100) for x in widths.split(',')]
    tbl=doc.add_table(rows=0,cols=len(ws));tbl.alignment=HA.CENTER;tbl.autofit=False
    for q,w in enumerate(ws):tbl.columns[q].width=w
    props=tbl._tbl.tblPr
    width=child(props,'w:tblW');attrs(width,{'w:w':str(Mm(149.65).twips),'w:type':'dxa'})
    borders=child(props,'w:tblBorders')
    for key in ['top','bottom','left','right','insideH','insideV']:
        v=key in ('top','bottom')
        borders.append(el('w:'+key,val='single' if v else 'nil',sz=10 if v else 0,color='000000',space=0))
    margins=child(props,'w:tblCellMar')
    for d,n in [('top',35),('bottom',35),('left',53),('right',53)]:margins.append(el('w:'+d,w=n,type='dxa'))
    small=num in ('5-2','5-3','5-4','5-5','5-6','5-8','5-9','5-10','5-11','5-12','5-13','5-14','5-15','5-16','5-17','A-1','A-2','A-3','B-3','B-1')
    for ri,row in enumerate(cells):
        tr=tbl.add_row()
        trp=tr._tr.get_or_add_trPr();trp.append(el('w:cantSplit'))
        if not ri:trp.append(el('w:tblHeader'))
        for j,(c,z) in enumerate(zip(tr.cells,row)):
            c.width=ws[j];c.vertical_alignment=VA.CENTER
            pr=c._tc.get_or_add_tcPr()
            if not ri:child(pr,'w:tcBorders').append(el('w:bottom',val='single',sz=5,color='000000',space=0))
            p=c.paragraphs[0];p.style='CellBody'
            narrative=num in ('1-1','2-1','3-1','4-1','4-2','4-4','4-5','A-1','B-2','B-4')
            align=A.LEFT if ri and ((narrative and (len(z)>=9 or j==0)) or (j==0 and len(z)>=5 and num not in ['B-1','5-6','5-8'])) else A.CENTER
            fmt(p,13.5 if small else 15,0,0,align,0,next=ri<len(cells)-1 or withnote,together=True)
            add_text(p,z)
            for r in p.runs:
                r.font.size=Pt(9 if small else 10.5)
                if not ri:r.bold=True
        if ri+1==len(cells) and not withnote:
            pass
def figure(num,name,en,tag):
    p=doc.add_paragraph()
    fmt(p,1.0,6,0,A.CENTER,0,next=True,together=True)
    pic=p.add_run().add_picture(str(F/'figures'/(tag+'.png')),width=Mm(149.3))
    pic._inline.docPr.set('descr',name)
    cap('fig',num,name,en)
def eq(num,value):
    p=doc.add_paragraph(style='EquationLine')
    ts=p.paragraph_format.tab_stops
    ts.add_tab_stop(Mm(75),TA.CENTER);ts.add_tab_stop(Mm(149.7),TA.RIGHT)
    p.add_run('\t');p._p.append(make_math(value));r=p.add_run('\t（'+num+'）');r.font.size=Pt(11)
def build():
    cover();lang='zh';front=True
    for i,(tag,*arg) in enumerate(records):
        src=arg.pop()
        if tag=='heading':
            lvl,t=arg
            if lvl==1:
                if t=='摘要':
                    t='摘　要';section(t,'upperRoman',1)
                elif t=='ABSTRACT':
                    section(t,'upperRoman');lang='en'
                else:
                    lang='zh'
                    if front:toc()
                    secname=t.split('　')[-1]
                    section(secname,'decimal',1 if front else None,WD_SECTION.ODD_PAGE)
                    front=False
            if t.startswith('附录') and lvl==1:t=t.replace('　','\n')
            p=doc.add_paragraph(t,style='Heading '+str(lvl))
            if t=='ABSTRACT':
                for x in p.runs:font(x,16,bodyfont,True)
        elif tag=='p':
            p=doc.add_paragraph(style='AbstractEnglish' if lang=='en' else 'Normal')
            if lang=='en':p.add_run(arg[0])
            else:add_text(p,arg[0])
            if i+1<len(records) and records[i+1][0]=='eq' and len(arg[0])<100:p.paragraph_format.keep_with_next=True
        elif tag=='keywords':
            p=doc.add_paragraph(style='KeywordsPaper');p.add_run('KEYWORDS   ' if lang=='en' else '关键词　').bold=True
            p.add_run(arg[0])
        elif tag=='eq':eq(*arg)
        elif tag=='tab':table(*arg,withnote=records[i+1][0]=='note')
        elif tag=='fig':figure(*arg)
        elif tag=='note':
            p=doc.add_paragraph(style='PaperNote');add_text(p,'注　'+arg[0])
        elif tag=='ref':
            n,rf=arg
            p=doc.add_paragraph(style='PaperRef');pf=p.paragraph_format
            pf.left_indent=Pt(25);pf.first_line_indent=Pt(-25);pf.tab_stops.add_tab_stop(Pt(25))
            p.add_run('['+str(n)+']\t')
            child(p._p.get_or_add_pPr(),'w:wordWrap').set(qn('w:val'),'1')
            pf.alignment=A.LEFT
            for z in re.split(r'(https?://\S+|10\.\d{4,9}/\S+)',rf):
                if z:p.add_run(z)
        else:raise ValueError(tag)
    O.mkdir(exist_ok=True,parents=True)
    target=S/('master'+os.getenv('BUILD_NO','')+'.docx')
    doc.save(target)
    with zipfile.ZipFile(target) as z:
        xml=z.read('word/document.xml').decode()
        assert xml.count('<m:oMath>')==28 and xml.count('<w:tbl>')==33 and xml.count('<m:f>')>=9
        print('master',target.name,target.stat().st_size,'sections',len(doc.sections),'math',xml.count('<m:oMath>'),'fractions',xml.count('<m:f>'))
if __name__=='__main__':build()


