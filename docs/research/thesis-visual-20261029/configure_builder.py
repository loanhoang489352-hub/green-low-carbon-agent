from pathlib import Path
import re
ROOT=Path(__file__).resolve().parent;OLD=ROOT.parent/'thesis-rewrite-20261029'
s=(OLD/'build_thesis.py').read_text(encoding='utf-8')
s=s.replace("ROOT=Path(__file__).resolve().parent\nOUT=Path('D:/green-agent/output/thesis-rewrite-20261029')", "ROOT=Path(__file__).resolve().parent\nSRC=ROOT.parent/'thesis-rewrite-20261029'\nOUT=ROOT/'candidate'")
s=s.replace("ROOT/'document-deps'","SRC/'document-deps'")
a=s.index('def draw_figures():');b=s.index('\ndef bib_entry',a)
s=s[:a]+'''def draw_figures():
 # Generated and visually checked in the separate vector and chart builders.
 for name in ['research-route-proposal','theory-mapping','knowledge-pipeline','memory-profile','system-architecture','experiment-status','interest-evidence','showcase-welcome','showcase-chat','showcase-profile','showcase-graph']:
  assert (ASSETS/(name+'.png')).is_file(),name

def enrich_chapters():
 names=['chapters1-2.md','chapter3.md','chapter4.md','chapter5.md','chapter6.md']
 chunks=[(SRC/n).read_text(encoding='utf-8') for n in names]
 chunks[0]=chunks[0].replace('# 第2章', '![图1-1 技术路线图](assets/research-route-proposal.png)\\n\\n# 第2章',1)
 chunks[0]+='\\n\\n![图2-1 三种行为理论与系统设计变量的对应关系](assets/theory-mapping.png)\\n'
 chunks[1]=chunks[1].replace('## 3.3 ', '![图3-1 知识治理、双路召回与答案证据衔接流程](assets/knowledge-pipeline.png)\\n\\n## 3.3 ',1)
 chunks[3]=chunks[3].replace('## 5.2 ',(ROOT/'showcase-section.md').read_text(encoding='utf-8')+'\\n\\n## 5.2 ',1)
 chunks[3]=chunks[3].replace('### 5.3.1 ', '图5-6将表5-3的本轮计数可视化，各组分母不同，只表示所选工程检查的状态。阶段组的一项失败仍保留，图中没有把检查通过比例解释为知识准确率。\\n\\n![图5-6 八组工程检查的实际通过与失败计数](assets/experiment-status.png)\\n\\n### 5.3.1 ',1)
 chunks[3]=chunks[3].replace('### 5.3.3 ', '图5-7呈现同一合成账户的三次重复主题观察。横轴是输入顺序，纵轴是有界兴趣证据分数，连线仅帮助阅读状态累积，不代表自然人学习曲线。\\n\\n![图5-7 重复主题输入下的有界兴趣证据累积（合成探针）](assets/interest-evidence.png)\\n\\n### 5.3.3 ',1)
 return '\\n\\n'.join(chunks)
''' + s[b:]
s=s.replace("ROOT/'proposal-references.json'","SRC/'proposal-references.json'").replace("ROOT/'front-matter.md'","SRC/'front-matter.md'").replace("ROOT/'proposal-outline.json'","SRC/'proposal-outline.json'")
s=s.replace("source=front+'\\n\\n'+body+'\\n\\n'+reftext", "appendices='\\n\\n'.join((ROOT/n).read_text(encoding='utf-8') for n in ['appendix-a.md','appendix-b.md','appendix-c.md'])\n source=front+'\\n\\n'+body+'\\n\\n'+reftext+'\\n\\n'+appendices")
s=s.replace("if re.match(r'^(?:\\*\\*)?[表图]\\d+-\\d+\\s',s)","if re.match(r'^(?:\\*\\*)?(?:[表图](?:\\d+|[ABC])-\\d+|代码[ABC]-\\d+)\\s',s)")
s=s.replace("inrefs=title=='参考文献' or inrefs","inrefs=(title=='参考文献') if level==1 else inrefs")
s=s.replace("p=doc.add_paragraph();p.paragraph_format.first_line_indent=Pt(0);p.paragraph_format.line_spacing=Pt(13);r=p.add_run(val);r.font.name='Consolas';r.font.size=Pt(9.5)","""lines=val.splitlines()
   for i,line in enumerate(lines):
    p=doc.add_paragraph();pf=p.paragraph_format;pf.first_line_indent=Pt(0);pf.left_indent=Pt(5);pf.right_indent=Pt(5);pf.line_spacing=Pt(12);pf.space_before=Pt(0);pf.space_after=Pt(0);pf.keep_with_next=i<len(lines)-1
    shade=OxmlElement('w:shd');shade.set(qn('w:fill'),'F3F6F7');p._p.get_or_add_pPr().append(shade)
    r=p.add_run(line if line else ' ');r.font.name='Consolas';r.font.size=Pt(9);r._element.get_or_add_rPr().get_or_add_rFonts().set(qn('w:eastAsia'),'宋体')""")
s=s.replace("'body_characters':len(body)","'body_characters':len(body),'appendix_han':len(re.findall(r'[\\u4e00-\\u9fff]',appendices))")
# Modern, restrained academic three-line tables with content-aware widths.
s=s.replace("if n==4:widths=[3.2,4.0,4.1,4.2]\n if n==5:widths=[2.0,2.6,2.0,2.0,6.9]", """if n==3:widths=[2.5,6.4,6.6]
 if n==4:widths=[3.5,3.7,3.9,4.4]
 if n==5:
  numeric=all(all(re.fullmatch(r'[0-9.]+',row[j]) for row in rows[1:]) for j in [1,2,3])
  widths=[3.7,1.15,1.15,1.15,8.35] if numeric else [2.4,3.2,2.7,2.8,4.4]""")
s=s.replace("p.paragraph_format.space_after=Pt(2);p.paragraph_format.space_before=Pt(2)","p.paragraph_format.space_after=Pt(3);p.paragraph_format.space_before=Pt(3)")
s=s.replace("text(p,data[j] if j<len(data) else '')", """cell.vertical_alignment=1
   text(p,data[j] if j<len(data) else '')
   if i>0 and re.fullmatch(r'[0-9.]+',data[j]):p.alignment=WD_ALIGN_PARAGRAPH.CENTER
   if i==0:
    shade=OxmlElement('w:shd');shade.set(qn('w:fill'),'EEF3F6');cell._tc.get_or_add_tcPr().append(shade)""")
s=s.replace("x.set(qn('w:val'),'single');x.set(qn('w:sz'),'8' if side=='top' else '4')","x.set(qn('w:val'),'single');x.set(qn('w:color'),'193E53');x.set(qn('w:sz'),'8' if side=='top' else '4')")
(ROOT/'build_visual_thesis.py').write_text(s,encoding='utf-8')
# Build/export only in the candidate; replace active deliverables after QA.
ps=(OLD/'export_word.ps1').read_text(encoding='utf-8-sig')
ps=ps.replace("D:\\green-agent\\output\\thesis-rewrite-20261029","D:\\green-agent\\docs\\research\\thesis-visual-20261029\\candidate")
ps=ps.replace('thesis-rewrite-20261029\\word-export.json','thesis-visual-20261029\\word-export.json')
(ROOT/'export_word.ps1').write_text(ps,encoding='utf-8-sig')
print('Configured candidate builder and Word exporter.')
