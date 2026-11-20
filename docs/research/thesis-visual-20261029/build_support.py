from pathlib import Path
from zipfile import ZipFile
import json,re,hashlib,shutil
from reportlab.graphics.shapes import Drawing,String,Line,Rect,Circle,PolyLine
from reportlab.graphics import renderPDF,renderSVG
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
ROOT=Path(__file__).resolve().parent
PROJECT=Path('D:/green-agent');OLD=ROOT.parent/'thesis-rewrite-20261029'
OUT=ROOT/'candidate';ASSETS=OUT/'assets';ASSETS.mkdir(parents=True,exist_ok=True)
def sha(b):return hashlib.sha256(b).hexdigest()
for name in ['theory-mapping','knowledge-pipeline','memory-profile','system-architecture']:
 for ext in ['png','svg']:shutil.copy2(ROOT/'assets'/f'{name}.{ext}',ASSETS/f'{name}.{ext}')
shutil.copy2(PROJECT/'output/thesis-rewrite-20261029/assets/research-route-proposal.png',ASSETS/'research-route-proposal.png')
for p in (ROOT/'showcase').glob('*.png'):shutil.copy2(p,ASSETS/p.name)
pdfmetrics.registerFont(TTFont('CJK','C:/Windows/Fonts/msyh.ttc',subfontIndex=0))
from reportlab.lib.colors import HexColor,Color
GREEN=HexColor('#226958');NAVY=HexColor('#193e53');COPPER=HexColor('#a96b3d');GRAY=HexColor('#657982');GRID=HexColor('#dce5e8')
def text(d,x,y,t,size=9,color=NAVY,anchor='start'):
 d.add(String(x,y,t,fontName='CJK',fontSize=size,fillColor=color,textAnchor=anchor))
def save(d,name):
 renderPDF.drawToFile(d,str(ASSETS/(name+'.pdf')))
 renderSVG.drawToFile(d,str(ASSETS/(name+'.svg')))
 svg=ASSETS/(name+'.svg');svg.write_text(svg.read_text(encoding='utf-8').replace('font-family="CJK"','font-family="Microsoft YaHei"'),encoding='utf-8',newline='')
d=Drawing(432,292)
text(d,8,273,'本轮八组工程检查',12)
text(d,424,273,'186 通过 / 1 失败',10,anchor='end')
labels=['上下文资料包','工具运行','画像证据','画像领域与学习','阶段策略与提示','RAG重排组件','RAG证据接口','家庭节能守卫']
counts=[19,55,26,35,3,12,2,34];fails=[0,0,0,0,1,0,0,0]
x0=116;scale=4.5;y0=238
for n in range(0,61,10):
 x=x0+n*scale;d.add(Line(x,41,x,253,strokeColor=GRID,strokeWidth=.5));text(d,x,26,str(n),8,GRAY,'middle')
for i,(label,count,fail) in enumerate(zip(labels,counts,fails)):
 y=y0-i*27;text(d,106,y-3,label,8.8,anchor='end')
 d.add(Rect(x0,y-7,count*scale,14,fillColor=GREEN,strokeColor=None))
 if fail:d.add(Rect(x0+count*scale,y-7,fail*scale,14,fillColor=COPPER,strokeColor=None))
 text(d,x0+(count+fail)*scale+5,y-3,str(count+fail),9)
d.add(Rect(118,6,8,8,fillColor=GREEN,strokeColor=None));text(d,131,6,'通过',8)
d.add(Rect(172,6,8,8,fillColor=COPPER,strokeColor=None));text(d,185,6,'失败',8)
text(d,416,6,'横轴：检查项数',8,GRAY,'end');save(d,'experiment-status')
d=Drawing(432,250);text(d,10,230,'重复主题输入下的兴趣证据累积',12)
x0=58;y0=40;w=300;h=163
for j in range(6):
 y=y0+j*h/5;d.add(Line(x0,y,x0+w,y,strokeColor=GRID,strokeWidth=.5));text(d,x0-9,y-3,f'{j/5:.1f}',8,GRAY,'end')
