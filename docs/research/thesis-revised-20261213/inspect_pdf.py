from pathlib import Path
from PIL import Image,ImageDraw
import fitz,re,docx,zipfile,hashlib,json
from collections import Counter
here=Path(__file__).parent
dst=Path('output/thesis-revised-20261213')
d=fitz.open(dst/'论文修订稿.pdf')
out=Path('output/thesis-revised-20261213/_work/renders')
out.mkdir(exist_ok=True,parents=True)
pages=[]
for i,p in enumerate(d):
    t=p.get_text()
    pages.append(t)
    blocks=[b for b in p.get_text('blocks') if 64<b[1]<770]
    if len(t)<110 or (blocks and max(b[3] for b in blocks)<440) or any(x in t for x in ('�','□','???','错误!','错误！','书签未定义','未找到引用源')): print(i+1,len(t),t[:60].replace('\n',' '))
    if i%20==0:
        sheet=Image.new("RGB",(5*237,4*354),"#d1d1d1")
    x,y=i%5*237,i%20//5*354
    pix=p.get_pixmap(matrix=fitz.Matrix(1.1,1.1))
    im=Image.frombytes('RGB',(pix.width,pix.height),pix.samples)
    im.save(out/f'{i+1}.png')
    im.thumbnail((233,330))
    sheet.paste(im,(x,y+20))
    ImageDraw.Draw(sheet).text((x+7,y+2),str(i+1),fill='#000000')
    if i%20==19 or i==len(d)-1:sheet.crop((0,0,1185,y+354)).save(out/f'grid{i//20}.png')
text=''.join(pages)
w=docx.Document(dst/'论文修订稿.docx')
print('anchors',[(i+1, re.sub(r'\s','',t)[:46]) for i,t in enumerate(pages) if any(x in t for x in ('第1章','第2章','第3章','第4章','第5章','第6章','（4-6）','（4-7）','（4-8）','（5-4）','图2-1 ','表5-7 ','表5-8 ','表5-9 ','表5-12 ','参考文献','附录D '))])
print('normal',pages[-1][-105:])
for i,p in enumerate(w.paragraphs):
    if p.text.startswith('第1章') and p.style.name=='Heading 1': start=i
    if p.text=='参考文献' and p.style.name=='Heading 1':end=i
t='\n'.join(p.text for p in w.paragraphs[start:end])
print('chars',len(re.findall('[一-龥]',t)),'miss',set(range(1,80))-set(map(int,re.findall(r'\[(\d+)\]',t))))
print('TOC:',[p.text for p in w.paragraphs if p.style.name.lower()=='toc 1'])
print('legacy',[(i,p.text[:22]) for i,p in enumerate(w.paragraphs) if re.search('贝叶斯|开题|导师交流|稿件|本稿|待实施|随稿',p.text)])
print('new formula',[(i+1,l) for i,t in enumerate(pages) for l in t.splitlines() if '（5-4）' in l or '（4-6）' in l or '（4-7）' in l or '（4-8）' in l][:10])
(out/'pages.json').write_text(json.dumps(pages,ensure_ascii=False),encoding='utf8')
