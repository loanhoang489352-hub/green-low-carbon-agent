from pathlib import Path
R=Path(__file__).resolve().parent
V=R.parent/'thesis-visual-20261029'
s=(V/'build_visual_thesis.py').read_text(encoding='utf-8')
a=s.index('def draw_figures():');b=s.index('\ndef bib_entry',a)
s=s[:a]+'''def draw_figures():
 for name in ['research-route-proposal','theory-mapping','knowledge-pipeline','memory-profile','system-architecture','showcase-chat','showcase-graph']:
  assert (ASSETS/(name+'.png')).is_file(),name

def enrich_chapters():
 names=['chapters1-2.md','chapter3.md','chapter4.md','chapter5.md','chapter6.md']
 return '\\n\\n'.join((ROOT/n).read_text(encoding='utf-8') for n in names)

'''+s[b:]
s=s.replace("front=(SRC/'front-matter.md')", "front=(ROOT/'front-matter.md')")
s=s.replace('论文初稿_开题框架修订版.docx','论文初稿_核心论证修订版.docx')
s=s.replace('按开题报告原框架重写的硕士论文初稿','围绕核心机制与证据修订的硕士论文初稿')
(R/'build_core_thesis.py').write_text(s,encoding='utf-8')
ps=(V/'export_word.ps1').read_text(encoding='utf-8-sig')
ps=ps.replace('thesis-visual-20261029','thesis-core-20261031').replace('论文初稿_开题框架修订版','论文初稿_核心论证修订版')
ps=ps.replace("$taskHeadingPages=@()", "$taskHeadingPages=@()")
(R/'export_word.ps1').write_text(ps,encoding='utf-8-sig')
print('Created core candidate builder and independent Word export script')
