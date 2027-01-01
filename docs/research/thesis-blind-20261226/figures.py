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
    f.block(39,4,346,27,['一次未选或一次纠正，应当怎样改变下一份绿色建议清单？'],pale,green,green)
    f.line(212,31,212,41);f.line(70,41,354,41)
    paths=[
        [['能源合同选择','德国问卷 2401 人'],['按人留出，遮蔽五题','改变配额或交换清单'],['预测误差与选择保留','区分名额分配与个人匹配']],
        [['家庭行动意愿','中国 1000 人，德国 2000 人'],['按已有做法分组','补充供电意向或确认一项'],['覆盖人数与意愿项数','区分信息上限与实际顺序']],
        [['家庭节能原型','限制事件与 96 种合成配置'],['局部撤回，逐项去除','固定参照或目标权重'],['资格误判与名次变化','区分剩余限制与评分变化']]]
    for i,steps in enumerate(paths):
        x=70+142*i
        f.arrow(x,41,x,53)
        for j,txt in enumerate(steps):
            top=54+50*j
            f.block(x-66,top,132,37,txt,light if not j else paper)
            if j<2:f.arrow(x,top+37,x,top+49)
        f.line(x,191,x,201)
    f.line(70,201,354,201);f.arrow(212,201,212,211)
    f.block(39,212,346,22,['比较哪些选择仍然可见、哪些行动仍有资格、哪些变化来自排序'],pale,green,green)
    f.save()
def model():
    f=Chart('model',192,10)
    for x,w,t in [(3,122,'已知信息'),(153,120,'本次判断'),(302,119,'核查结果')]:
        f.rect(x,3,w,24,green);f.txt(x+w/2,15,t,color=paper)
    rows=[('不同方案的已知选择','条件接受概率','留出题预测误差'),
          ('设备、用量及已做事项','现实条件与基线','适用的行动范围'),
          ('指令、适用期与撤回','限制是否仍生效','排除或待核实'),
          ('目标、属性与计量参照','剩余方案如何比较','有序的建议清单')]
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
    labels=[('解析本次任务，读取账户内资料','固定家庭与合成语句'),('按目标写入反馈，读取有效限制','改变条件与撤回标识'),('按设备和已做事项生成可行动作','核对完整行动编号'),('估算各项属性，给出有序建议','固定参照或重算分母'),('截取当前清单，说明可行条件','核对首项、前三项与全表')]
    for j,(a,b) in enumerate(labels):
        y=29+39*j
        f.block(5,y,213,28,[a],paper)
        f.block(243,y,176,28,[b],pale,green,green)
        f.arrow(218,y+14,242,y+14,grey,.8,[3,2])
        if j!=4:f.arrow(111,y+28,111,y+38)
    f.save()

def history():
    d=load('external')['descriptive']['negative_history']
    f=Chart('history',212,10)
    x=lambda n:40+(n-1)*45
    y=lambda v:174-v*3
    f.txt(4,11,'比例（%）','l')
    for j,(u,t) in enumerate([(150,'被排除题中的肯定比例'),(307,'全部肯定题的遗漏份额')]):
        f.line(u-22,11,u-2,11,green if not j else ink,1.2,[4,2] if j else None)
        f.dot(u-12,11,2.5,not j,green if not j else ink,bool(j))
        f.txt(u+4,11,t,'l')
    for k in range(0,51,10):
        f.txt(28,y(k),k,'r');f.line(35,y(k),409,y(k),grid if k else dim,.52 if k else .85)
    for n in range(1,10):
        f.txt(x(n),186,str(n)); f.line(x(n),174,x(n),177)
    for i,key in enumerate(['ratio','lost_share_of_positive']):
        coords=[(x(n),y(100*d[str(n)][key])) for n in range(1,10)]
        f.path(coords,green if not i else ink,1.4,[4,2] if i else None)
        for j,(a,b) in enumerate(coords):
            f.dot(a,b,2.9,not i,green if not i else ink,bool(i))
            if j+1 in [1,3,5,9] and (j<6 or i==0):
                if j==8:f.txt(a-1,b-14,'3.77%',color=green,b=True)
                else:f.txt(a+(6 if i and j in [2,4] else 0),b+11 if not i else b-12,'%.2f%%'%(d[str(j+1)][key]*100),color=green if not i else ink,b=True)
    f.txt(218,204,'已知且全部未选的题数（道）')
    f.save()
