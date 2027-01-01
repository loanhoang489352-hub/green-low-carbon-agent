from pathlib import Path
import docx, re, hashlib, json, sys
from docx.shared import Pt,Cm
from docx.enum.text import WD_ALIGN_PARAGRAPH as Align
from docx.enum.table import WD_TABLE_ALIGNMENT,WD_CELL_VERTICAL_ALIGNMENT
from docx.oxml import OxmlElement as el
from docx.oxml.ns import qn
from docx.text.paragraph import Paragraph
from docx.table import Table
from docx.document import Document
from docx.enum.style import WD_STYLE_TYPE
from copy import deepcopy
import front,figures
here=Path(__file__).resolve().parent
root=here.parents[2]
out=root/'output/thesis-revised-20261213'
out.mkdir(exist_ok=True)
src=next((root/'output/thesis-rewrite-20261029').glob('*.docx'))
assert hashlib.sha256(src.read_bytes()).hexdigest()==json.loads((here/'align.json').read_text(encoding='utf8'))['sha256'][src.name]
d=docx.Document(src)
q=d.paragraphs
refs={int(i):s for i,s in json.loads((here/'original-refs.json').read_text(encoding='utf8')).items()}
refs.update({int(i):t for i,t in re.findall(r'^\[(7[4-9])\] (.*)$',(here/'sources.md').read_text(encoding='utf8'),re.M)})
assert len(refs)==79 and len(q)==855
def remove(p):
    p._p.getparent().remove(p._p)
def run(p,t,size=12,bold=None,face='宋体'):
    r=p.add_run(t)
    r.font.name='Times New Roman'
    r.font.size=Pt(size)
    r.bold=bold
    r._r.rPr.rFonts.set(qn('w:eastAsia'),face)
    return r
def clean(p):
    p.paragraph_format.first_line_indent=Pt(0)
    p.paragraph_format.space_after=Pt(0)
    p.paragraph_format.space_before=Pt(0)
    p.paragraph_format.line_spacing=1.15
def paragraph(anchor,s):
    p=anchor.insert_paragraph_before()
    if s.startswith('#'):
        h,t=s.split(' ',1)
        p.style='Heading '+str(len(h))
        p.add_run(t)
        p.alignment=Align.CENTER if len(h)==1 else Align.LEFT
        p.paragraph_format.keep_with_next=True
    elif s[0]=='%':
        clean(p);p.alignment=Align.CENTER
        p.paragraph_format.space_before=Pt(5)
        p.paragraph_format.space_after=Pt(5)
        p.paragraph_format.keep_with_next=s[1]=='表'
        run(p,s[1:],10.5)
    elif s[0]=='&':
        clean(p);p.alignment=Align.CENTER;p.paragraph_format.keep_with_next=True
        p.add_run().add_picture(str(here/s[1:]),width=Cm(15.05))
    elif s[0]=='=':
        clean(p);p.alignment=Align.CENTER
        p.paragraph_format.space_before=Pt(6);p.paragraph_format.space_after=Pt(6)
        t,num=s[2:].split('　（')
        math=el('m:oMath')
        for frag in re.split(r'(ₜⱼ|ₜ|ⱼ|ᴄ|ᴅ)',t):
            if not frag:continue
            m=el('m:r')
            mt=el('m:t');mt.set(qn('xml:space'),'preserve');mt.text=frag
            m.append(mt);math.append(m)
        p._p.append(math)
        run(p,'　（'+num,11)
    elif s.startswith(':'):
        p.paragraph_format.first_line_indent=Pt(0); run(p,s[1:],11)
    else:
        p.alignment=Align.JUSTIFY
        for t in re.split(r'((?:\[\d+\])+)',s):
            if t:
                ref=bool(re.fullmatch(r'(?:\[\d+\])+',t))
                r=run(p,t,9 if ref else 12)
                if ref:r.font.superscript=True
    return p
