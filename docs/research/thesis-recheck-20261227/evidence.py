"""Offline evidence-location test on a frozen public knowledge tree. No answer generation."""
from pathlib import Path
from collections import Counter
import os,tempfile,itertools,sys,importlib.metadata,hashlib,json,re
import pathway as p
from pathway import W,m,ST
QUERIES=[
['夏季空调温度调高一度每年能节电多少','制冷设定温度上调1°C的年节电参考是多少','空调不打那么冷一年能省几度电','晚上把冷气调高一格真的省电吗'],
['LED灯替代白炽灯一年节约多少电','白炽灯改用LED的节电参考','把旧灯泡换成节能照明一年省几度电','家里照明换成发光二极管值不值'],
['拔掉待机插头每年能省多少电','切断电器待机电源节省电量的参考依据','我把电器关机而不让它待机能少用几度电','电视不用时关掉插线板能省多少'],
['洗衣机满载运行年节电参考','等洗衣机装满再洗每年能省多少度电','合并几次衣物一起洗划得来吗','攒一筐衣服再洗能节约多少电'],
['用电热水器缩短淋浴的节电计算公式','淋浴流量和温升怎么换算成节电量','洗澡少冲一分钟一年省多少度电','一家三口每天少洗一会能省多少热水']]
TARGETS=[['空调温度调高1°C','50kWh'],['LED灯替代白炽灯','100kWh'],['拔掉待机插头','100kWh'],['洗衣机满载运行','50kWh'],['节电kWh','4.186','热效率']]
GUIDE=ST+['排障','防反弹']
def run():
    from rag.rag_engine import RAGEngine,normalize_document_metadata
    from rag.retriever import BM25Retriever
    from knowledge.storage_router import classify_document
    base=m.R/'knowledge_base'
    engine=RAGEngine.__new__(RAGEngine)
    chunks=[];sources=[];detail={};fallback=[];standards={}
    old=engine._chunk_document_fallback
    def fall(*a,**kw):
        fallback.append(a[1]['source'])
        return old(*a,**kw)
    engine._chunk_document_fallback=fall
    for f in sorted(base.rglob('*.md'),key=lambda f:f.relative_to(base).as_posix()):
        rel=f.relative_to(base)
        if any(part.startswith('_') for part in rel.parts[:-1]):continue
        content=f.read_text(encoding='utf8')
        route=classify_document(rel.as_posix(),content)
        if route.is_noisy_dump or not route.store_in_vector:continue
        meta=normalize_document_metadata(engine._parse_metadata(content),content)
        meta.update(source_path=str(rel),source=str(rel),category=f.parent.name,storage_class=route.storage_class)
        batch=engine._chunk_document(content,meta)
        sources.append(dict(path=rel.as_posix(),sha256=m.sha(f),chunks=len(batch)))
        for v in batch:
            code='d%04d'%(len(chunks)+1)
            chunks.append(v);assert v['id'] not in detail
            detail[v['id']]=code
            lines=v['content'].splitlines()
            def holds(tokens):
                return any(all(t in line for t in tokens) for line in lines)
            tags=[a+1 for a,test in enumerate(TARGETS) if holds(test)]
            if holds(GUIDE):tags+=[0]
            if tags:standards[code]=tags
    retriever=BM25Retriever(chunks)
    queries={};out=[]
    def locate(text):
        if text in queries:return queries[text]['ids']
        docs=retriever.retrieve(text,top_k=5)
        names=[detail[v.id] for v in docs]
        queries[text]=dict(terms=retriever._tokenize(text),ids=names,scores=[round(v.score,12) for v in docs])
        return names
    for a,group in enumerate(QUERIES,1):
        for b,q in enumerate(group,1):
            tech=locate(q)
            for st in ST:
                keyword='TTM 行为改变 '+st+'阶段'
                generic='TTM 行为改变阶段'
                for k in [3,5]:
                    def separate(key):
                        return list(dict.fromkeys(tech[:k-1]+locate(key)[:1]+tech))[:k]
                    strategies=dict(technical=tech[:k],joint=locate(q+' '+keyword)[:k],separate=separate(keyword),
                                    joint_generic=locate(q+' '+generic)[:k],separate_generic=separate(generic))
                    for method,found in strategies.items():
                        tech_ok=any(a in standards.get(n,[]) for n in found)
                        guide_ok=any(0 in standards.get(n,[]) for n in found)
                        out.append(dict(action=a,wording=b,question=q,stage=st,k=k,method=method,ids=' '.join(found),
                            tech=int(tech_ok),guide=int(guide_ok),joint=int(tech_ok and guide_ok)))
    posting={k:retriever._postings.get(k,[]) for k in sorted(set(t for v in queries.values() for t in v['terms']))}
    m.csvwrite('evidence_path',out)
    m.save('evidence_index',dict(count=len(chunks),n_sources=len(sources),k1=retriever.k1,b=retriever.b,
        tags=standards,length=retriever._doc_len,query=queries,posting=posting,targets=TARGETS,guide=GUIDE,questions=QUERIES))
    m.save('evidence_manifest',dict(release=m.R.name,sources=sources,fallback=fallback,
        deps=importlib.metadata.version('langchain-text-splitters'),modules={f:m.sha(m.R/f) for f in [
            'src/rag/rag_engine.py','src/rag/retriever.py','src/knowledge/storage_router.py','src/knowledge/ontology.py']}))
    print(len(sources),len(chunks),standards,len(fallback))
    for k,met in itertools.product((3,5),strategies):
        sample=[v for v in out if v['method']==met and v['k']==k]
        print(k,met,[sum(v[key] for v in sample) for key in ['tech','guide','joint']])
if __name__=='__main__':
    with tempfile.TemporaryDirectory(prefix='lookup-',dir=m.ROOT/'.dev-run') as t:
        p.setup(Path(t))
        try:run()
        finally:p.close()
