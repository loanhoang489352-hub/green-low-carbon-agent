"""Validate anonymous Word export against the source and the companion PDF, then stage copies."""
from pathlib import Path
from lxml import etree as ET
import zipfile,fitz,re,unicodedata,json,hashlib,shutil,sys,collections,io
from compile_source import W,S,P,F,ROOT,O,cn,parse
from PIL import Image
from exclusion import private_terms
def sha(p):return hashlib.sha256(p.read_bytes()).hexdigest()
def norm(t):
    return re.sub(r'\s+|\u00ad|\u200b|\u2060|\ufeff','',unicodedata.normalize('NFKC',t)).translate(str.maketrans({'‐':'-','–':'-','—':'-','‑':'-','−':'-','∕':'/','•':'·'}))
def xmlstr(root):
    return ET.tostring(root,xml_declaration=True,encoding='UTF-8',standalone=True)
def docx_copy(src,dst):
    with zipfile.ZipFile(src) as zz,zipfile.ZipFile(dst,'w',zipfile.ZIP_DEFLATED,compresslevel=9) as archive:
        assert zz.testzip() is None
        for n in zz.namelist():
            b=zz.read(n)
            if n in ('docProps/core.xml','docProps/app.xml'):
                q=ET.fromstring(b)
                for s in list(q):
                    key=ET.QName(s.tag).localname
                    if key in ['creator','lastModifiedBy','Company','Manager','lastPrinted','description','keywords','identifier']:q.remove(s)
                    if key=='revision':s.text='1'
                    if key=='TotalTime':s.text='0'
                b=xmlstr(q)
            if n=='word/settings.xml':
                q=ET.fromstring(b)
                for a in list(q):
                    if ET.QName(a.tag).localname in ('docId','attachedTemplate','mailMerge'):q.remove(a)
                b=xmlstr(q)
            info=zipfile.ZipInfo(n,date_time=(2026,12,26,12,0,0))
            info.compress_type=zipfile.ZIP_DEFLATED
            archive.writestr(info,b)
def pdf_copy(src,dst):
    with fitz.open(src) as f:
        f.del_xml_metadata()
        f.set_metadata(dict(title=cn,subject='硕士学位论文',author=''))
        f.save(dst,garbage=3,deflate=True)
def banned():
    return [*private_terms(),r'C:\Users',Path.home().name+'\\','D:\\green-agent','greenagent.top','.public-run','data-prod','localhost','待填','请插入','TODO','FIXME','ChatGPT','OpenAI Codex','导师姓名','学号：','联系电话','[此处','Error!','错误!未定义','错误!未找到','�']
