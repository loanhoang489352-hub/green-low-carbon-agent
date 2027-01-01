"""A separate review memo for the author. The thesis does not include internal scores."""
from pathlib import Path
import re,sys,json,os,math,functools
from reportlab.pdfgen import canvas
from reportlab.lib.pagesizes import A4
from reportlab.lib.colors import HexColor as col
from reportlab.pdfbase import pdfmetrics as fm
from reportlab.pdfbase.ttfonts import TTFont
W=Path(__file__).resolve().parent;ROOT=W.parents[2];O=ROOT/'output'/W.name;S=ROOT/'.dev-run'/W.name
F=Path(r'C:\Windows\Fonts')
for font,file in [('st','simsun.ttc'),('ht','simhei.ttf'),('tn','times.ttf'),('tb','timesbd.ttf')]:
    fm.registerFont(TTFont(font,str(F/file),subfontIndex=0))
BW,H=A4;L=49;right=BW-L;A=right-L
teal='#00685F';ink='#192E34';mid='#466268';gray='#60787C';line='#B3C8C6';pale='#EAF4F1';fill='#F4F8F7';snow='#FFFFFF'
src=(W/'diagnosis.md').read_text(encoding='utf-8-sig').strip().split('\n## ')[1:]
assert len(src)==10
fracs=[[.168,.35,.482],[.20,.374,.426],[.175,.40,.425],[.26,.302,.438],[.24,.26,.16,.34],[.268,.123,.17,.439],[.196,.382,.422],[.181,.395,.424],[.242,.345,.413],[.242,.403,.355]]
section=['评审结论','创新沿革','问卷效度','本地参考','方法贡献','强对照','画像修订','阶段与计量','逐章索引','答辩准备']
theme=['审阅对象为第15版，修改体现在第16版','以开题、答辩初稿和两次修订交叉定位','问卷读回、处理器输出和设备估量分别计量','参考页码以项目阅读留档所载版本为准','第3.5节与表5-15','表5-16至表5-19，附录B表B-5','家庭记录与外部合同分开解释','原型阶段提示和词项检索分开检验','正文与附录按送审稿页脚标注','后续研究方案尚未实施']
out=(S if '--stage' in sys.argv else O)/'盲审诊断与逐章对照.pdf'
c=canvas.Canvas(str(out),pagesize=A4,pageCompression=1,invariant=1)
c.setTitle('盲审诊断与逐章对照');c.setSubject('基于消费者偏好建模的绿色智能体设计与实现');c.setAuthor('');c.setCreator('')
startchars='。？！。，、，；．：】）》〉」』”’.,:?!%)%）℃‰'
endchars='“【《‘（([「'
def parts(s,strong=False):
    arr=[]
    for part in re.split(r'(\*\*.*?\*\*)',s):
        if not part:continue
        b=strong or part.startswith('**')
        for x in re.split(r'([ -~−–—]+)',part.strip('*')):
            if not x:continue
            latin=bool(re.fullmatch(r'[ -~−–—]+',x))
            arr.append((x,('tb' if b else 'tn') if latin else ('ht' if b else 'st')))
    return arr
@functools.lru_cache(None)
def wid(s,sz,b=False):
    return sum(fm.stringWidth(x,font,sz) for x,font in parts(s,b))
def write(x,y,s,sz,color=ink,b=False,center=False,rt=False):
    if center:x-=wid(s,sz,b)/2
    if rt:x-=wid(s,sz,b)
    for t,f in parts(s,b):
        c.setFillColor(col(teal if f=='ht' and not b and color==ink else color))
        c.setFont(f,sz)
        c.drawString(x,y,t)
        x+=fm.stringWidth(t,f,sz)
    return x
def wrap(s,sz,width,bold=False):
    cur='';ln=[]
    toks=re.findall(r'\*\*[^*]+\*\*|[a-zA-Z0-9_−+-][a-zA-Z0-9_.%/–—-]*|\s+|.',s)
    for tok in toks:
        if not cur and not tok.strip():continue
        if cur and wid(cur+tok,sz,bold)>width-1:
            if tok[0] in startchars:
                back=re.search(r'(?:[0-9a-zA-Z_./%−—]+|.)$',cur.rstrip())[0]
                cur=cur.rstrip()[:-len(back)];tok=back+tok
            if cur.endswith(tuple(endchars)):tok=cur[-1]+tok;cur=cur[:-1]
            if cur.strip():ln.append(cur.strip())
            cur=''
        if tok.strip() or cur:cur+=tok
    if cur.strip():ln.append(cur.strip())
    return ln
def rule(x,a,b,y,w=.5,color=line):
    c.setLineWidth(w);c.setStrokeColor(col(color));c.line(x,a,b,y)
