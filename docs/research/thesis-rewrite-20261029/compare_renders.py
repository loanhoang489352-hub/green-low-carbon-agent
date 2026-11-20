from pathlib import Path
import hashlib,json
r=Path(__file__).resolve().parent
rows=[]
for n in range(1,87):
 a=r/f'final-page-{n:02d}.png';b=r/f'verified-page-{n:02d}.png'
 assert a.is_file() and b.is_file(),n
 sa=hashlib.sha256(a.read_bytes()).hexdigest();sb=hashlib.sha256(b.read_bytes()).hexdigest()
 rows.append({'page':n,'initial_qa_sha256':sa,'final_sha256':sb,'identical':sa==sb})
report={'pages':86,'changed_pages':[x['page'] for x in rows if not x['identical']],'unchanged_pages':[x['page'] for x in rows if x['identical']],'rows':rows}
(r/'render-comparison.json').write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding='utf-8')
print(json.dumps({k:v for k,v in report.items() if k!='rows'},ensure_ascii=False))
