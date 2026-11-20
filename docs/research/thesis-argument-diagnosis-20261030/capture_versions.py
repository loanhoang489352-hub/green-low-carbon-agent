"""Record public research artifact/source fingerprints without executing the app."""
from pathlib import Path
import hashlib
import json
import subprocess
from datetime import datetime

root = Path(__file__).resolve().parents[3]
dest = Path(__file__).resolve().parent
names = [
    'output/thesis-rewrite-20261029/论文初稿_开题框架修订版.docx',
    'output/thesis-rewrite-20261029/论文初稿_开题框架修订版.pdf',
    'output/thesis-rewrite-20261029/论文初稿.md',
    'docs/research/thesis-rewrite-20261029/experiment-tests.xml',
    'docs/research/thesis-rewrite-20261029/probe-stage-preferences.json',
    'docs/research/thesis-rewrite-20261029/probe_stage_preferences.py',
    'src/agent/core.py', 'src/agent/response.py', 'src/agent/context_pack.py',
    'src/agent/routing/task_context.py', 'src/llm/client.py', 'src/llm/__init__.py',
    'src/llm/response_generator.py', 'src/rag/retriever.py',
    'src/user_profile/user_profile.py', 'src/user_profile/dynamic_updater.py',
    'src/user_profile/learning_store.py', 'src/user_profile/personalized_recommender.py',
    'src/agent/energy/planner.py', 'src/agent/energy/policies.py',
    'knowledge_base/basic/daily_living.md',
]
rows = []
for name in names:
    path = root / name
    data = path.read_bytes()
    rows.append({'path': name, 'sha256': hashlib.sha256(data).hexdigest(),
                 'bytes': len(data),
                 'modified_local': datetime.fromtimestamp(path.stat().st_mtime).astimezone().isoformat()})
expected = {
    names[0]: '2bbc2f44dcc90f8d7c510d28f0ef8525135e1a6ccf6f4189151dcc1ca5b20111',
    names[1]: '4c472211b4d89f7a652ce1437f60a00765f6029ee460d10efc19d9afe25f7bd2',
    names[2]: 'c5da1ee02389f5b8acc9452aea023a66d53aec1f48a5ed31a8af0a5dcadb2a70',
}
assert all(x['sha256'] == expected[x['path']] for x in rows if x['path'] in expected)
result = {
    'observed_local': datetime.now().astimezone().isoformat(),
    'head': subprocess.check_output(['git', 'rev-parse', 'HEAD'], cwd=root, text=True).strip(),
    'head_is_not_a_clean_workspace_snapshot': True,
    'manuscript_docx_pdf_md_unchanged': True,
    'files': rows,
    'external_sources_checked': [
        {'reference': 'p47', 'url': 'https://pubmed.ncbi.nlm.nih.gov/10170434/', 'depth': 'metadata_and_abstract'},
        {'reference': 'p49', 'url': 'https://www.sciencedirect.com/science/article/pii/074959789190020T/pdf', 'depth': 'metadata_and_abstract'},
        {'reference': 'p50', 'url': 'https://www.sciencedirect.com/science/article/pii/S0065260108602142/pdf', 'depth': 'metadata_and_publisher_summary'},
    ],
    'no_tests_or_models_or_production_queries_executed': True,
}
(dest / '材料版本快照.json').write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding='utf-8')
print(json.dumps({'files': len(rows), 'manuscript_unchanged': True,
                  'core_sha256': next(x['sha256'] for x in rows if x['path'] == 'src/agent/core.py')}))
