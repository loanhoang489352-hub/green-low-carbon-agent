"""Read public GitHub metadata only; never execute downloaded content."""
import concurrent.futures
import json
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent
REPOS = [
    'vercel-labs/skills', 'Imbad0202/academic-research-skills',
    'Imbad0202/academic-research-skills-codex', 'M1n-n9/paper-lifecycle',
    'zLanqing/codex-claude-academic-skills', 'HuiyuanXie/academic-research-skills',
    'jmf-enigma/or-ms-writing-skill', 'Kiterlin/anti-defensive-writing',
    'xiaofengShi/paper-reading-skill',
]

def get(url):
    req = urllib.request.Request(url, headers={'User-Agent': 'GreenAgent-Thesis-Skills-Audit', 'Accept': 'application/vnd.github+json'})
    with urllib.request.urlopen(req, timeout=40) as r:
        return json.load(r)

def fetch(repo):
    try:
        meta = get('https://api.github.com/repos/' + repo)
        ref = meta['default_branch']
        commit = get(f'https://api.github.com/repos/{repo}/commits/{ref}')['sha']
        tree = get(f'https://api.github.com/repos/{repo}/git/trees/{commit}?recursive=1')
        paths = [x['path'] for x in tree['tree'] if x['path'].endswith('SKILL.md')]
        return {'repo': repo, 'sha': commit, 'branch': ref, 'license': (meta.get('license') or {}).get('spdx_id'), 'stars': meta['stargazers_count'], 'skills': paths, 'truncated': tree.get('truncated', False)}
    except Exception as e:
        return {'repo': repo, 'error': str(e)}

if __name__ == '__main__':
    with concurrent.futures.ThreadPoolExecutor(max_workers=4) as pool:
        rows = list(pool.map(fetch, REPOS))
    (ROOT/'github-skill-metadata.json').write_text(json.dumps(rows, ensure_ascii=False, indent=2), encoding='utf-8')
    for row in rows:
        print(json.dumps(row, ensure_ascii=False))
