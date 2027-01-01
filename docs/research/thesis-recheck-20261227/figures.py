"""Original research graphics. Vector originals at print width, PNGs for Word at 360 dpi."""
from compile_source import W,F,S,json
import math,os,re
from reportlab.pdfgen.canvas import Canvas
from reportlab.lib.colors import HexColor
from reportlab.pdfbase import pdfmetrics as ft
from reportlab.pdfbase.ttfonts import TTFont
import fitz
from pathlib import Path
G=F/'figures';G.mkdir(parents=True,exist_ok=True)
D=S/'graphic_review';D.mkdir(parents=True,exist_ok=True)
for key,filename in [('song','simsun.ttc'),('t','times.ttf'),('tb','timesbd.ttf'),('he','simhei.ttf')]:
    ft.registerFont(TTFont(key,str(Path('C:/Windows/Fonts')/filename)))
def load(n):return json.loads((W/(n+'.json')).read_text(encoding='utf8'))
ink='#152426';green='#095B54'; grey='#536566';pale='#E3F1ED';light='#F0F3F2';grid='#C0CCCB';paper='#FFFFFF';dim='#354445'
def col(x):return HexColor(x)
class Chart:
    def __init__(self,name,h,s=10,w=424):
        self.name=name;self.w=w;self.h=h;self.s=s
        c=self.c=Canvas(str(D/(name+'.pdf')),pagesize=(w,h),invariant=True)
        c.setAuthor('');c.setTitle('');c.setLineJoin(1);c.setLineCap(1)
    def stroke(self,color,width,dash=None):
        self.c.setStrokeColor(col(color));self.c.setLineWidth(width)
        if dash:self.c.setDash(dash,0)
        else:self.c.setDash()
    def line(self,x,y,u,v,color=dim,width=.75,dash=None):
        self.stroke(color,width,dash);self.c.line(x,self.h-y,u,self.h-v)
    def path(self,pts,color=dim,width=.8,dash=None):
        for a,b in zip(pts,pts[1:]):self.line(*a,*b,color,width,dash)
    def arrow(self,x,y,u,v,color=dim,width=.8,dash=None):
        self.line(x,y,u,v,color,width,dash)
        a=math.atan2(v-y,u-x);L=4.5
        for b in (a+.43,a-.43):self.line(u,v,u-L*math.cos(b),v-L*math.sin(b),color,width)
    def rect(self,x,y,w,h,fill=None,border=None,lw=.7):
        if fill:self.c.setFillColor(col(fill))
        if border:self.stroke(border,lw)
        self.c.rect(x,self.h-y-h,w,h,stroke=int(bool(border)),fill=int(bool(fill)))
    def dot(self,x,y,r=3,filled=True,color=green,square=False):
        if square:self.rect(x-r,y-r,r*2,r*2,color if filled else paper,color,1.1);return
        self.stroke(color,1.1);self.c.setFillColor(col(color if filled else paper))
        self.c.circle(x,self.h-y,r,stroke=1,fill=1)
    def txt(self,x,y,t,align='c',color=ink,size=None,b=False,maxw=None):
        s=size or self.s;chunks=re.findall(r'[ -~]+|[^ -~]+',str(t));w=0;r=[]
        for z in chunks:
            face=('tb' if b else 't') if z[0].isascii() else 'song'
            n=ft.stringWidth(z,face,s);r.append((z,face,n));w+=n
        left=x if align=='l' else x-w if align=='r' else x-w/2
        if left<-.1 or left+w>self.w+.1 or (maxw and w>maxw+.2):print('CHECK',self.name,t,round(left,1),round(w,1),maxw)
        self.c.setFillColor(col(color))
        for z,f,n in r:
            self.c.setFont(f,s);self.c.drawString(left,self.h-y-s*(.31 if f.startswith('t') else .32),z);left+=n
    def block(self,x,y,w,h,txt,shade=None,border=grey,tc=ink):
        self.rect(x,y,w,h,shade,border,.75)
        for j,t in enumerate(txt):self.txt(x+w/2,y+h/2+14*(j-(len(txt)-1)/2),t,color=tc,maxw=w-6)
    def save(self):
        self.c.showPage();self.c.save()
        with fitz.open(D/(self.name+'.pdf')) as src:
            pg=src[0]
            pg.get_pixmap(matrix=fitz.Matrix(5,5),alpha=False).save(G/(self.name+'.png'))
            pg.get_pixmap(matrix=fitz.Matrix(2,2),alpha=False).save(D/(self.name+'.png'))
