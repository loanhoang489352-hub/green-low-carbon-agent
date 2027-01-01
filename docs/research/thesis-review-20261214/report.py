from pathlib import Path
from playwright.sync_api import sync_playwright
import fitz, subprocess, tempfile, json, hashlib, re
from PIL import Image
here=Path(__file__).resolve().parent
root=here.parents[2]
out=root/'output'/'pdf'
out.mkdir(exist_ok=True,parents=True)
dst=out/'动态画像论文_十项评审意见.pdf'
z=json.loads((here/'check.json').read_text(encoding='utf8'))
assert z['reconstruction']['full_match']==144 and z['co2_field_coverage']['environment_covered']==9
assert z['topic_pairs']['fixed_topic_order_match']==20 and z['same_input_ttl_matches']==48
assert sum(z['section_counts']['5.'+str(i)] for i in (1,2,3))==7999
css="""
@page{size:A4;margin:0}*{box-sizing:border-box}
body{font-family:'Microsoft YaHei',sans-serif;margin:0;color:#172f39;background:#e6eeee;font-size:10.7pt;line-height:1.75}
section{position:relative;padding:14mm 18mm 17mm;width:210mm;height:297mm;margin:0 auto;background:white;break-after:page}
section:last-child{break-after:auto}
header,footer{display:flex;align-items:center;justify-content:space-between;letter-spacing:.6px;color:#45666c;font-size:9pt}
header{border-bottom:1px solid #a8bdbf;padding-bottom:3mm}
footer{position:absolute;left:18mm;right:18mm;bottom:10mm;border-top:1px solid #aec4c6;padding-top:2mm}
h1,h2,h3,p{margin:0}
h1{font-size:24pt;line-height:1.32;letter-spacing:1px;margin:6mm 0 3mm}
h2{font-size:20pt;margin:3.5mm 0 2mm;letter-spacing:.4px}
h3{font-size:13.4pt;line-height:1.52;margin:1mm 0;color:#142f3b}
b,em{color:#056b68;font-style:normal}
label{color:#995023;font-size:9.1pt;display:block;margin:0 0 2.5mm;letter-spacing:.2px}
article{border-top:1.6pt solid #116d6c;padding:4mm 0 0;margin-top:3mm;min-height:112mm}
article p{margin-top:2.5mm;text-align:justify}
article p b{margin-right:2.5mm}
article p:last-child{background:#f0f6f6;padding:2.4mm 3.5mm;border-left:3px solid #388984}
a{color:#026568;text-decoration:underline} em{font-size:14pt;margin-right:3mm;font-weight:700}
.big{font-size:12.2pt;line-height:1.72;margin:3mm 0}
.box{background:#123e49;color:#fff;margin:4mm 0;padding:4mm 5mm;font-size:11.4pt}
.box b{color:#95e1cf;font-size:12.6pt}
.kicker{color:#116b69;font-weight:bold;font-size:10pt;margin-top:7mm;letter-spacing:1px}
table{margin:3.5mm 0;border-collapse:collapse;width:100%;font-size:10.3pt}
th{text-align:left;background:#e7f0f1;color:#125553}
td,th{padding:2.1mm 2mm;border-bottom:1px solid #b8cacc;vertical-align:top}
td:first-child,th:first-child{white-space:nowrap;font-weight:bold}
.note{color:#51666a;font-size:9.2pt;margin-top:3mm}
.ending h3,.start h3{margin:5mm 0 1.5mm}
.ending p{margin-bottom:2.5mm}
@media print{body{background:white}section{margin:0}}
"""
pages=[]
def add(inner,cl=''):
    count=len(pages)+1
    pages.append(f'<section class="{cl}"><header><strong>硕士学位论文　/　送审前自查</strong><span>消费者偏好建模　·　绿色智能体</span></header><main>{inner}</main><footer><span>2026.12.14　｜　审阅依据为 118 页修订稿</span><span>{count:02d}　/　07</span></footer></section>')