def verify(docx,pdf,build):
    checks={};errs=[]
    def check(b,desc):
        if not b:errs.append(desc)
    src,keys,anc,stats=parse()
    x='{http://schemas.openxmlformats.org/wordprocessingml/2006/main}'
    xm='{http://schemas.openxmlformats.org/officeDocument/2006/math}'
    def tx(p):return ''.join(t.text or '' for t in p.iter(x+'t'))
    with zipfile.ZipFile(docx) as z,zipfile.ZipFile(S/('word'+build+'.docx')) as orig:
        check(z.testzip() is None,'zip')
        allxml=''.join(z.read(n).decode('utf8') for n in z.namelist() if n.endswith(('.xml','.rels')))
        check(z.read('word/document.xml')==orig.read('word/document.xml'),'body changed')
        check('TargetMode="External"' not in allxml and 'file:///' not in allxml and 'w:author=' not in allxml,'external links or annotations')
        check(not any('comment' in n.lower() or '.bin' in n or 'people.xml' in n for n in z.namelist()),'comments')
        meta=ET.fromstring(z.read('docProps/core.xml'))
        check(not any(ET.QName(t.tag).localname in ('creator','lastModifiedBy') for t in meta),'core')
        for n in z.namelist():
            if n.startswith('word/media/'):
                im=Image.open(io.BytesIO(z.read(n)))
                check(not im.getexif() and not getattr(im,'text',{}),f'picture metadata {n}')
        doc=ET.fromstring(z.read('word/document.xml'))
        check(not any(list(doc.iter(x+k)) for k in ['del','ins','moveTo','moveFrom','commentRangeStart','vanish']),'tracked / hidden content')
        styles=collections.Counter(a.get(x+'val') for a in doc.iter(x+'pStyle'))
        check([styles[k] for k in ['FigCN','FigEN','TabCN','TabEN','PaperRef','EquationLine']]==[8,8,36,36,79,24],'caption styles')
        instr=collections.Counter(p.text.strip().split()[0] for p in doc.iter(x+'instrText') if (p.text or ' ').strip())
        check(instr['PAGEREF']==195 and instr['TOC']==3,'Word fields')
        checks.update(formulas=len(list(doc.iter(xm+'oMath'))),fractions=len(list(doc.iter(xm+'f'))),tables=len(list(doc.iter(x+'tbl'))),illustrations=styles['FigCN'],references=styles['PaperRef'],page_fields=instr['PAGEREF'])
        check(checks['formulas']==24 and checks['fractions']==5 and checks['tables']==36,'math and tables')
        for a in doc.iter(x+'sectPr'):
            t=a.find(x+'pgMar')
            dims=[int(t.get(x+k)) for k in ['top','bottom','left','right','gutter']]
            check(all(abs(r-v*1440/25.4)<2 for r,v in zip(dims,[30,25,25,25,10])),'margins')
        check(len(keys)==79 and set(anc)==set(keys),'references with no callout')
        main=tx(doc)
        for r in src:
            if r[0]=='p':check(r[1] in main,'body Word '+r[1][:14])
        checks['cjk_main']=sum(stats['ch'+str(j)] for j in range(1,7))
    with fitz.open(pdf) as d:
        allpages=[p.get_text() for p in d]
        bypage=[norm(t) for t in allpages]
        alltxt=''.join(bypage)
        check(not d.metadata.get('author') and not d.get_xml_metadata(),'PDF author')
        check(all(abs(p.rect.width-595.3)<1 and abs(p.rect.height-841.9)<1 for p in d),'A4')
        marks=d.get_toc()
        first=marks[2][2]
        checks.update(pages=len(d),first_body_page=first,bookmarks=len(marks),blank=[i+1 for i,p in enumerate(bypage) if not p])
        check(not checks['blank'],'blank physical page(s) '+str(checks['blank']))
        check(marks[:2]==[[1,marks[0][1],2],[1,marks[1][1],3]],'front opening')
        check(all(n<k for n,k in zip([q[2] for q in marks if q[0]==1],[q[2] for q in marks if q[0]==1][1:])),'chapter opening collisions')
        text_pages=[]
        last_heading=''
        for idx,(p,pg) in enumerate(zip(d,allpages),1):
            if not pg.strip():continue
            if idx<first:continue
            q=pg.strip().splitlines()
            check(q[1].strip()==str(idx-first+1),f'page field p{idx}')
            if (idx-first+1)%2==0:check(norm(q[0])==norm('北京交通大学硕士学位论文'),f'even p{idx}')
            else:
                a=[t for i,t,n in marks if i==1 and n<=idx][-1]
                name=re.sub(r'^(第\d+章|附录[A-Z])\s*','',a)
                check(norm(q[0])==norm(name),f'odd p{idx}')
            check(len(q)>2 and norm(''.join(q[2:])),f'header-only p{idx}')
            text_pages.append(norm(''.join(q[2:])))
        check(len(marks)==151,'outline count')
        titles=[r for r in src if r[0]=='heading']
        entries=[(r[1],r[2]) for r in titles]
        for (n,s,k),(lv,t) in zip(marks,entries):
            check(n==lv and norm(s)==norm(t),'source heading '+t)
            check(norm(t) in bypage[k-1],'target heading '+t)
        index=[];targets=[]
        def roman(n):
            t=''
            for value,sign in [(10,'X'),(9,'IX'),(5,'V'),(4,'IV'),(1,'I')]:
                t+=sign*(n//value);n%=value
            return t
        for i in range(1,first-1):
            lines=allpages[i].strip().splitlines()
            check(len(lines)>2 and lines[1].strip()==roman(i),f'front number {i+1}')
            if lines and i%2==0:check(norm(lines[0])==norm('北京交通大学硕士学位论文'),f'front header {i+1}')
        for j in range(3,first-1):
            for r in allpages[j].splitlines():
                m=re.match(r'^\s*(.+?)\s*\.{3,}\s*(\d+|[IVX]+)\s*$',r)
                if m:index.append((norm(m[1]),m[2]))
            targets.extend(x['page']+1 for x in d[j].get_links() if x.get('kind')==1)
        expected=[norm(t) for lv,t in entries]
        for cat,label in [('fig','图'),('tab','表')]:
            expected.extend(norm(label+r[1]+r[2]) for r in src if r[0]==cat)
        check(len(index)==len(targets)==len(expected)==195,'toc entries / destinations '+str([len(index),len(targets),len(expected)]))
        for i,((item,num),target,v) in enumerate(zip(index,targets,expected)):
            check(v==item,f'toc text {i} {item[:24]} {v[:24]}')
            check(num==('I' if i==0 else 'II' if i==1 else str(target-first+1)),f'toc page {i} {num} {target}')
            if i<len(marks):check(marks[i][2]==target,'bookmark mismatch '+item)
            else:check(v in bypage[target-1],f'caption target {v}')
        checks['verified_toc']=len(index);checks['verified_internal_links']=len(targets)
        for j,rec in enumerate([r for r in src if r[0]=='fig']):
            k=targets[len(marks)+j]
            check(len(d[k-1].get_image_info())==1 and norm('Figure '+rec[1]+rec[3]) in bypage[k-1],'fig '+rec[1])
        for j,rec in enumerate([r for r in src if r[0]=='tab']):
            k=targets[len(marks)+8+j]
            check(norm('Table '+rec[1]+rec[3]) in bypage[k-1],'table EN '+rec[1])
            for ri,vals in enumerate(rec[5]):
                for col,v in enumerate(vals):
                    check(norm(v) in bypage[k-1],f'table split {rec[1]}/{ri}.{col} '+v[:15])
        body=norm(''.join(text_pages))
        for kind,*args,unit in src:
            if kind=='p':
                v=norm(args[0])
                check(v in body if unit!='abstract' else v in alltxt,'pdf paragraph '+unit+' '+v[:14])
            elif kind=='eq':check('('+args[0]+')' in body,'eq '+args[0])
            elif kind=='ref':
                n,ref=args;check(norm('['+str(n)+']'+ref) in body,'pdf citation '+str(n))
            elif kind=='note':check(norm('注'+args[0]) in body,'pdf note '+unit+' '+args[0][:9])
        full=norm(allxml+'\n'+main+'\n'+alltxt)
        for j,t in enumerate(banned()):check(norm(t).lower() not in full.lower(),'blocked identifier or artifact '+str(j))
        layout=json.loads((S/('view'+build)/'layout.json').read_text(encoding='utf8'))
        check(len(layout['equations'])==checks['formulas'],'printed math labels')
        check(len(layout['images'])==9 and layout['images'][0][0]==1,'printed images')
        checks.update(illustration_and_cover=len(layout['images']),verified_reference_entries=styles['PaperRef'],conditions='A4, no visible identity, no external file links, chapters start on new pages, no parity padding')
    checks['issues']=errs
    checks['docx_sha256']=sha(docx);checks['pdf_sha256']=sha(pdf)
    return checks
def main(build,publish=False):
    st=S/('stage'+build);st.mkdir(exist_ok=True)
    wd,pd=st/'论文盲审修订稿.docx',st/'论文盲审修订稿.pdf'
    docx_copy(S/('word'+build+'.docx'),wd)
    pdf_copy(S/('word'+build+'.pdf'),pd)
    q=verify(wd,pd,build)
    (st/'paper_check.json').write_text(json.dumps(q,indent=2,ensure_ascii=False),encoding='utf8')
    print('checks',len(q['issues']),q['issues'][:16],flush=True)
    if q['issues']:sys.exit(1)
    if publish:
        for f in (wd,pd):
            for target in (O/f.name,F/('paper'+f.suffix)):
                shutil.copyfile(f,target);assert sha(f)==sha(target)
        shutil.copyfile(st/'paper_check.json',W/'paper_check.json')
        print('Published build',build,q['pages'],q['cjk_main'],q['verified_internal_links'])
if __name__=='__main__':main(sys.argv[1],'--publish' in sys.argv)

