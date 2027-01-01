"""Render mechanism diagram and decision-risk plot from specified equations."""
from PIL import Image,ImageDraw,ImageFont
from pathlib import Path
folder=Path(__file__).resolve().parent
navy='#19384a'; teal='#116860'; brown='#96481d'
def new(h):
    global img,pen
    img=Image.new('RGB',(1800,h),'white')
    pen=ImageDraw.Draw(img)
def label(x,y,text,sz=42,c=navy,b=False,anchor='mm'):
    font=ImageFont.truetype('C:/Windows/Fonts/msyh'+('bd' if b else '')+'.ttc',sz)
    pen.text((x,y),text,font=font,fill=c,anchor=anchor)
def arrow(x,y,x2,c=navy,dashed=False):
    if dashed:
        for t in range(x,x2-22,24):pen.line((t,y,t+12,y),fill=c,width=5)
    else:pen.line((x,y,x2-19,y),fill=c,width=5)
    pen.polygon([(x2-24,y-13),(x2,y),(x2-24,y+13)],fill=c)
new(810)
label(900,52,'同一次未采纳，如何影响下一次决策？',49,navy,True)
for j,(title,a,b) in enumerate([('本轮条件','暂时无法实施','或明确拒绝'),('历史记录','反馈对象与理由','有效期及更正'),('下轮供给','先判断候选资格','再按属性排序'),('消费者反应','实际接触与选择','有机会时的执行')]):
    l=18+j*466
    c=[navy,teal,teal,brown][j]
    pen.rounded_rectangle((l,136,l+360,393),17,fill=['#eff4f6','#eaf4f1','#eaf4f1','#fbf3eb'][j],outline=c,width=3)
    label(l+180,193,title,45,c,True)
    label(l+180,270,a,39);label(l+180,333,b,39)
    if j<3:arrow(l+364,265,l+462,c,j==2)
pen.line((1129,395,1129,462,198,462,198,395),fill=teal,width=4)
pen.rectangle((365,424,961,499),fill='white')
label(661,460,'核对限制解除后是否恢复资格',39,teal,True)
pen.rounded_rectangle((18,536,1776,709),14,fill='#f1f5f6')
label(68,585,'独立选择检验（待开展）',41,brown,True,'lm')
label(68,659,'固定实际可行集合，隐藏系统顺序',39,navy,False,'lm')
arrow(717,659,859,brown,True)
label(895,659,'记录自主选择，再与已冻结的推荐结果比较',39,navy,False,'lm')
label(900,764,'实线箭头表示程序处理方向，虚线箭头表示需要消费者数据的关系。',36)
img.save(folder/'paths.png')
new(935)
label(55,44,'资格错误率（%）',41,navy,True,'lm')
for v in range(0,51,10):
    y=775-v*13
    pen.line((167,y,1697,y),fill='#cbd6db',width=3);label(137,y,str(v),38,navy,False,'rm')
for t in range(0,101,20):
    x=167+t*15.3
    label(x,824,str(t),37)
pen.line((167,125,167,775,1697,775),fill=navy,width=4)
for x in range(167,1697,47):pen.line((x,450,min(1697,x+28),450),fill=brown,width=7)
pen.line((167,775,1697,775-13*500/12),fill=teal,width=9)
for y in range(465,772,24):pen.line((1085,y,1085,y+12),fill=navy,width=3)
pen.ellipse((1071,436,1099,464),fill=navy)
label(210,390,'统一时间规则   25%',40,brown,True,'lm')
label(1020,174,'按解除日期修订   5q / 12',40,teal,True,'lm')
label(1155,528,'交点  (60%, 25%)',39,navy,True,'lm')
label(920,900,'解除日期误录概率 q（%）',41,navy,True)
img.save(folder/'risk.png')