add("""
<div class="kicker">《基于消费者偏好建模的绿色智能体设计与实现》</div>
<h1>十项最值得优先解决的答辩质疑</h1>
<p class="big">建议大修。全稿最值得追问的是，消费者改变主意以后，系统能否用较少的重复询问，恢复真正适用于这个人的行动选项？</p>
<div class="box"><b>一次足以改变主实验的复核</b><br>把实验指定的人数、设备和当前目标交给同一规划器，用已有习惯删除一项行动，归档中 144 份行动顺序全部可以重建。论文已证明部分更新能传到建议。下一步要证明，动态维护这些信息带来了什么额外价值。</div>
<h3>先处理哪几项</h3>
<table><tr><th>顺序</th><th>要解决的判断</th><th>对应意见</th></tr>
<tr><td>先定贡献</td><td>偏好怎样区别于事实，同等信息下要胜过谁？</td><td>01、02、09</td></tr>
<tr><td>再做主实验</td><td>独立选择能否预测，跨会话更正是否有效？</td><td>03、04、05</td></tr>
<tr><td>检验解释</td><td>遗漏怎样产生，绿色收益如何参与行动选择？</td><td>06、07、08</td></tr>
<tr><td>最后重排</td><td>每个研究问题能否追到一张主表和一段结论？</td><td>10</td></tr></table>
<h3>把三种证据分开</h3>
<p><b>已经验证</b>　给定一部分明确的输入，程序能修订目标、筛选行动，并计算单项情景收益。也有直接陈述未被识别的失败样例。</p>
<p><b>本次复核</b>　对已知结果进行事后重建和配对计数，寻找替代解释。重建沿用同一规划器，不能据此推断历史无用或简化系统可直接替代原系统。</p>
<p><b>仍需检验</b>　能否更准确地表达个人真实取舍、改变实际执行，以及可归因的资源节约量。三项各需要独立证据。</p>
<p class="note">这是针对指定稿件的模拟评审与修订建议。章节页码按论文页脚标示，PDF 文件页序加 8。原题不变，不涉及导师沟通。通过与否取决于完成后的证据及正式评审。</p>
""",'start')
rows=(here/'意见.txt').read_text(encoding='utf8').strip().split('\n')
idx=0
while rows:
    heading=rows.pop(0)
    assert heading.startswith('@')
    inner='<h2>'+heading[1:]+'</h2>'
    for _ in range(2):
        title,loc,issue,action,test=rows[:5]
        rows=rows[5:]
        idx+=1
        assert title.startswith('#')
        inner+=f'<article><h3><em>{idx:02d}</em>{title[1:]}</h3><label>{loc}</label><p><b>追问依据</b>{issue}</p><p><b>怎么改</b>{action}</p><p><b>验收</b>{test}</p></article>'
    add(inner)
