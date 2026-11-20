"""Editable vector diagrams with a matching 300 dpi print preview.

All scientific labels are drawn as SVG text, paths and geometry. Pillow is
used only to render an equivalent preview from the same drawing commands.
"""
from pathlib import Path
from html import escape
from math import atan2, cos, sin, pi
from PIL import Image, ImageDraw, ImageFont
import json

ROOT = Path(__file__).resolve().parent
OUT = ROOT / 'assets'
OUT.mkdir(parents=True, exist_ok=True)
NAVY = '#193E53'
GREEN = '#226958'
COPPER = '#A96B3D'
INK = '#253D47'
MUTED = '#5F747D'
LINE = '#81969E'
PALE = '#EDF4F2'
BLUE = '#EDF2F6'
SAND = '#F8F1E9'
BORDER = '#BDCDCf'
WHITE = '#FFFFFF'
FONT = 'C:/Windows/Fonts/msyh.ttc'
BOLD = 'C:/Windows/Fonts/msyhbd.ttc'
SCALE = 1.5  # 1200 px → 1800 px ≈ 301 dpi at 15.2 cm


class Figure:
    def __init__(self, name, h):
        self.name, self.w, self.h = name, 1200, h
        self.parts = [f'<svg xmlns="http://www.w3.org/2000/svg" width="15.2cm" height="{15.2*h/1200:.4f}cm" viewBox="0 0 1200 {h}">',
                      '<rect width="1200" height="100%" fill="white"/>']
        self.im = Image.new('RGB', (1800, round(h*SCALE)), WHITE)
        self.d = ImageDraw.Draw(self.im)
        self.labels, self.connections = [], []

    def rect(self, x, y, w, h, fill=WHITE, stroke=BORDER, r=10, width=1.6, dash=False):
        self.parts.append(f'<rect x="{x}" y="{y}" width="{w}" height="{h}" rx="{r}" fill="{fill}" stroke="{stroke}" stroke-width="{width}"' + (' stroke-dasharray="7 6"' if dash else '') + '/>')
        box = tuple(round(v*SCALE) for v in (x,y,x+w,y+h))
        self.d.rounded_rectangle(box, radius=round(r*SCALE), fill=fill, outline=stroke, width=round(width*SCALE))

    def line(self, pts, color=LINE, width=2, arrow=True, dash=False):
        points = ' '.join(f'{x},{y}' for x,y in pts)
        self.parts.append(f'<polyline points="{points}" fill="none" stroke="{color}" stroke-width="{width}" stroke-linejoin="round"' + (' stroke-dasharray="7 6"' if dash else '') + '/>')
        pp = [(round(x*SCALE),round(y*SCALE)) for x,y in pts]
        if dash:
            for (x1,y1),(x2,y2) in zip(pp, pp[1:]):
                length=((x2-x1)**2+(y2-y1)**2)**.5
                for a in range(0,round(length),round(13*SCALE)):
                    b=min(a+7*SCALE,length)
                    self.d.line([(x1+(x2-x1)*a/length,y1+(y2-y1)*a/length),(x1+(x2-x1)*b/length,y1+(y2-y1)*b/length)],fill=color,width=round(width*SCALE))
        else:
            self.d.line(pp, fill=color, width=round(width*SCALE), joint='curve')
        if arrow:
            x,y=pts[-1]; px,py=pts[-2]; a=atan2(y-py,x-px)
            poly=[(x,y),(x-11*cos(a)+4.5*sin(a),y-11*sin(a)-4.5*cos(a)),(x-11*cos(a)-4.5*sin(a),y-11*sin(a)+4.5*cos(a))]
            self.parts.append('<polygon points="'+' '.join(f'{u:.2f},{v:.2f}' for u,v in poly)+f'" fill="{color}"/>')
            self.d.polygon([(round(u*SCALE),round(v*SCALE)) for u,v in poly],fill=color)
        self.connections.append({'points':pts, 'directional':arrow, 'dashed':dash})

    def text(self, x, y, txt, size=26, color=INK, bold=False, anchor='middle', line=1.45):
        self.labels.append({'text':txt,'size':size,'x':x,'y':y})
        font=ImageFont.truetype(BOLD if bold else FONT, round(size*SCALE))
        lines=txt.split('\n')
        for k,t in enumerate(lines):
            yy=y+(k-(len(lines)-1)/2)*size*line
            self.parts.append(f'<text x="{x}" y="{yy}" text-anchor="{anchor}" dominant-baseline="central" font-family="Microsoft YaHei, Noto Sans CJK SC, sans-serif" font-size="{size}" font-weight="{600 if bold else 400}" fill="{color}">{escape(t)}</text>')
            self.d.text((round(x*SCALE),round(yy*SCALE)),t,font=font,fill=color,anchor={'middle':'mm','start':'lm','end':'rm'}[anchor])

    def pill(self,x,y,w,h,txt,color=GREEN,fill=PALE,size=26):
        self.rect(x,y,w,h,fill,color,r=h/2,width=1.6)
        self.text(x+w/2,y+h/2,txt,size,color)

    def title(self,num,title,sub=None):
        self.rect(35,28,46,46,NAVY,NAVY,r=4)
        self.text(58,51,num,26,WHITE,True)
        self.text(99,51,title,31,NAVY,True,'start')
        if sub: self.text(99,91,sub,24,MUTED,False,'start')

    def db(self,x,y,w,h,title,sub,fill=BLUE,color=NAVY):
        ry=13
        self.parts.append(f'<path d="M {x} {y+ry} C {x} {y-ry/3} {x+w} {y-ry/3} {x+w} {y+ry} L {x+w} {y+h-ry} C {x+w} {y+h+ry/3} {x} {y+h+ry/3} {x} {y+h-ry} Z" fill="{fill}" stroke="{color}" stroke-width="1.7"/>')
        self.d.rounded_rectangle(tuple(round(v*SCALE) for v in (x,y,x+w,y+h)),radius=round(ry*SCALE),fill=fill,outline=color,width=3)
        self.parts.append(f'<path d="M {x} {y+ry} C {x} {y+ry*2.3} {x+w} {y+ry*2.3} {x+w} {y+ry}" fill="none" stroke="{color}" stroke-width="1.2"/>')
        self.d.arc(tuple(round(v*SCALE) for v in (x,y-3,x+w,y+30)),0,180,fill=color,width=2)
        self.text(x+w/2,y+h*.55,title,27,color,True)
        self.text(x+w/2,y+h*.85,sub,24,MUTED)

    def save(self):
        (OUT/f'{self.name}.svg').write_text('\n'.join(self.parts+['</svg>']),encoding='utf-8')
        self.im.save(OUT/f'{self.name}.png',dpi=(300,300))
        preview=self.im.copy();preview.thumbnail((900,1200));preview.save(OUT/f'{self.name}-size-preview.png')
        return {'name':self.name,'svg_vector_objects':len(self.parts),'labels':self.labels,'connections':self.connections,'pixels':self.im.size}


