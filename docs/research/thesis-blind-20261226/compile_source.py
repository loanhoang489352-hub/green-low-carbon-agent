"""Parse both review and Word masters from the same text and references."""
from pathlib import Path
import json,re,hashlib,sys,collections
W=Path(__file__).resolve().parent
ROOT=W.parents[2];P=W/'paper_rewriting_output';S=ROOT/'.dev-run'/W.name;O=ROOT/'output'/W.name
F=P/'final_paper';F.mkdir(exist_ok=True)
cn='基于消费者偏好建模的绿色智能体设计与实现'
en='Design and Implementation of a Green Agent Based on Consumer Preference Modeling'
refs=json.loads((W/'reference_candidates.json').read_text(encoding='utf8'))
srcs=['abstract',*[f'ch{j}' for j in range(1,7)],'apA','apB']
cite=re.compile(r'\[([a-zA-Z0-9]+(?:,[a-zA-Z0-9]+)*)\]')
def compact(arr):
    bits=[];a=b=None
    for v in sorted(set(arr))+[10**5]:
        if a is None:a=b=v
        elif v==b+1:b=v
        else:
            bits.append(str(a) if b==a else (str(a)+','+str(b) if b==a+1 else f'{a}-{b}'))
            a=b=v
    return '['+','.join(bits)+']'
def parse():
    result=[];keys=[];anchors=collections.defaultdict(list);hh='';stats={}
    for src in srcs:
        txt=(P/'source'/(src+'.md')).read_text(encoding='utf-8-sig').strip()
        assert not re.search(r'[\x00-\x09\x0b-\x1f]',txt),src
        stats[src]=len(re.findall('[一-鿿]',txt))
        def mark(m):
            arr=[]
            for k in m[1].split(','):
                assert k in refs,(src,k)
                if k not in keys:keys.append(k)
                if hh not in anchors[k]:anchors[k].append(hh)
                arr.append(keys.index(k)+1)
            return compact(arr)
        for j,line in enumerate(txt.splitlines(),1):
            t=line.strip()
            if not t:continue
            if t.startswith('#'):
                level,hh=t.split(' ',1)
                result.append(('heading',len(level),hh,src))
            elif t.startswith('@'):
                tag,*parts=t[1:].split('|')
                if tag=='tab':result.append((tag,*parts,[],src))
                elif tag in ('fig','eq','keywords','note'):result.append((tag,*[cite.sub(mark,v) if tag=='note' else v for v in parts],src))
                else:raise ValueError(line)
            elif t.startswith('|'):
                assert result[-1][0]=='tab'
                cells=t.strip('|').split('|')
                assert len(cells)==len(result[-1][4].split(',')) and sum(map(int,result[-1][4].split(',')))==100,(src,line)
                result[-1][5].append([cite.sub(mark,v) for v in cells])
            else:result.append(('p',cite.sub(mark,t),src))
    place=next(j for j,r in enumerate(result) if r[-1]=='apA')
    result[place:place]=[('heading',1,'参考文献','refs')]+[('ref',i+1,refs[k], 'refs') for i,k in enumerate(keys)]
    return result,keys,anchors,stats
def compile():
    rec,keys,anchors,stats=parse()
    lines=['# '+cn,'','*'+en+'*','']
    for tag,*p in rec:
        src=p.pop()
        if tag=='heading':lines.append('#'*p[0]+' '+p[1])
        if tag=='p':lines.append(p[0])
        if tag=='ref':lines.append(f'[{p[0]}] {p[1]}')
        if tag=='keywords':lines.append(('关键词　' if '；' in p[0] else 'KEYWORDS　')+p[0])
        if tag=='eq':lines.append('$$ '+p[1]+r' \qquad ('+p[0]+') $$')
        if tag=='fig':
            lines.extend([f'![图{p[0]} {p[1]}](figures/{p[3]}.png)',f'图{p[0]}　{p[1]}',f'Figure {p[0]} {p[2]}'])
        if tag=='tab':
            lines.extend([f'表{p[0]}　{p[1]}',f'Table {p[0]} {p[2]}',''])
            for i,row in enumerate(p[4]):
                lines.append('|'+'|'.join(row)+'|')
                if i==0:lines.append('|'+'---|'*len(row))
        if tag=='note':lines.append('注　'+p[0])
        lines.append('')
    doc='\n'.join(lines)
    (F/'manuscript.md').write_text(doc,encoding='utf8')
    (P/'citation_audit.md').write_text('# 正文首次次序、引用定位与文献键\n\n以下为主张检索位置，来源的专门核验与限制另见引用支持库。定位不等同于重新取得每一份原文。\n\n'+'\n\n'.join(f'[{j+1}] {k}　{refs[k]}\n\n'+'、'.join(anchors[k]) for j,k in enumerate(keys)),encoding='utf8')
    stats.update(counts=dict(collections.Counter(r[0] for r in rec)),cjk_body=sum(stats[n] for n in srcs[1:7]),sha256=hashlib.sha256(doc.encode()).hexdigest())
    (W/'manuscript_stats.json').write_text(json.dumps(stats,ensure_ascii=False,indent=2),encoding='utf8')
    print(stats)
if __name__=='__main__':compile()

