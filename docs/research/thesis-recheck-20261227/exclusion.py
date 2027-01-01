"""Use local private source fields only for exclusion checks. Do not print their values."""
from pathlib import Path
import re, zipfile, unicodedata
W=Path(__file__).resolve().parent
ROOT=W.parents[2]
S=ROOT/'.dev-run'/W.name
def private_terms():
    cover=(S/'base.txt').read_text(encoding='utf-8-sig').splitlines()[6].split('：')[-1].strip()
    rows=[[x.strip() for x in q.split('|')] for q in (S/'base_tables.txt').read_text(encoding='utf-8-sig').splitlines()]
    students=[row for row in rows if len(row)>=4 and '作者' in row[0] and '学号' in row[2]]
    supervisors=[row[1] for row in rows if len(row)>=2 and '导师' in row[0]]
    assert len(students)==len(supervisors)==1
    _,person,_,number=students[0][:4]
    assert cover==person and len(person)>=2 and re.fullmatch(r'\d{8}',number) and len(supervisors[0])>=2
    return (person,number,supervisors[0])

def check_text(txt,terms,label,collapse=False):
    txt=unicodedata.normalize('NFKC',txt)
    if collapse:txt=re.sub(r'[\s\u200b\u2060\ufeff]+','',txt)
    for i,v in enumerate(terms):
        if v in txt:raise ValueError('Private field '+str(i)+' found in '+label)
def verify_disclosures(files):
    import fitz
    from xml.etree import ElementTree as ET
    terms=private_terms()
    tests=0
    for i,key in enumerate(terms):
        try:check_text(' '.join(key),terms,'positive control',True)
        except ValueError:tests+=1
    assert tests==len(terms)
    n=0
    for f in W.rglob('*'):
        if not f.is_file() or f.suffix.lower() not in ('.py','.ps1','.md','.txt','.csv','.json'):continue
        check_text(f.read_text(encoding='utf-8-sig'),terms,'source '+f.suffix)
        n+=1
    # Word exports one associated MathML record per native object, used by accessible PDF readers.
    def symbols(t):
        return re.sub(r'\s+','',unicodedata.normalize('NFKC',t)).translate(str.maketrans({'−':'-', '∗':'*','′':"'" }))
    with zipfile.ZipFile(next(x for x in files if x.suffix=='.docx')) as z:
        doc=ET.fromstring(z.read('word/document.xml'))
        eqs=doc.findall('.//{*}oMath')
        word=[symbols(''.join(n.text or '' for n in obj.iter() if n.tag.endswith('}t'))) for obj in eqs]
        assert len(word)==24
    matches=0
    for f in files:
        label=f.suffix
        check_text(f.name,terms,label)
        if label=='.pdf':
            with fitz.open(f) as d:
                check_text(str(d.metadata)+d.get_xml_metadata()+str(d.get_toc())+''.join(p.get_text() for p in d),terms,label,True)
                count=len(word) if f.stem=='论文盲审修订稿' else 0
                names=['equation-%d.xml'%i for i in range(1,count+1)]
                assert len(names)==d.embfile_count() and set(d.embfile_names())==set(names)
                namespace='{http://www.w3.org/1998/Math/MathML}'
                for name,equation,om in zip(names,word,eqs):
                    t=d.embfile_get(name)
                    check_text(str(d.embfile_info(name))+t.decode('utf-8'),terms,'MathML')
                    assert b'<!DOCTYPE' not in t
                    elem=ET.fromstring(t)
                    assert elem.tag==namespace+'math'
                    assert all(n.tag.startswith(namespace) for n in elem.iter())
                    assert all(k in {'fence','largeop','display','mathcolor','columnalign','columnspacing'} for n in elem.iter() for k in n.attrib)
                    check_text(''.join(elem.itertext()),terms,'MathML',True)
                    assert symbols(''.join(elem.itertext()))==equation, name
                    assert len(elem.findall('.//{*}mfrac'))==len(om.findall('.//{*}f'))
                    matches+=1
        else:
            with zipfile.ZipFile(f) as z:
                check_text(str(z.namelist()),terms,label)
                for name in z.namelist():
                    if name.endswith(('.rels','.xml')):
                        t=z.read(name)
                        check_text(t.decode('utf-8-sig'),terms,label)
                        check_text(''.join(ET.fromstring(t).itertext()),terms,label,True)
                    if name.endswith(('.md','.csv','.txt','.json','.py')):
                        check_text(z.read(name).decode('utf-8-sig'),terms,label,True)
    return dict(files=len(files),mathml_verified=matches,research_text_files=n,identity_control_count=tests,scope='Local audit of text, XML, packages and PDF metadata. School retained. No external submission.')

