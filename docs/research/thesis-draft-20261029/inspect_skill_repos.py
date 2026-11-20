"""Inspect pinned public skill sources via TLS-validated Git; no repo scripts run."""
import concurrent.futures, json, os, subprocess
from pathlib import Path
ROOT=Path(__file__).resolve().parent
GIT=r'C:/Users/25034/.cache/codex-runtimes/codex-primary-runtime/dependencies/native/git/cmd/git.exe'
REPOS=['Imbad0202/academic-research-skills','Imbad0202/academic-research-skills-codex','M1n-n9/paper-lifecycle','zLanqing/codex-claude-academic-skills','HuiyuanXie/academic-research-skills','jmf-enigma/or-ms-writing-skill','Kiterlin/anti-defensive-writing','xiaofengShi/paper-reading-skill','Yila-AI/awesome-research-skills','EvoScientist/EvoSkills','plbbl/academic-diagram-skill']
REPOS += ['xiaofei03/chinese-word-pro','keros68/sci-select','Lylll9436/Paper-Polish-Workflow-skill']
def run(*args):
 p=subprocess.run([GIT,'-c','http.sslBackend=schannel',*args],capture_output=True,text=True,encoding='utf-8',errors='replace',timeout=150)
 if p.returncode: raise RuntimeError(p.stderr[-800:])
 return p.stdout
def inspect(repo):
 try:
  folder=ROOT/'skill-sources'/repo.replace('/','__')
  if not folder.exists(): run('clone','--filter=blob:none','--depth=1','--no-checkout',f'https://github.com/{repo}.git',str(folder))
  sha=run('-C',str(folder),'rev-parse','HEAD').strip()
  tree=run('-C',str(folder),'ls-tree','-r','--name-only','HEAD').splitlines()
  paths=[x for x in tree if x.endswith('SKILL.md')]
  out=ROOT/'skill-inspection'/repo.replace('/','__');out.mkdir(parents=True,exist_ok=True)
  for path in paths:
   # Ignore duplicate distribution trees while preserving the path list.
   if len(paths)>70 and not path.startswith('skills/'): continue
   content=run('-C',str(folder),'show',f'HEAD:{path}')
   (out/(path.replace('/','__'))).write_text(content,encoding='utf-8')
  licenses=[x for x in tree if '/' not in x and x.lower().startswith(('license','copying'))]
  for path in licenses: (out/path).write_text(run('-C',str(folder),'show',f'HEAD:{path}'),encoding='utf-8')
  return {'repo':repo,'sha':sha,'skills':paths,'licenses':licenses,'local':str(folder)}
 except Exception as e: return {'repo':repo,'error':str(e)}
with concurrent.futures.ThreadPoolExecutor(max_workers=4) as ex:
 rows=list(ex.map(inspect,REPOS))
(ROOT/'skill-source-manifest.json').write_text(json.dumps(rows,ensure_ascii=False,indent=2),encoding='utf-8')
for row in rows: print(json.dumps(row,ensure_ascii=False))