def table(anchor,title,width,rows):
    paragraph(anchor,'%'+title)
    w=list(map(float,width.split(',')))
    assert sum(w)<15.5 and all(len(row)==len(w) for row in rows),title
    t=d.add_table(rows=len(rows),cols=len(w))
    anchor._p.addprevious(t._tbl)
    t.alignment=WD_TABLE_ALIGNMENT.CENTER;t.autofit=False
    for k,v in enumerate(w):t.columns[k].width=Cm(v)
    for j,row in enumerate(t.rows):
        r=row._tr.get_or_add_trPr();r.append(el('w:cantSplit'))
        if not j:r.append(el('w:tblHeader'))
        for k,c in enumerate(row.cells):
            c.width=Cm(w[k]);c.vertical_alignment=WD_CELL_VERTICAL_ALIGNMENT.CENTER
            b=el('w:tcBorders')
            for side,sz in [('top',10 if not j else 0),('bottom',10 if j==len(rows)-1 else 6 if not j else 0)]:
                a=el('w:'+side);a.set(qn('w:val'),'single' if sz else 'nil')
                a.set(qn('w:sz'),str(sz));a.set(qn('w:color'),'222222')
                b.append(a)
            c._tc.get_or_add_tcPr().append(b)
            p=c.paragraphs[0];clean(p)
            p.paragraph_format.keep_with_next=j<len(rows)-1
            p.paragraph_format.space_after=Pt(3);p.paragraph_format.space_before=Pt(3)
            p.alignment=Align.CENTER if not j or len(rows[j][k])<7 else Align.LEFT
            run(p,rows[j][k],10 if len(w)>5 else 10.5,j==0)
def write(anchor,body):
    lines=iter(body.strip().splitlines())
    for s in lines:
        if not s:continue
        if s.startswith('!'):
            title,width=s[1:].split('|')
            rows=[]
            for row in lines:
                if row=='.':break
                rows.append(row.split('|'))
            table(anchor,title,width,rows)
        else: paragraph(anchor,s)
# Reorder the literature review and locate stage theory after choice theory.
for i in [*range(139,151),*range(128,139)]:q[117]._p.addprevious(q[i]._p)
for i in range(175,184):q[194]._p.addprevious(q[i]._p)
# The original technology discussion is condensed and assigned to the method chapters.
q[270].text=q[270].text.replace('开题文献中','既有文献中')
q[322].text=q[322].text.split('开题中')[0]+'本章报告原型使用的固定融合规则。'
q[358].text=q[358].text.split('第5章将')[0]
q[706].text='本附录节选2026年10月保存的六段源码，供核对第3—5章所述机制。行号和校验值对应当时的文件。工程检查与源码摘录分别留存版本记录，摘录本身不能证明所示代码已通过全部测试或已发布。'
for p in q[506:576]:
    for r in p.runs:
        if '本轮' in r.text:
            r.text=r.text.replace('本轮实验','原型检查').replace('本轮最直接','原型检查最直接').replace('本轮验证','原型检查验证').replace('本轮同次执行','2026年10月29日的工程检查').replace('本轮八组','原型八组')
for p in q[506:576]:
    if p.text.startswith('原型检查流程包括'):
        p.text='原型检查在独立数据目录执行。每个文件按原有断言完整运行，再从XML中核对成功、失败及跳过的项目。对未通过的项目，保留原始结果，另查相应源码和调用位置，判断检查范围对结论的影响。'
d.tables[5].cell(0,0).paragraphs[0].runs[0].text='画像维度'
for r in d.tables[5].cell(0,0).paragraphs[0].runs[1:]:r.text=''
paragraph(q[257],'%表3-1 绿色生活问题的知识需求与输出条件')
paragraph(q[274],'%表3-2 低碳资料的元数据要素')
paragraph(q[305],'%表3-3 向量化与存储对象的职责')
paragraph(q[330],'%表3-4 原型检索参数与适用范围')
paragraph(q[355],'%表3-5 复杂查询的证据分工')
for i in [257,274,305,330,355]:
    # Place the caption immediately above the table.
    cap=q[i]._p.getprevious()
    old=cap.getprevious()
    if old.tag==qn('w:tbl'):old.addprevious(cap)
