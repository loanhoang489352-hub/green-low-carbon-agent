"""Frozen offline Chroma smoke test on a private copy. No index rebuild or document output."""
import sys, os, shutil, json, time, tempfile
from pathlib import Path
work=Path('.dev-run/continuity-delivery-1219').resolve()
record=json.loads((work/'candidate.json').read_text(encoding='utf8'))['record']
mirror=work/('verify-'+record['release_id'])
sys.path[:0]=['scripts',str(mirror/'src')]
import public_server as ctl
env=ctl.child_environment()
src=Path('data-prod/vector_db').resolve()
isolated=Path(tempfile.mkdtemp(dir=work,prefix='vectors-'))
os.environ.update(DATA_DIR=str(isolated),ENV_FILE=str(isolated/'no.env'),HF_HUB_OFFLINE='1',
    TRANSFORMERS_OFFLINE='1',ANONYMIZED_TELEMETRY='false',HF_HUB_DISABLE_TELEMETRY='1')
for key in ('EMBEDDING_MODEL','RAG_COLLECTION'):
    if key in env:os.environ[key]=env[key]
def snapshot():
    return {x.relative_to(src):(x.stat().st_size,x.stat().st_mtime_ns) for x in src.rglob('*') if x.is_file()}
before=snapshot()
shutil.copytree(src,isolated/'vector_db')
assert before==snapshot()
from rag.rag_engine import get_rag_engine
e=get_rag_engine()
assert Path(e.config.persist_directory).resolve()==isolated/'vector_db'
t=time.monotonic()
assert e.initialize(None)
s=e._vector_store
result={'persistent':bool(s._is_persistent),'entries':s._collection.count(),'model':type(e._embedder._model).__name__,
    'dimension':int(e._embedder.dimension),'init_s':round(time.monotonic()-t,2)}
assert result['entries']>0
q='家庭空调温度设为26度怎样节约用电'
t=time.monotonic()
result['vector_hits']=len(s.search(e._embedder.encode([q]),top_k=5))
result['vector_s']=round(time.monotonic()-t,2)
for run in ('cold','warm'):
    t=time.monotonic()
    hits=e.retrieve(q,top_k=5)
    windows=[r.get_evidence_window(q,max_length=560) for r in hits]
    result[run]={'hits':len(hits),'mentions_ac':sum('空调' in w for w in windows),
        'max_chars':max((len(w) for w in windows),default=0),'seconds':round(time.monotonic()-t,2),
        'total_reranker_calls':e.reranker.stats.get('total_calls',0)}
(work/'vectors.json').write_text(json.dumps(result,indent=2),encoding='utf8')