def theory():
    f=Figure('theory-mapping',830)
    f.title('01','行为理论到服务策略的设计映射','理论构念约束服务设计；阶段配置不直接代表行为效果')
    f.rect(35,136,1130,216,PALE,PALE,r=14)
    f.text(58,167,'TTM  跨理论阶段模型',28,GREEN,True,'start')
    f.text(1142,167,'识别当前准备程度',25,GREEN,False,'end')
    xs=[61,278,495,712,929]
    for i,(x,t) in enumerate(zip(xs,['无意向','意向','准备','行动','维持'])):
        f.pill(x,203,190,63,t, GREEN,WHITE,28)
        if i<4: f.line([(x+190,234),(xs[i+1]-7,234)],GREEN)
    f.text(156,311,'意识与相关性',25,GREEN)
    f.text(373,311,'动机与利弊',25,GREEN)
    f.text(590,311,'步骤与计划',25,GREEN)
    f.text(807,311,'反馈与困难',25,GREEN)
    f.text(1024,311,'持续与拓展',25,GREEN)

    f.rect(35,388,525,269,BLUE,BLUE,r=14)
    f.text(59,423,'TPB  计划行为理论',28,NAVY,True,'start')
    for x,w,t in [(59,130,'态度'),(203,153,'主观规范'),(370,166,'感知控制')]:
        f.pill(x,461,w,53,t,NAVY,WHITE,25)
    f.line([(296,514),(296,549)],NAVY)
    f.text(296,580,'澄清限制  ·  提供可行选择',27,NAVY,True)
    f.text(296,625,'意向、能力与外部条件分别记录',24,MUTED)

    f.rect(590,388,575,269,SAND,SAND,r=14)
    f.text(615,423,'ELM  详尽可能性模型',28,COPPER,True,'start')
    f.pill(616,461,257,53,'加工动机与能力',COPPER,WHITE,25)
    f.line([(873,487),(919,487)],COPPER)
    f.text(1033,486,'解释需要',26,COPPER,True)
    f.line([(878,514),(878,549)],COPPER)
    f.text(878,580,'展开论据  ·  调整信息负担',27,COPPER,True)
    f.text(878,625,'表达简洁不等同于外围加工路径',24,MUTED)

    f.line([(296,657),(296,696),(600,696),(600,725)],LINE)
    f.line([(878,657),(878,696),(610,696)],LINE,arrow=False)
    f.pill(275,726,650,63,'用户反馈：更正条件、目标与服务状态',NAVY,BLUE,27)
    return f.save()