def read(raw):
    a=raw.splitlines();title=a.pop(0)[3:].strip();out=[]
    for t in a:
        if not t.strip():continue
        if t[0]=='|':
            if not out or out[-1][0]!='T':out.append(('T',[]))
            out[-1][1].append(t[1:-1].split('|'))
        elif t.startswith('### '):out.append(('h',t[4:]))
        else:out.append(('p',t.strip()))
    return title,out
def format_blocks(num,items,scale=1.0,draw=False):
    y=H-117
    sz=11.8*scale; ts=10.65*scale
    def rect(x,y,w,h,cl):
        c.setFillColor(col(cl));c.rect(x,y,w,h,stroke=0,fill=1)
    for i,(k,v) in enumerate(items):
        if k=='h':
            y-=5*scale if i else 0
            if draw:write(L,y-12.2*scale,v,13*scale,teal,True)
            y-=22.7*scale
        elif k=='p':
            flag=(i==len(items)-1 and num in [1,2,3,4,5,6,7,8,9,10]) or (i==0 and num==1)
            side=10 if flag else 0
            step=sz*1.585
            ls=wrap(v,sz,A-2*side)
            if flag:
                if draw:
                    rect(L,y-step*len(ls)-13,A,step*len(ls)+13,pale)
                    rect(L,y-step*len(ls)-13,2.0,step*len(ls)+13,teal)
                y-=7
            for row in ls:
                if draw:
                    assert wid(row,sz)<=A-2*side+.5,(num,row)
                    write(L+side,y-sz,row,sz)
                y-=step
            if flag:y-=6
            y-=8.5*scale
        else:
            widths=[w*A for w in fracs[num-1]]
            assert len(widths)==len(v[0])
            step=ts*1.445
            y-=1.0
            for j,row in enumerate(v):
                hi=j==0;total=row[0]=='合计';isbold=hi or total
                lines=[wrap(s,ts,w-11,isbold or m==0) for m,(s,w) in enumerate(zip(row,widths))]
                rh=max(map(len,lines))*step+8.4*scale
                if draw:
                    if hi or total or j%2==0:rect(L,y-rh,A,rh,teal if hi else pale if total else fill)
                    x=L
                    for m,(bits,w) in enumerate(zip(lines,widths)):
                        onmid=num in [5,6] and m in [1,2]
                        cy=y-(rh-step*len(bits))/2-ts
                        for k1,b in enumerate(bits):
                            assert wid(b,ts,isbold or m==0)<=w-8,(num,b)
                            write(x+w/2 if onmid else x+5.5,cy-k1*step,b,ts,snow if hi else teal if total or m==0 else ink,isbold or m==0,center=onmid)
                        x+=w
                    if not hi:rule(L,y-rh,right,y-rh,.45 if j<len(v)-1 else .8,line if j<len(v)-1 else teal)
                y-=rh
            y-=11*scale
    return y
def page(num,title,items):
    c.bookmarkPage('r'+str(num));c.addOutlineEntry(title,'r'+str(num),level=0,closed=False)
    write(L,H-37,'硕士学位论文    /    第16版内部复核',10,teal,True)
    write(right,H-37,'2026.12.28      /      '+section[num-1],10,mid,True,rt=True)
    rule(L,H-49,right,H-49,.9,teal)
    write(L,H-90,'%02d'%num,29,teal,True)
    write(L+51,H-88,title,20,ink,True)
    scale=1.06
    while scale>.76 and format_blocks(num,items,scale)<61:scale-=.01
    y=format_blocks(num,items,scale,True)
    print(num,round(scale,2),round(y,1))
    assert y>58,(num,y)
    rule(L,52,right,52,.55)
    write(L,34,theme[num-1],9.5,mid,False)
    write(right,34,'%02d  /  10'%num,10,teal,True,rt=True)
    resources={
        3: ('家庭调查原始资料','https://www.eib.org/en/surveys/climate-survey/all-resources'),
        5: ('等价类判定原文','https://proceedings.neurips.cc/paper_files/paper/2010/file/1e6e0a04d20f50967c64dac2d639a577-Paper.pdf'),
        7: ('合同调查数据','https://doi.org/10.5281/zenodo.22829058'),
        8: ('北京居民用电价格','https://fgw.beijing.gov.cn/bmcx/djcx/jzldj/202110/t20211025_2520169.htm')}
    if num in resources:
        lbl,url=resources[num]
        write(right-70,34,lbl,9.5,teal,True,rt=True)
        c.linkURL(url,(right-70-wid(lbl,9.5,True),29,right-70,44),relative=0,thickness=0)
    c.showPage()
for j,body in enumerate(src,1):page(j,*read(body))
c.save()