assert idx==10
add("""
<h2>建议先完成这一项主实验</h2>
<p class="big">在相同的历史输入与追问预算下，动态画像能否比简单覆盖更少遗漏已恢复可行的行动，同时避免重推仍被拒绝的行动？</p>
<h3>一组能区分策略的输入</h3>
<p>初始目标为省钱。第一户只在本周分开洗涤，第二户长期拒绝合并洗涤，第三户平时已经合并洗涤。三户当天都不宜收到“开始合并洗涤”。下周再问同一句节能建议，只有第一户应恢复候选资格。能否排首位另按同一套候选和属性取舍判定。</p>
<table><tr><th>对照</th><th>每种策略可以得到什么</th><th>用来判断什么</th></tr>
<tr><td>初始画像</td><td>只保留首次资料，收取同一再访请求</td><td>忽略更新的代价</td></tr>
<tr><td>简单更新</td><td>读取同一段历史，按最新明示值和明确到期日处理</td><td>简单办法能做到多少</td></tr>
<tr><td>动态更新</td><td>读取同一段历史，按对象、来源、时间与冲突修订</td><td>新增机制的独立价值</td></tr>
<tr><td>完整重填</td><td>直接取得本轮正确状态，单列填报成本</td><td>信息充分时的输出参照</td></tr></table>
<h3>在看见结果之前写清判据</h3>
<p><b>主指标</b>　已恢复且仍有新增空间的行动中，有多少被错误排除。另报仍受限制或被明确拒绝的行动中，有多少被错误重推。前一指标改善、后一指标恶化时，不能只报平均数。</p>
<p><b>公平比较</b>　预先写定有效状态和未知项。策略不得读取隐藏日历。用相同输入分别跑零追问和相同追问预算。日期误录、否定、代问和无变化都要保留。开发与检验材料按情境分开。</p>
<p><b>承认反例</b>　若简单到期与动态更新仍然并列，论文贡献应转向何时需要补充信息、哪些错误无法靠增加记忆消除。若方案更贴合规则但独立选择没有改善，结论停在决策支持层。</p>
<p class="note">本页是建议新增的比较，不是已完成的人体研究。资料核查截至 2026-12-14。正文定位、归档哈希及事后计数见配套复核结果。第 6 页的同域文献名称可点击打开。</p>
""",'ending')
html='<!doctype html><html lang="zh-CN"><meta charset="UTF-8"><title>动态画像论文 · 十项评审意见</title><style>'+css+'</style><body>'+''.join(pages)+'</body></html>'
(here/'审阅稿.html').write_text(html,encoding='utf8')
with sync_playwright() as p:
    b=p.chromium.launch(executable_path='C:/Program Files (x86)/Microsoft/Edge/Application/msedge.exe',headless=True)
    page=b.new_page()
    page.set_content(html)
    page.emulate_media(media='print')
    space=page.evaluate("Array.from(document.querySelectorAll('section'),s=>Math.floor(s.querySelector('footer').getBoundingClientRect().top-s.querySelector('main').getBoundingClientRect().bottom))")
    print('gaps px',space,flush=True)
    if min(space)<14:
        page.add_style_tag(content='article{min-height:108mm}body{font-size:10.2pt;line-height:1.69}article p{margin-top:2mm}')
        space=page.evaluate("Array.from(document.querySelectorAll('section'),s=>Math.floor(s.querySelector('footer').getBoundingClientRect().top-s.querySelector('main').getBoundingClientRect().bottom))")
    assert min(space)>=12,space
    page.pdf(path=str(dst),print_background=True,prefer_css_page_size=True,display_header_footer=False)
    b.close()
pdf=fitz.open(dst)
assert len(pdf)==7
t=''.join(pg.get_text() for pg in pdf)
assert '144' in t and '静态' in t and '�' not in t
for line in (here/'意见.txt').read_text(encoding='utf8').splitlines():
    if line.startswith('#'):assert line[1:] in re.sub(r'\s','',t),line
assert sum(len(pg.get_links()) for pg in pdf)>=2
pdftoppm=Path.home()/'.cache/codex-runtimes/codex-primary-runtime/dependencies/native/poppler/Library/bin/pdftoppm.exe'
with tempfile.TemporaryDirectory() as tmp:
    subprocess.run([str(pdftoppm),'-r','94','-png',str(dst),str(Path(tmp)/'p')],check=True)
    grid=Image.new('RGB',(4*399,2*563),'#c8cece')
    for i,p in enumerate(sorted(Path(tmp).glob('p-*.png'))):
        im=Image.open(p)
        if i==1:im.save(here/'sample.png')
        im.thumbnail((393,556))
        grid.paste(im,((i%4)*399,(i//4)*563))
    grid.save(here/'proof.png')
(here/'print_check.json').write_text(json.dumps({'pages':len(pdf),'items':idx,'gaps':space,'hash':hashlib.sha256(dst.read_bytes()).hexdigest()},indent=2),encoding='utf8')
print(dst,len(pdf),len(t))