def knowledge():
    f=Figure('knowledge-pipeline',885)
    f.title('02','从公开资料到可追溯回答','资料维护与查询处理分层，候选排序与来源条件共同保留')
    f.rect(35,137,1130,232,BLUE,BLUE,r=14)
    f.text(58,169,'资料准备',27,NAVY,True,'start')
    # The overlapping sheets represent documents, not additional processing.
    for dx,dy in [(12,-12),(6,-6),(0,0)]: f.rect(60+dx,213+dy,205,107,WHITE,BORDER,r=3)
    f.text(162,249,'多源公开资料',27,NAVY,True)
    f.text(162,288,'政策 · 基础 · 指南',24,MUTED)
    f.line([(279,266),(332,266)],NAVY)
    f.rect(332,205,262,120,WHITE,BORDER,r=7)
    f.text(463,242,'正文与元数据治理',27,NAVY,True)
    f.text(463,286,'来源 · 时间 · 状态',25,MUTED)
    f.line([(594,266),(648,266)],NAVY)
    f.rect(648,205,224,120,WHITE,BORDER,r=7)
    f.text(760,243,'标题继承与切块',27,NAVY,True)
    f.text(760,286,'文档标识与哈希',25,MUTED)
    f.line([(872,266),(927,266)],NAVY)
    f.db(927,205,209,120,'双路索引','向量 / 词项',WHITE,NAVY)

    f.rect(35,404,1130,350,PALE,PALE,r=14)
    f.text(58,438,'查询时检索',27,GREEN,True,'start')
    f.pill(58,538,159,68,'用户查询',NAVY,WHITE,27)
    f.rect(276,488,250,76,WHITE,GREEN,r=7)
    f.text(401,513,'语义检索',27,GREEN,True)
    f.text(401,546,'预训练编码 / Chroma',24,MUTED)
    f.rect(276,616,250,76,WHITE,GREEN,r=7)
    f.text(401,642,'词项检索',27,GREEN,True)
    f.text(401,674,'BM25',25,MUTED)
    f.line([(217,572),(247,572),(247,526),(276,526)],GREEN)
    f.line([(247,572),(247,654),(276,654)],GREEN)
    f.line([(1031,325),(1031,385),(400,385),(400,488)],NAVY,dash=True)
    f.line([(1031,385),(555,385),(555,654),(526,654)],NAVY,dash=True)
    f.line([(526,526),(569,526),(569,572),(615,572)],GREEN)
    f.line([(526,654),(569,654),(569,572)],GREEN,arrow=False)
    f.rect(615,517,232,111,WHITE,GREEN,r=8)
    f.text(731,550,'固定权重融合',28,GREEN,True)
    f.text(731,594,'语义 0.6 / 词项 0.4',24,MUTED)
    f.line([(847,572),(901,572)],GREEN)
    f.rect(901,506,236,133,WHITE,COPPER,r=8,dash=True)
    f.text(1019,539,'可选重排序',28,COPPER,True)
    f.text(1019,578,'失败时保留原序',25,MUTED)
    f.text(1019,612,'BGE cross-encoder',24,MUTED)
    f.line([(1019,639),(1019,716),(732,716),(732,781)],GREEN)
    f.rect(340,782,784,66,BLUE,NAVY,r=8)
    f.text(732,815,'生成上下文与回答：证据片段 + 来源 + 适用条件',27,NAVY,True)
    return f.save()


def memory():
    f=Figure('memory-profile',900)
    f.title('03','三层记忆与主画像的协同组织','会话状态、当前任务和确认事实分别管理，按范围选择上下文')
    f.rect(35,145,1130,385,BLUE,BLUE,r=14)
    f.text(58,179,'记忆通道',28,NAVY,True,'start')
    f.pill(61,268,172,75,'当前输入',NAVY,WHITE,28)
    f.text(148,375,'账户 / 会话',24,MUTED)
    for y,title,sub in [(221,'短期记忆','会话消息 · SQLite'),(321,'工作记忆','任务状态 · JSON快照'),(421,'长期记忆','持久偏好 · 语义召回')]:
        f.db(337,y,354,90,title,sub,WHITE,NAVY)
    f.line([(233,305),(285,305),(285,260),(337,260)],NAVY)
    f.line([(514,311),(514,321)],NAVY)
    f.line([(514,411),(514,421)],NAVY)
    f.text(716,311,'按条件整合',24,MUTED,False,'start')
    # Each recall arrow terminates at a separate edge port of the selector.
    for y in [260,360,460]: f.line([(691,y),(861,y)],NAVY)
    f.rect(861,221,271,277,WHITE,NAVY,r=10)
    f.text(996,265,'级联召回与选择',28,NAVY,True)
    f.text(996,331,'账户 / 会话 / 任务\n相关性与有效状态',26,INK)
    f.text(996,427,'预算与省略标记',26,INK)

    f.rect(35,571,1130,203,PALE,PALE,r=14)
    f.text(58,606,'事实通道',28,GREEN,True,'start')
    f.line([(147,343),(147,653),(297,653)],GREEN)
    f.text(164,550,'明确更新',24,GREEN,False,'start')
    f.db(298,635,339,95,'确认事实主画像','SQLite · 来源 / 状态 / 修订',WHITE,GREEN)
    f.line([(637,683),(714,683)],GREEN)
    f.rect(718,635,413,95,WHITE,GREEN,r=8)
    f.text(925,665,'图谱投影与私人 Wiki',27,GREEN,True)
    f.text(925,704,'关联表示 / 异步派生摘要',25,MUTED)
    f.line([(468,730),(468,803),(856,803),(856,833)],GREEN)
    f.text(468,777,'确认事实直接投影',24,GREEN)
    f.line([(1131,683),(1181,683),(1181,534),(1079,534),(1079,498)],GREEN)
    f.rect(620,834,515,52,BLUE,NAVY,r=8)
    f.text(877,860,'ContextPack：范围、证据字段与预算',26,NAVY,True)
    # Selector output uses the margin channel; its arrow does not imply that
    # every special-purpose branch consumes the same context implementation.
    f.line([(1132,360),(1190,360),(1190,860),(1141,860)],NAVY)
    return f.save()


