"""Recover the supplied 114-page PDF's references in the editable base's key order."""
import fitz,pathlib,re,json
a=fitz.open(pathlib.Path.home()/'Desktop'/'论文初稿24120565(6).pdf')
from difflib import SequenceMatcher
import docx
t='\n'.join('\n'.join(p.get_text().splitlines()[3:]) for p in (a[k] for k in range(97,102)))
rec={int(i):re.sub(r'\s+',' ',re.sub(r'([一-龥]) *\n([一-龥])',r'\1\2',s.strip()).replace('-\n','-')) for i,s in re.findall(r'(?ms)^\[(\d+)\]\s*(.*?)(?=^\[\d+\]|\Z)',t)}
d=docx.Document(next(pathlib.Path('output/thesis-rewrite-20261029').glob('*.docx')))
norm=lambda s:re.sub(r'[^一-龥a-z0-9]','',s.lower())
idx={}
for i,p in enumerate(d.paragraphs[632:705],1):
 s=p.text.split('] ',1)[-1]
 score,k=max((SequenceMatcher(None,norm(s),norm(v),autojunk=False).ratio(),k) for k,v in rec.items())
 assert score>0.70
 idx[i]=k
assert set(rec)==set(idx.values()) and len(idx)==73
out=pathlib.Path(__file__).resolve().parent
(out/'original-map.json').write_text(json.dumps(idx,indent=2),encoding='utf8')
rec[10]='刘海鸥, 姚苏梅, 黄文娜, 等. 基于用户画像的图书馆大数据知识服务情境化推荐[J]. 图书馆学研究, 2018(24): 57-63+32.'
(out/'original-refs.json').write_text(json.dumps({i:rec[k] for i,k in idx.items()},ensure_ascii=False,indent=2),encoding='utf8')
for k,s in rec.items():
 if len(s)<32 or not s.endswith('.') or 'http' in s:print(k,s)
