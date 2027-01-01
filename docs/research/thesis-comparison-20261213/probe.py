"""复核表 5-8 的合成数据，仅做候选顺序的离线反事实。"""
from pathlib import Path
import ast
import hashlib
import itertools
import json

root = Path(__file__).resolve().parents[3]
source = 'src/llm/response_generator.py'
archive = root / 'docs/research/thesis-rewrite-20261029/probe-stage-preferences.json'
record = json.loads(archive.read_text(encoding='utf8'))
assert record['synthetic_only'] and record['llm_or_network_calls'] == 0
data = (root / source).read_bytes()
assert hashlib.sha256(data).hexdigest() == record['source_hashes'][source], '请使用归档同版本文件'
func, = [x for x in ast.walk(ast.parse(data)) if isinstance(x, ast.FunctionDef)
         and x.name == '_get_suggestions']
configs = {x.targets[0].id: ast.literal_eval(x.value) for x in ast.walk(func)
           if isinstance(x, ast.Assign) and isinstance(x.value, (ast.List, ast.Dict))
           and isinstance(x.targets[0], ast.Name)}
generic = configs['suggestions']
rows = record['stage_probe']
assert len({x['prompt_sha256'] for x in rows}) == len(rows) == 5
for mode in ['archive', 'first_slot']:
    lists = []
    for x in rows:
        specific = configs['stage_specific'][x['stage']]
        n = len(x['suggestions'])
        assert (generic + specific)[:n] == x['suggestions']
        candidate = generic + specific if mode == 'archive' else specific[:1] + generic + specific[1:]
        lists.append(candidate[:n])
    for k in (1, 2, 3, 4):
        pairs = list(itertools.combinations([a[:k] for a in lists], 2))
        print(mode, k, sum(x != y for x, y in pairs), '/', len(pairs))
    print('generic slots', sum(item in generic for a in lists for item in a), '/', sum(map(len, lists)))