# Preserve the proposal's roadmap. A new table beneath it locates the three comparisons.
q[247].clear()
q[247].paragraph_format.line_spacing=1.0
q[247].paragraph_format.keep_with_next=True
q[247].add_run().add_picture(str(here/'paths.png'),width=Cm(15.2))
for name in ['chapters12','chapters34','chapter5','abstract6']:
    st=(here/(name+'.txt')).read_text(encoding='utf8').replace('@457\n','@456\n')
    for block in re.split(r'(?m)^@',st)[1:]:
        bounds,_,body=block.partition('\n')
        ns=list(map(int,bounds.strip().split(':')))
        anchor=q[ns[0]]
        write(anchor,body)
        if len(ns)>1:
            for i in range(ns[0],ns[1]+1):remove(q[i])
# Heading 2.4.1 is followed by the preserved stage discussion.
a=next(p for p in d.paragraphs if p.text=='2.4.2 信息加工与说明深度')
for i in range(175,184):a._p.addprevious(q[i]._p)
# Retain context for sources that appear only in the original technology overview.
write(q[310],"""稠密表示可以联系不同说法，稀疏匹配则保留设备名称、政策条款等精确词项[6][57]。图谱提供实体之间的路径，但一条与问题有关的边能否支持具体结论，还取决于关系来源与上下文[51][67][71]。基于这一差异，本文先考察两个检索通道如何合并，再讨论重排与适用条件。""")
write(q[393],"""已有研究分别探讨长期经验管理[65][19][20]和情境材料的组织[63][64]。这些方法所保留的历史有助于回答用户曾经说过什么。对于当前建议，主画像需要进一步指出哪些陈述后来被更正。兴趣变化可以由动态画像组织[15][16]，行动与用户的关联可以在图中表示[17][60]，但派生关联不能代替最新确认。""")
# Add support for original citations from condensed discussions.
for i,p in enumerate(q[632:705]):remove(p)
def body_text():
    return '\n'.join(p.text for p in d.paragraphs if p._p.getparent() is not None)
def tokens():
    return set(int(x) for x in re.findall(r'\[(\d+)\]',body_text()) if int(x)<=79)
print('check old refs',set(refs)-tokens())
# Preserve the numbering convention of the defence PDF by order of first appearance.
refmap={}
started=False
for pp in d._element.body.xpath('./w:p|./w:tbl'):
    if pp==q[95]._p:started=True
    if pp==q[631]._p:break
    if not started:continue
    def renum(m):
        i=int(m[1])
        if i not in refs: return m[0]
        refmap.setdefault(i,len(refmap)+1)
        return '['+str(refmap[i])+']'
    for node in pp.xpath('.//w:t'):
        if node.text and '[' in node.text:
            node.text=re.sub(r'\[(\d+)\]',renum,node.text)
print('refs',len(refmap),'missing',set(refs)-set(refmap))
for k,v in refmap.items():
    p=q[705].insert_paragraph_before()
    p._p.insert(0,deepcopy(q[632]._p.pPr))
    p.paragraph_format.keep_together=True
    run(p,f'[{v}] '+refs[k],10.5)
for i,p in enumerate(d.paragraphs):
    if p.text.startswith('表') and re.match(r'表\d-\d+ ',p.text):
        p.paragraph_format.keep_with_next=True
        if p.text.startswith(('表5-5 ', '表5-11 ')):
            p.paragraph_format.page_break_before=True
    if p._p.xpath('.//w:drawing'):
        p.paragraph_format.keep_with_next=True
    if p.text.startswith('图') and re.match(r'图\d-\d+ ',p.text):
        p.paragraph_format.keep_together=True
front.apply(d)
d.core_properties.title=front.TITLE;d.core_properties.author='段瑶'
d.core_properties.subject='消费者偏好建模与绿色智能体'
d.core_properties.keywords=front.KEYWORDS
d.core_properties.comments=''
d.core_properties.last_modified_by=''
dest=out/'论文修订稿.docx'
d.save(dest)
(here/'mapping.json').write_text(json.dumps(refmap,indent=2),encoding='utf8')
print(len(d.paragraphs),len(d.tables),len(d.inline_shapes),dest)
