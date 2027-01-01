from pathlib import Path
import json,sys,shutil,zipfile,hashlib,tempfile,subprocess
here=Path(__file__).resolve().parent
root=here.parents[2]
out=root/'output'/here.name
previous=root/'output/thesis-revised-20261213'
read=here.parent/'thesis-comparison-20261213'
def sha(p):return hashlib.sha256(p.read_bytes()).hexdigest()
checks=json.loads((here/'validation.json').read_text(encoding='utf8'))
for n,v in checks['hashes'].items():assert sha(out/n)==v
items={s:here/s for s in ['README.md','答辩与修改对照.md','factors.md','verify.py','validation.json','repeat.py','repeat.json','effects.png','family.png']}
for sub in ['energy','memory','profile']:
    for p in (here/sub).iterdir():
        if p.suffix in ('.md','.json','.py'):items[sub+'/'+p.name]=p
items['前版实验与文献对照.zip']=previous/'实验复算与文献对照.zip'
items['参考集合阅读记录/reading.md']=read/'reading.md'
for n in ['stage.png','theory.png']:items['参考集合阅读记录/assets/'+n]=read/'assets'/n
shutil.copyfile(here/'答辩与修改对照.md',out/'答辩与修改对照.md')
pack=out/'实验与复核材料.zip'
hashes={name:sha(p) for name,p in items.items()}
with zipfile.ZipFile(pack,'w',compression=zipfile.ZIP_DEFLATED) as z:
    for key in sorted(items):z.write(items[key],key)
    z.writestr('SHA256.json',json.dumps(hashes,indent=2,ensure_ascii=False))
with tempfile.TemporaryDirectory() as tmp, zipfile.ZipFile(pack) as z:
    assert z.testzip() is None
    z.extractall(tmp)
    for name,code in hashes.items():assert sha(Path(tmp)/name)==code
    with zipfile.ZipFile(Path(tmp)/'前版实验与文献对照.zip') as old:assert old.testzip() is None
    res=subprocess.check_output([sys.executable,'-I','-B','-X','utf8',str(Path(tmp)/'verify.py')],cwd=tmp)
    assert json.loads(res)==checks['checks']
result={'files':{p.name:sha(p) for p in out.iterdir() if p.is_file()},'zip_count':len(items)+1,'isolated_recalculation':'passed'}
(here/'delivery.json').write_text(json.dumps(result,indent=2,ensure_ascii=False),encoding='utf8')
print(result)
