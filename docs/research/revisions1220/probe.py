"""Offline, synthetic cold/warm probe against the frozen release, run from project root."""
import os, sys, json, subprocess, time, hashlib
from pathlib import Path
from collections import defaultdict

root = Path(__file__).resolve().parents[3]
out = Path(__file__).resolve().parent
work = root / '.dev-run/revisions1220'
release = root / '.public-run/releases/20261220-085318-1ccc62'
assert hashlib.sha256((release/'manifest.json').read_bytes()).hexdigest() == 'd2a8cb7b31bbabfb8a5005a8b29fa4d1c2e5377d9f59d882264d202821218cd0'
os.environ.update(HF_HUB_OFFLINE='1', TRANSFORMERS_OFFLINE='1', HF_HUB_DISABLE_TELEMETRY='1',
    DATA_DIR=str(work/'data'), LLM_MOCK='true', PYTHONDONTWRITEBYTECODE='1', CUDA_VISIBLE_DEVICES='')
hub = Path.home()/'.cache/huggingface/hub'
os.environ['HF_HUB_CACHE']=str(hub)
os.environ['RERANK_MODEL_PATH']=str(next((hub/'models--BAAI--bge-reranker-base/snapshots').glob('*/model.safetensors')).parent)
sys.path.insert(0,str(release/'src'))
os.chdir(work)
if len(sys.argv)==1:
    for mode in ['prepare','cold1','cold2']:
        subprocess.run([sys.executable,'-B','-X','utf8',str(Path(__file__).resolve()),mode],check=True,timeout=240)
    sys.exit()

import numpy as np
from rag.embedder import SentenceTransformerEmbedder
from rag.retriever import HybridRetriever
from rag.rag_engine import RAGEngine
docs=[dict(id=str(i),content=f'家庭节能示例 {i}，{item}。核对家庭用电记录，比较实施前后用电。',metadata={})
      for i,item in enumerate(['空调温度调整','热水器定时','更换照明','减少电视待机','电冰箱节能','洗衣机满载']*4)]
query='家庭如何调整空调和热水器的用电时间来节电？'
embed=SentenceTransformerEmbedder()
if sys.argv[1]=='prepare':
    matrix=embed.encode([d['content'] for d in docs])
    assert embed._model is not None
    np.save(work/'vectors.npy',matrix)
    sys.exit()
vectors=np.load(work/'vectors.npy')
vectors/=np.linalg.norm(vectors,axis=1)[:,None]
class Store:
    def search(self,query_embedding,top_k,filter_metadata):
        scores=vectors@(query_embedding.ravel()/np.linalg.norm(query_embedding))
        return [dict(docs[i],score=float(scores[i])) for i in np.argsort(-scores)[:top_k]]
store=Store()
engine=RAGEngine()
hybrid=HybridRetriever(store,embed,docs)
engine._retriever=hybrid
engine._initialized=True
rr=engine.reranker
def wrap(obj,name,key):
    fn=getattr(obj,name)
    def timed(*a,**k):
        start=time.perf_counter()
        try: return fn(*a,**k)
        finally: times[key]+=1000*(time.perf_counter()-start)
    setattr(obj,name,timed)
for args in [(embed,'encode','encode'),(embed,'_load_model','embedding_load'),(store,'search','vector'),
             (hybrid.bm25_retriever,'retrieve','bm25'),(hybrid,'retrieve','recall'),
             (rr,'load','rerank_load'),(rr,'rerank','rerank')]:
    wrap(*args)
rows=[]
for i in range(4):
    times=defaultdict(float)
    t=time.perf_counter()
    hits=engine.retrieve(query)
    times['total']=1000*(time.perf_counter()-t)
    assert embed._model is not None
    times['other_recall']=times['recall']-times['encode']-times['vector']-times['bm25']
    times['rerank_after_load']=times['rerank']-times['rerank_load']
    row=dict(index=i,timing_ms={k:round(v,2) for k,v in times.items()},ids=[x.id for x in hits],
             applied=engine._last_retrieval['rerank_applied'],candidates=engine._last_retrieval['candidate_count'])
    print(row,flush=True)
    rows.append(row)
(out/(sys.argv[1]+'.json')).write_text(json.dumps(rows,indent=2),'utf8')
assert all(r['applied'] for r in rows)