def info():
    d=load('external_check')['refit']
    f=Chart('info',169,10)
    x=lambda v:65+(v-.10)*4770
    f.txt(4,10,'已知题数','l')
    for k in range(10,18):
        a=x(k/100);f.line(a,22,a,134,grid,.6)
        f.txt(a,145,'%.2f'%(k/100))
    for m in range(1,6):
        y=10+23*m;v=d[str(m)]['brier']
        f.txt(25,y,str(m)+' 题')
        f.line(x(.1),y,x(v),y,green,1.45); f.dot(x(v),y,3.15,True)
        f.txt(x(v)+9,y,'%.4f'%v,'l',green,b=True)
    f.line(65,134,x(.17),134,ink,.8)
    f.txt(223,161,'Brier 分数（越小越好）')
    f.save()
def allocation():
    d=load('floor')
    f=Chart('allocation',174,10)
    x=lambda v:93+6*(v-50)
    f.txt(5,10,'个人下限','l'); f.txt(206,10,'原选择保留率（%）')
    f.txt(376,10,'零机会人数')
    f.line(2,21,422,21,dim)
    for v in [50,60,70,80,90]:
        f.line(x(v),27,x(v),130,grid,.5)
        f.txt(x(v),141,v)
    for ix in [0,1,2]:
        y=43+36*ix;p=d['profile'+str(ix)];q=d['joint'+str(ix)]
        a=p['coverage']*100;b=q['coverage']*100
        f.txt(26,y,str(ix)+' 项')
        f.line(x(a),y+5,x(b),y-5,dim,.75)
        f.dot(x(a),y+5,3.2,False,dim,True)
        f.dot(x(b),y-5,3.2,True,green)
        f.txt(x(a)-8,y+5,'%.2f'%a,'r',dim)
        f.txt(x(b)+8,y-5,'%.2f'%b,'l',green,b=True)
        f.txt(359,y,str(p['no_access']),color=dim);f.txt(375,y,'/');f.txt(394,y,str(q['no_access']),color=green,b=True)
    f.line(92,130,334,130,dim)
    f.dot(91,163,3,False,dim,True); f.txt(101,163,'仅方案','l')
    f.dot(152,163,3,True,green); f.txt(162,163,'联合模型','l',green)
    f.txt(227,163,'人数按左至右相同次序列出','l',grey)
    f.save()