def road():
    f=Chart('road',236,10)
    f.block(39,4,346,27,['在什么条件下，绿色智能体已能确定住户要求的有序建议？'],pale,green,green)
    f.line(212,31,212,41);f.line(70,41,354,41)
    paths=[
        [['家庭行动意向','中国 1000 人，德国 2000 人'],['遮蔽、按需读回意向','检查其他回答相同的人'],['漏掉的意向与读回量','核对待机语义和设备']],
        [['个人记录的有效范围','合成语句与修订记录'],['改变触发条件和撤回对象','比较目标、权重和顺序'],['应排除与实际恢复','核对阶段提示和证据']],
        [['行动次序能否确定','96 种配置，4 类目标'],['按两列最大值分组','逐一核对所有回答组合'],['错停状态与核对量','比较每条路径的询问数']]]
    for i,steps in enumerate(paths):
        x=70+142*i
        f.arrow(x,41,x,53)
        for j,txt in enumerate(steps):
            top=54+50*j
            f.block(x-66,top,132,37,txt,light if not j else paper)
            if j<2:f.arrow(x,top+37,x,top+49)
        f.line(x,191,x,201)
    f.line(70,201,354,201);f.arrow(212,201,212,211)
    f.block(39,212,346,22,['分别判断讨论主题、有效资格与有序行动，另核实节能量依据'],pale,green,green)
    f.save()
def model():
    f=Chart('model',192,10)
    for x,w,t in [(3,122,'已知信息'),(153,120,'本次判断'),(302,119,'核查结果')]:
        f.rect(x,3,w,24,green);f.txt(x+w/2,15,t,color=paper)
    rows=[('意向与行动阶段','确认支持对象','讨论主题与引导方式'),
          ('设备、用量及已做事项','适用条件与新增潜力','可评估的行动范围'),
          ('指令、适用期与撤回','限制是否仍生效','已确认、排除或待核实'),
          ('目标、属性与计量参照','补全后次序是否相同','交付清单或继续核实')]
    for i,row in enumerate(rows):
        y=36+i*40
        for j,(x,w) in enumerate([(3,122),(153,120),(302,119)]):
            f.block(x,y,w,30,[row[j]],pale if i==2 else paper,green if i==2 else grey)
        for x in [125,273]:f.arrow(x,y+15,x+27,y+15)
        if i in (1,2):f.arrow(361,y+30,361,y+39,green)
    f.save()
def pipeline():
    f=Chart('pipeline',217,9.8)
    f.txt(117,10,'原型处理',color=green);f.txt(324,10,'研究记录与对照',color=green)
    f.line(4,20,231,20,green);f.line(229,20,420,20,green)
    labels=[('解析本次任务，读取账户内资料','改变本轮、任务与画像目标'),('按目标写入反馈，读取有效限制','区分整项撤销与局部修订'),('按设备和已做事项生成可行动作','交叉核对已做、限制和设备'),('估算各项属性，给出有序建议','构造最大补全，核对次序'),('截取当前清单，按阶段引导','比较引导文字与清单内容')]
    for j,(a,b) in enumerate(labels):
        y=29+39*j
        f.block(5,y,213,28,[a],paper)
        f.block(243,y,176,28,[b],pale,green,green)
        f.arrow(218,y+14,242,y+14,grey,.8,[3,2])
        if j!=4:f.arrow(111,y+28,111,y+38)
    f.save()

def validity():
    d=[0,1,2,6,7,8,14,21]
    f=Chart('validity',175,10)
    f.txt(2,11,'限制及当前条件','l')
    f.txt(262,11,'写入后日龄（天）')
    f.line(104,21,419,21,dim)
    for j,v in enumerate(d):f.txt(123+j*39.5,31,str(v))
    for i,(a,arr) in enumerate([('来客限制，仍有客',d),('来客限制，已无客',[]),('第 2 至第 6 日',[2,6]),('常设限制',d),('仅限原轮',[]),('上次原因不明',[])]):
        y=49+i*18
        f.txt(1,y,a,'l')
        for j,age in enumerate(d):
            on=age in arr
            f.rect(104+j*39.5,y-8,38,16,green if on else light)
            f.txt(123+j*39.5,y,'1' if on else '0',color=paper if on else dim,b=on)
    f.txt(212,162,'1  表示本次仍排除　　　0  表示本条不再阻止该行动')
    f.save()
def reversal():
    d=load('grid_examples')['outside1']
    f=Chart('reversal',168,10)
    keys=['fridge_temp_setting','unplug_standby']
    goals=['原候选集合','去项，沿用原参照','去项，重算参照']
    for j,s in enumerate(goals):f.txt(123+j*119,11,s)
    f.line(5,23,419,23,grey,.6)
    y=lambda v:137-(v-.75)*485
    for v in [.75,.8,.85,.9,.95]:
        f.txt(31,y(v),'%.2f'%v,'r')
        f.line(39,y(v),413,y(v),grid if v!=.75 else ink,.5)
    for j,k in enumerate(keys):
        sc=[next(a['utility_score'] for a in d[r]['scored'] if a['action_id']==k) for r in ['before','before','after']]
        pts=[(123+i*119,y(v)) for i,v in enumerate(sc)]
        color=green if j else dim
        f.path(pts,color,1.4 if j else 1,[4,2] if not j else None)
        for i,(a,b) in enumerate(pts):
            f.dot(a,b,3, bool(j),color,not j)
            f.txt(a+(-8 if i!=2 else 8),b+(-9 if not j and i!=2 else 10 if i!=2 else 0),'%.4f'%sc[i],'r' if i!=2 else 'l',color,b=True)
    f.dot(109,156,3,False,dim,True);f.txt(120,156,'检查冰箱温度','l',dim)
    f.dot(233,156,3,True,green);f.txt(244,156,'减少待机用电','l',green)
    f.txt(18,11,'综合分')
    f.save()
