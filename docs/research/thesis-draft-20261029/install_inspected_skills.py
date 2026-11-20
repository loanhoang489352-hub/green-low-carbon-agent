"""Install inspected static skills with the bundled installer from pinned local Git exports.

No downloaded program, hook, dependency installer, or skill script is executed.
"""
import importlib.util, json, os, subprocess, sys, zipfile
from pathlib import Path
ROOT=Path(__file__).resolve().parent
WORKSPACE=ROOT.parents[2]
DEST=WORKSPACE/'.agents/skills'
GIT=r'C:/Users/25034/.cache/codex-runtimes/codex-primary-runtime/dependencies/native/git/cmd/git.exe'
HELPERS=Path(r'C:/Users/25034/.codex/skills/.system/skill-installer/scripts')
sys.path.insert(0,str(HELPERS))
spec=importlib.util.spec_from_file_location('trusted_skill_installer',HELPERS/'install-skill-from-github.py')
installer=importlib.util.module_from_spec(spec);sys.modules[spec.name]=installer;spec.loader.exec_module(installer)
manifest={r['repo']:r for r in json.loads((ROOT/'skill-source-manifest.json').read_text(encoding='utf-8'))}
SELECTION=[
 ('Imbad0202/academic-research-skills-codex','skills/academic-research-suite',None),
 ('M1n-n9/paper-lifecycle','review-revision',None),('M1n-n9/paper-lifecycle','rebuttal-response',None),
 ('zLanqing/codex-claude-academic-skills','research-writing-skill',None),
 ('zLanqing/codex-claude-academic-skills','office-academic-skill',None),
 ('zLanqing/codex-claude-academic-skills','scientific-toolkit-skill',None),
 ('HuiyuanXie/academic-research-skills','.codex/skills/paper-digest',None),
 ('HuiyuanXie/academic-research-skills','.codex/skills/notes-to-paper-section',None),
 ('HuiyuanXie/academic-research-skills','.codex/skills/arxiv-paper-watcher-digest',None),
 ('jmf-enigma/or-ms-writing-skill','.','or-ms-writing'),
 ('Kiterlin/anti-defensive-writing','skill/anti-defensive-writing',None),
 ('xiaofengShi/paper-reading-skill','.','paper-reading'),
 ('Yila-AI/awesome-research-skills','skills/science-research-writing',None),
 ('Yila-AI/awesome-research-skills','skills/academic-humanizer',None),
 ('Yila-AI/awesome-research-skills','skills/sci-ssci-polishing',None),
 ('EvoScientist/EvoSkills','skills/paper-writing',None),
 ('EvoScientist/EvoSkills','skills/paper-review',None),
 ('plbbl/academic-diagram-skill','.','academic-diagram'),
 ('xiaofei03/chinese-word-pro','.','chinese-word-pro'),
 ('keros68/sci-select','.','sci-select'),
]
def git(*args):
 p=subprocess.run([GIT,'-c','http.sslBackend=schannel',*args],capture_output=True,text=True,encoding='utf-8',errors='replace',timeout=240)
 if p.returncode:raise RuntimeError(p.stderr[-1000:])
 return p.stdout
results=[]
for repo,path,name in SELECTION:
 row=manifest[repo];name=name or Path(path).name
 try:
  target=DEST/name
  if target.exists():
   results.append({'repo':repo,'path':path,'name':name,'status':'already_exists','dest':str(target)});continue
  export=ROOT/'skill-exports'/repo.replace('/','__')/name
  export.mkdir(parents=True,exist_ok=True)
  archive=export.parent/(name+'.zip')
  git('-C',row['local'],'archive','--format=zip',f'--output={archive}',row['sha'],*([path] if path!='.' else []))
  with zipfile.ZipFile(archive) as z:
   for item in z.infolist():
    resolved=(export/item.filename).resolve()
    if not resolved.is_relative_to(export.resolve()):raise ValueError('Archive path outside export')
   z.extractall(export)
  # The bundled installer still performs its own skill-name/path/symlink validation.
  installer._prepare_repo=lambda source,method,tmp,export=export:str(export)
  args=['--repo',repo,'--ref',row['sha'],'--path',path,'--name',name,'--dest',str(DEST)]
  rc=installer.main(args)
  if rc:raise RuntimeError('bundled installer exit '+str(rc))
  for lic in row.get('licenses',[]):
   if not (target/Path(lic).name).exists():
    (target/Path(lic).name).write_text(git('-C',row['local'],'show',row['sha']+':'+lic),encoding='utf-8')
  results.append({'repo':repo,'path':path,'name':name,'sha':row['sha'],'status':'installed','dest':str(target),'license_files':row.get('licenses',[])})
 except Exception as e:
  results.append({'repo':repo,'path':path,'name':name,'status':'error','error':str(e)})
 (ROOT/'skill-install-results.json').write_text(json.dumps(results,ensure_ascii=False,indent=2),encoding='utf-8')
for row in results:print(json.dumps(row,ensure_ascii=False))