def matched_lists():
    m=load('matching')
    f=Chart('matched_lists',160,10)
    x=lambda a:218+83*a
    f.txt(2,10,'比较方式','l',maxw=97)
    f.txt(207,10,'原选择保留率差（百分点）')
    f.txt(335,10,'主划分')
    f.txt(393,10,'另30次为正')
    f.line(1,21,423,21,dim)
    f.rect(0,82,424,26,light)
    for v in [-1,-.5,0,.5,1]:
        f.line(x(v),24,x(v),112,grid if v else dim,.52 if v else .92,[2,2] if v else None)
        f.txt(x(v),123,'%g'%v,color=dim)
    for j,(label,key) in enumerate([('本人清单减组内交换','C_minus_T'),('组内交换减仅看次数','T_minus_B'),('本人清单减仅看次数','C_minus_B')]):
        y=36+29*j
        lo=100*m['bootstrap'][key]['q025'];hi=100*m['bootstrap'][key]['q975'];point=100*m['point'][key]
        assert -1.25<lo<point<hi<1.10
        f.txt(2,y,label,'l',ink,maxw=105)
        f.line(x(lo),y,x(hi),y,green,1.3)
        for n in (lo,hi):f.line(x(n),y-3,x(n),y+3,green,1.1)
        f.dot(x(point),y,3.2,True,green)
        f.txt(336,y,'%+.2f'%point,color=green,b=True)
        f.txt(394,y,'%d / 30'%m['split_range'][key]['positive'])
    f.line(114,112,307,112,dim)
    f.dot(39,147,3,True,green)
    f.txt(49,147,'主划分差值','l')
    f.line(119,147,146,147,green,1.3)
    for i in [119,146]:f.line(i,144,i,150,green,1.1)
    f.txt(155,147,'两组分别重抽并重估 4000 次的中间 95% 范围','l')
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
def mentions_plot():
    from mentions import value
    f=Chart('mentions',235,9.5)
    data=load('mentions')
    for loc,center,offset,width,maximum,yticks,xticks,yrng,label in (
            ('CN',107,29,169,84,[170,172,174,176],[0,16,33,65,84],(169.5,176.5),'中国样本'),
            ('DE',320,242,169,352,[416,424,432,440,448],[0,100,235,352],(414,451),'德国样本')):
        spec=data[loc]['frontiers']
        y0=170
        x=lambda a:offset+width*a/maximum
        y=lambda a:y0-(a-yrng[0])*136/(yrng[1]-yrng[0])
        f.txt(center,11,label,color=ink,size=10.5)
        f.txt(offset-20,26,'覆盖人数','l',dim,9)
        main=data[loc]['results']['HCS']
        b=main['extra']
        for k in yticks:
            f.line(x(0),y(k),x(maximum),y(k),grid,.45)
            f.txt(x(0)-5,y(k),k,'r',dim,size=9.5)
        f.line(x(0),y(yrng[1]),x(0),y0,grey,.75)
        f.line(x(0),y0,x(maximum),y0,grey,.75)
        f.line(x(b),y0,x(b),y(yrng[1]),grey,.65,[1,2])
        for k in xticks:
            f.line(x(k),y0,x(k),y0+3,grey,.6)
            f.txt(x(k),y0+10,k,b=k==b,color=ink)
        for typ,color,dash in [('X',dim,[4,2]),('Z',green,None)]:
            seq=[(x(j),y(float(value(spec[typ],j)))) for j in range(maximum+1)]
            f.stroke(color,1.3,dash)
            p=f.c.beginPath();p.moveTo(seq[0][0],f.h-seq[0][1])
            for u,v in seq[1:]:p.lineTo(u,f.h-v)
            f.c.drawPath(p,stroke=1,fill=0)
            f.dot(x(b),seq[b][1],1.3 if loc=='DE' and typ=='X' else 2.45,False,color,typ=='X')
        f.dot(x(b),y(main['confirm']),1.7 if loc=='DE' else 2.4,True,ink)
        f.txt(x(b)+(8 if loc=='CN' else -5),y(main['confirm'])-(0 if loc=='CN' else 6),main['confirm'],'l' if loc=='CN' else 'r',ink,9.5,True)
        f.txt(center,197,'可增加的第二项名额（个）',size=9.5)
    f.line(9,221,27,221,dim,1.3,[4,2]);f.dot(18,221,2.5,False,dim,True)
    f.txt(32,221,'仅据现有做法的上限','l',size=9.5)
    f.line(148,221,166,221,green,1.3);f.dot(157,221,2.5,False,green)
    f.txt(171,221,'另知供电意愿的上限','l',size=9.5)
    f.dot(291,221,2.5,True,ink)
    f.txt(299,221,'按问卷顺序确认后给一项','l',size=9.5)
    f.save()
if __name__=='__main__':
    for fn in (road,model,pipeline,history,info,allocation,matched_lists,validity,reversal,mentions_plot):fn()
    print('figures',len(list(G.glob('*.png'))))