def system():
    f=Figure('system-architecture',925)
    f.title('04','绿色智能体原型的分层架构','身份与任务边界贯穿编排，业务分支调用各自的资料与工具')
    f.rect(35,145,1130,142,BLUE,BLUE,r=14)
    f.rect(59,176,252,78,WHITE,NAVY,r=8)
    f.text(185,203,'Web / HTTP 入口',28,NAVY,True)
    f.text(185,237,'鉴权 · 身份 · 限流',25,MUTED)
    f.line([(311,215),(361,215)],NAVY)
    f.rect(366,176,340,78,WHITE,NAVY,r=8)
    f.text(536,203,'有界聊天任务',28,NAVY,True)
    f.text(536,237,'并发额度 / 进程内状态',25,MUTED)
    f.line([(706,215),(756,215)],NAVY)
    f.rect(761,176,378,78,NAVY,NAVY,r=8)
    f.text(950,203,'GreenAgent 编排',29,WHITE,True)
    f.text(950,237,'任务理解与业务分流',25,WHITE)

    f.line([(950,254),(950,325),(224,325),(224,368)],NAVY)
    f.line([(600,325),(600,368)],NAVY)
    f.line([(950,325),(976,325),(976,368)],NAVY)
    # Branches are visibly separate; the general route does not subsume the
    # deterministic household computation or travel workflow.
    for x,w,title,c,fill,lines in [
        (35,360,'家庭节能',GREEN,PALE,['来源参数与受控公式','程序计算 / GUARD检查','语言模型组织解释']),
        (420,360,'出行服务',NAVY,BLUE,['实时路线与一般行程','地图工具 / 条件澄清','失败回执与路线恢复']),
        (805,360,'一般知识与建议',COPPER,SAND,['ReAct / 可选LangGraph','检索与受控工具','模型生成与状态回写'])]:
        f.rect(x,369,w,230,fill,fill,r=14)
        f.rect(x+21,390,5,40,c,c,r=2)
        f.text(x+44,410,title,29,c,True,'start')
        for y,t in zip([468,516,564],lines): f.text(x+w/2,y,t,26,INK)

    f.rect(35,651,1130,155,WHITE,BORDER,r=12)
    f.text(57,678,'共享资料服务',26,MUTED,True,'start')
    for x,w,title,sub,fill,c in [(57,330,'公共知识','Chroma / BM25',BLUE,NAVY),(408,330,'主画像与三层记忆','SQLite / JSON',PALE,GREEN),(759,383,'私人 Wiki 与图谱','派生摘要 / 关联投影',SAND,COPPER)]:
        f.db(x,702,w,90,title,sub,fill,c)
    for x in [224,600,976]: f.line([(x,651),(x,599)],LINE)
    f.line([(1139,215),(1182,215),(1182,850),(1100,850)],NAVY)
    f.rect(95,815,1005,70,NAVY,NAVY,r=10)
    f.text(598,850,'用户回复与报告：来源、条件、估算说明及真实执行回执',28,WHITE,True)
    f.text(600,907,'实线表示调用或数据传递；可选执行路径不构成全分支效果保证',24,MUTED)
    return f.save()


if __name__=='__main__':
    stats=[theory(),knowledge(),memory(),system()]
    (ROOT/'diagram-objects.json').write_text(json.dumps(stats,ensure_ascii=False,indent=2),encoding='utf-8')
    print(json.dumps([{'name':s['name'],'pixels':s['pixels'],'objects':s['svg_vector_objects'],'texts':len(s['labels'])} for s in stats],ensure_ascii=False))
