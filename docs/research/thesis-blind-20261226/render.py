"""Review all exported pages, caption presence, running text, margins and page usage."""
from pathlib import Path
import json,fitz,re,sys,collections,os
from PIL import Image, ImageDraw
W=Path(__file__).resolve().parent
S=W.parents[2]/'.dev-run'/W.name
O=W.parents[2]/'output'/W.name
def report(tag,filename=None,selection=(),scale=1.3):
    f=filename or S/('word'+tag+'.pdf')
    out=S/('view'+tag);out.mkdir(exist_ok=True)
    pdf=fitz.open(f);pg=[];heads=[];large=[];captions=[];alltext=[];bs=[];fig=[];eq=[]
    for i,p in enumerate(pdf):
        page=i+1
        if selection and page not in selection:continue
        t=p.get_text()
        alltext.append(t)
        if selection:
            pix=p.get_pixmap(matrix=fitz.Matrix(scale,scale),alpha=False)
            pix.save(str(out/(str(page)+'.png')))
            continue
        d=p.get_text('dict',flags=fitz.TEXTFLAGS_DICT & ~fitz.TEXT_PRESERVE_IMAGES)
        lines=[]
        for b in d['blocks']:
            if 'lines' not in b:continue
            for l in b['lines']:
                s=''.join(ss['text'] for ss in l['spans']).strip()
                if not s:continue
                size=max(round(ss['size'],1) for ss in l['spans'])
                x,y,r,v=l['bbox']
                lines.append((s,round(x,1),round(y,1),round(r,1),round(v,1),size))
                if re.match(r'(表|图|Table |Figure )[\dAB]+[‐－-]\d+(?:\s|$)',s) and not re.search(r'\.{3}|\d+\.{2}',s):
                    captions.append((page,s,round(y)))
                if size>=13.9 and 75<y<760:heads.append((page,s,size))
                if x<64 or r>532:large.append((page,s[:30],round(x),round(r),round(y)))
                if re.match(r'^[（(][3-5]-\d+[)）]$',s):eq.append((page,s,y))
        header=''.join(l[0] for l in lines if l[2]<72)
        footer=''.join(l[0] for l in lines if l[2]>765)
        body=[l for l in lines if 72<=l[2]<=765]
        ims=p.get_image_info()
        if ims:fig.append((page,[tuple(round(u) for u in v['bbox']) for v in ims]))
        maxy=max([l[4] for l in body]+[m['bbox'][3] for m in ims]+[0])
        pg.append(dict(page=page,header=header,footer=footer,n=len(body),numwords=len(t.strip()),maxy=round(maxy),first=''.join(l[0] for l in body[:3])[:32],last=''.join(l[0] for l in body[-3:])[-32:],links=len(p.get_links()),image=len(ims)))
        bs.append(lines)
        if (i%16)==0:
            grid=Image.new('RGB',(4*320,4*464),'#ccd0d4')
            draw=ImageDraw.Draw(grid)
        pix=p.get_pixmap(matrix=fitz.Matrix(.52,.52),alpha=False)
        im=Image.frombytes('RGB',(pix.width,pix.height),pix.samples)
        ix=(i%4)*320+5;iy=((i%16)//4)*464+4
        grid.paste(im,(ix,iy))
        draw.text((ix+144,iy+440),str(page),fill='#222222')
        if i%16==15 or i+1==len(pdf):grid.save(out/f"sheet{i//16+1}.png")
    if selection:return
    data=dict(pages=pg,heads=heads,large=large,captions=captions,images=fig,equations=eq,toc=pdf.get_toc())
    (out/'layout.json').write_text(json.dumps(data,ensure_ascii=False,indent=2),encoding='utf-8')
    (out/'boxes.json').write_text(json.dumps(bs,ensure_ascii=False),encoding='utf-8')
    (out/'pages.txt').write_text('\f'.join(alltext),encoding='utf-8')
    print('pages',len(pg),'toc',len(data['toc']),'heads',len(heads),'captions',len(captions),'equations',len(eq),'images',len(fig),'long',len(large))
    print('short',[(q['page'],q['footer'],q['maxy'],q['n']) for q in pg if q['maxy']<500])
    print('over',large[:6])
    print('major headings',[(p,s[:13]) for p,s,n in heads if n>=15.8 and p>1])
    assert not re.search('错误[!！]|Error!|REF #|�', '\n'.join(alltext))
if __name__=='__main__':
    tag=sys.argv[1]
    file=O/('论文盲审修订稿.pdf' if tag=='final' else '盲审诊断与逐章对照.pdf') if tag in ('final','diag') else None
    report(tag,file,[int(x) for x in sys.argv[2:]],float(os.getenv('REVIEW_SCALE','1.35')))

