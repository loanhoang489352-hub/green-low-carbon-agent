from pathlib import Path
import hashlib,json
root=Path(__file__).resolve().parent
rows=[]
for n in range(1,87):
 old=root.parent/f'verified-page-{n:02d}.png'
 new=root/f'route-page-{n:02d}.png'
 assert old.is_file() and new.is_file(),n
 a=hashlib.sha256(old.read_bytes()).hexdigest();b=hashlib.sha256(new.read_bytes()).hexdigest()
 rows.append({'page':n,'previous_sha256':a,'restored_sha256':b,'identical':a==b})
obj={'pages':86,'changed_pages':[r['page'] for r in rows if not r['identical']],'unchanged_pages':[r['page'] for r in rows if r['identical']],'rows':rows}
(root/'render-comparison.json').write_text(json.dumps(obj,ensure_ascii=False,indent=2),encoding='utf-8')
print(json.dumps({k:v for k,v in obj.items() if k!='rows'},ensure_ascii=False))
