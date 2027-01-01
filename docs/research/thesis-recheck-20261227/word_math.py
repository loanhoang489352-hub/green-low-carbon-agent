"""Small native OMML typesetter for this paper's 24 equations."""
import re
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
def el(k,**attrs):
    node=OxmlElement(k)
    for a,v in attrs.items():node.set(qn(k.split(':')[0]+':'+a),str(v))
    return node
def block(k,body):
    p=el('m:'+k)
    for b in body:p.append(b)
    return p
def txt(t,normal=False):
    m=el('m:r');pr=el('m:rPr')
    if normal:pr.append(el('m:sty',val='p'))
    m.append(pr)
    rp=el('w:rPr')
    if re.search('[一-鿿]',t):
        rp.append(el('w:rFonts',eastAsia='宋体',ascii='Cambria Math',hAnsi='Cambria Math',hint='eastAsia'))
    else:rp.append(el('w:rFonts',ascii='Cambria Math',hAnsi='Cambria Math'))
    rp.append(el('w:sz',val=24));m.append(rp)
    v=el('m:t');v.set(qn('xml:space'),'preserve');v.text=t;m.append(v)
    return m
def omml(s):
    j=0
    def group():
        nonlocal j
        assert s[j]=='{',(s,j)
        j+=1
        b=parse(True)
        assert s[j]=='}'
        j+=1
        return b
    def parse(stop=False):
        nonlocal j
        parts=[]
        while j<len(s):
            if stop and s[j]=='}':break
            if s.startswith('\\frac',j):
                j+=5
                b=el('m:f');b.append(block('num',group()));b.append(block('den',group()))
            else:
                m=re.match(r'log|max|min|age|BS|[一-鿿]+|\d+\.\d+|\d+| +|.',s[j:])
                token=m[0];j+=len(token)
                normal=(token in ['log','max','min','age','BS'] or not re.match('[A-Za-zα-ωΑ-Ω]',token))
                if j<len(s) and s[j]=='′':token+='′';j+=1
                b=txt(token.replace('，',', '),normal)
            sub=sup=None
            while j<len(s) and s[j] in ['_','^']:
                c=s[j];j+=1
                if c=='_':sub=group()
                if c=='^':sup=group()
            if sub or sup:
                name='sSubSup' if sub and sup else 'sSub' if sub else 'sSup'
                new=el('m:'+name)
                new.append(block('e',[b]))
                if sub:new.append(block('sub',sub))
                if sup:new.append(block('sup',sup))
                b=new
            parts.append(b)
        return parts
    nodes=parse();assert j==len(s)
    return nodes
def make_math(s):
    out=el('m:oMath')
    seg=s.split('  ∥  ')
    if len(seg)>1:
        a=el('m:eqArr');props=el('m:eqArrPr');props.append(el('m:baseJc',val='center'));a.append(props)
        for z in seg:a.append(block('e',omml(z)))
        out.append(a)
    else:
        for v in omml(s):out.append(v)
    return out