points=[(x0+28,y0+.3*h),(x0+150,y0+.6*h),(x0+272,y0+.9*h)]
d.add(PolyLine([v for xy in points for v in xy],strokeColor=GREEN,strokeWidth=1.8))
for i,(x,y) in enumerate(points,1):
 d.add(Circle(x,y,3.8,fillColor=GREEN,strokeColor=HexColor('#ffffff'),strokeWidth=1));text(d,x,y+12,f'{.3*i:.1f}',10,GREEN,'middle');text(d,x,23,f'第{i}次输入',9,NAVY,'middle')
text(d,10,213,'兴趣分数',8,GRAY);text(d,420,7,'合成主题重复；每次观察同一账户',8,GRAY,'end');save(d,'interest-evidence')

# Extract short continuous ranges; source and exact bytes are retained separately.
specs=[
 ('A.1','证据字段的完整选择','src/agent/context_pack.py',137,154,'资料压缩以事实及其来源、状态为整体候选，未知、跳过和估计字段具有显式优先序。片段是候选构建部分，后续预算投影见正文4.2节。'),
 ('A.2','账户与任务范围门控','src/agent/context_pack.py',117,124,'不同来源在进入上下文前进行显式范围检查；未带身份的字符串仍需由调用方使用受账户隔离的读取接口。这一函数片段不能替代HTTP鉴权。'),
 ('A.3','有界执行与软超时','src/agent/tool_runtime.py',32,53,'槽位通过非阻塞方式申请，实际Future结束才释放。超时停止等待并报告操作可能仍在进行，不强制终止Python线程，也不自动重试。'),
 ('A.4','单轮模型与工具预算','src/agent/tool_runtime.py',88,105,'剩余时间、模型调用和工具次数分别检查。预算限制新调用准入，不能取消已经启动的SDK请求。'),
 ('A.5','有界兴趣分数的原子累加','src/user_profile/learning_store.py',25,34,'复合主键按账户和兴趣隔离，UPSERT在数据库内累计并截断到零至一，同时增加观察次数。它保存证据分数，不维护Beta分布参数。'),
 ('A.6','家庭规划缺项与城市守卫','src/agent/energy/planner.py',511,529,'设备缺失、家庭人数缺失或非空城市未匹配政策表时返回受阻方案。城市为空不会触发本段的城市条件。该片段之前还有输入类型及有限数值检查，不能将此段视为全部守卫。')]
chunks=['# 附录A 核心代码摘录\n\n本附录选取与论文方法直接相关的连续源码片段，便于对照第3—5章理解实现。摘录来自本轮编制时的工作区快照，不等同于第5章187项检查当时的全部源码版本，也不自动代表线上发布版本。各片段保持原始缩进和语句；省略的前后逻辑通过来源行号定位。完整文件与摘录SHA256另存随稿来源记录。']
manifest=[];snippets=ROOT/'code';snippets.mkdir(exist_ok=True)
for i,(sec,title,file,start,end,explain) in enumerate(specs,1):
 p=PROJECT/file;snapshot=ROOT/'source-snapshots'/file;snapshot.parent.mkdir(parents=True,exist_ok=True)
 if not snapshot.exists():snapshot.write_bytes(p.read_bytes())
 b=snapshot.read_bytes();lines=b.decode('utf-8-sig').splitlines(keepends=True);excerpt=''.join(lines[start-1:end]);name=f'A-{i}.py';(snippets/name).write_text(excerpt,encoding='utf-8',newline='')
 manifest.append({'id':f'A-{i}','frozen_date':'2026-10-30','source':file,'start_line':start,'end_line':end,'file_sha256':sha(b),'excerpt_sha256':sha(excerpt.encode('utf-8')),'lines':end-start+1,'excerpt_file':name,'excerpt':excerpt})
 chunks.append(f'## {sec} {title}\n\n{explain}\n\n来源：`{file}`，第{start}—{end}行。\n\n代码A-{i} {title}\n\n```python\n{excerpt.rstrip()}\n```')
(ROOT/'code-excerpts.json').write_text(json.dumps(manifest,ensure_ascii=False,indent=2),encoding='utf-8')
(ROOT/'appendix-a.md').write_text('\n\n'.join(chunks),encoding='utf-8',newline='')
print(json.dumps({'code_excerpts':len(manifest),'code_lines':sum(x['lines'] for x in manifest),'chart_files':['experiment-status','interest-evidence']},ensure_ascii=False))