def witness():
    f=Chart('witness',212,10)
    f.txt(212,11,'已确认三项，按舒适优先排序',color=green,size=10.5)
    f.block(112,25,200,24,['待机  →  冰箱  →  滤网'],pale,green,green)
    f.line(212,49,212,58);f.line(105,58,319,58)
    for i,(top,p,aa,bb,seq,sec) in enumerate([
        ('淋浴不可行','49.74 元　46.283 千克','都不加入','只加入洗衣','待机   冰箱   滤网','待机   洗衣   冰箱'),
        ('淋浴可行','156.30 元　119.304 千克','只加入淋浴','洗衣与淋浴都加入','待机   冰箱   滤网','待机   冰箱   滤网')]):
        x=105+214*i
        f.arrow(x,58,x,67)
        f.rect(x-102,68,204,36,light,grey)
        f.txt(x,78,top,color=ink)
        f.txt(x,94,p,color=dim)
        for j,txt in enumerate([aa,bb]):
            y=115+j*34
            on=i==0 and j==1
            f.rect(x-102,y,204,26,pale if on else paper,green if on else grid,.95 if on else .65)
            f.txt(x-96,y+13,txt,'l',dim,9.3,maxw=79)
            f.line(x-9,y+5,x-9,y+21,grey,.5)
            f.txt(x+46,y+13,seq if j==0 else sec,color=green if on else ink,maxw=105)
    f.line(3,184,421,184,grey,.6)
    f.txt(212,198,'每组下行是该组最大补全。仅洗衣获准时，第二、三项均改变。',color=green)
    f.save()
def standby():
    f=Chart('standby',207,9.9)
    f.txt(3,10,'问卷中尚未关机避免待机的 100 人（中国样本）','l',green,size=10.2)
    x=3.
    for n,t,colr,tc in [(74,'打算近期开始   74',green,paper),(26,'无此打算   26',light,ink)]:
        width=n*4.18
        f.rect(x,24,width,25,colr,green,.5);f.txt(x+width/2,36,t,color=tc);x+=width
    f.txt(3,63,'对同一户输入三种表述，观察待机项的位置（合成试验）','l',green,size=10.2)
    f.line(3,74,421,74,grey,.5)
    for i,(label,x) in enumerate([('合成表述',84),('原名次',203),('当轮',294),('下一轮',378)]):
        f.txt(x,86,label)
    for j,row in enumerate([('平时就会关闭待机电源','第 2','移除','不出现'),('这次别推荐关闭待机电源','第 2','移除','第 2'),('以后都不要推荐关闭待机电源','第 2','移除','不出现')]):
        y=106+j*20
        for k,(x,v) in enumerate(zip((84,203,294,378),row)):
            selected=j==1 and k==3
            f.rect([3,162,254,346][k],y-9,[157,90,90,75][k],18,green if selected else light)
            f.txt(x,y,v,color=paper if selected else ink)
    f.line(3,166,421,166,grey,.6)
    f.txt(3,177,'设备对照（每种登记各 96 份计划）','l',green)
    f.txt(3,195,'电视与灯具两项中只登记电视，生成 0 份待机建议。只登记灯具，生成 96 份。','l')
    f.save()
def visits():
    s=load('anchor_check')['samples']['core-3']
    f=Chart('visits',181,9.8)
    f.rect(4,6,16,9,grey);f.txt(25,10,'全部枚举','l')
    f.rect(89,6,16,9,green);f.txt(110,10,'参照分组','l',green)
    f.txt(420,10,'单位为清单份次，181440 个状态','r',dim)
    left=113;rate=255/1300000
    for i in range(4):
        x=left+400000*rate*i
        f.line(x,38,x,163,grid,.5)
        f.txt(x,29,('%d'%(i*40)+'万') if i else '0')
    for j,(label,k) in enumerate([('逐份查完','full_count'),('发现差异即止','early_full'),('其中可停问的状态','stable_full')]):
        y=58+43*j
        f.txt(99,y,label,'r',ink)
        for i,kk in enumerate([k,k.replace('full','representative')]):
            v=s[kk];color=green if i else grey
            t=y-7+14*i
            f.rect(left,t-5,v*rate,10,color)
            f.txt(left+v*rate+5,t,str(v),'l',color,b=True)
    f.line(3,165,421,165,grey,.6)
    f.txt(212,174,'末组仅含可停问的 17880 个状态，两种方法都须完成各自的核对。',color=dim)
    f.save()
if __name__=='__main__':
    for fn in (road,model,witness,pipeline,standby,validity,reversal,visits):fn()


