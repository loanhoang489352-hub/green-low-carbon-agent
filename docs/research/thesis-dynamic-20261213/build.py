"""Rebuild the working copy from the unchanged Word baseline and two text patches."""
from pathlib import Path
from PIL import Image,ImageDraw,ImageFont
here=Path(__file__).resolve().parent
root=here.parents[2]
prev=here.parent/'thesis-revised-20261213'
out=root/'output'/here.name
out.mkdir(exist_ok=True)
legacy=(prev/'build.py').read_text(encoding='utf8')
exec(legacy[legacy.index("from pathlib"):legacy.index("import front,figures")])
exec(legacy[legacy.index("def remove(p):"):legacy.index("# Reorder the literature")])
baseline=root/'output'/prev.name/'论文修订稿.docx'
assert hashlib.sha256(baseline.read_bytes()).hexdigest()=='c98690c16ae19e18e827e34c3491d3ec680011437420ce6838c773cd2f471ddf'
d=docx.Document(baseline)
q=d.paragraphs
assert len(q)==982
def chart():
    delta=json.loads((here/'energy/results.json').read_text(encoding='utf8'))['deltas']
    im=Image.new('RGB',(1860,806),'white')
    pen=ImageDraw.Draw(im)
    def label(x,y,t,size=43,c='#192D3D',a='lm'):
        pen.text((x,y),str(t),font=ImageFont.truetype('C:/Windows/Fonts/msyh.ttc',size),fill=c,anchor=a)
    colors=['#1D5075','#B96225']
    for k,txt in enumerate(['更正家庭目标','补充已有洗涤习惯']):
        x=330+640*k
        pen.rectangle((x,30,x+76,72),fill=colors[k])
        label(x+96,47,txt)
    for n in range(0,37,6):
        x=430+35*n
        pen.line((x,123,x,715),'#B2C2CB' if n else '#526779',3)
        label(x,762,n,41,a='mm')
    label(1795,762,'次',40,a='mm')
    for j,s in enumerate(['完整候选集合','前三项有序列表','首项']):
        y=222+j*196
        label(370,y,s,43,a='rm')
        for k,key in enumerate(['01-11','10-11']):
            count=delta[key][j]
            center=y-36+k*72
            if count:pen.rectangle((431,center-27,430+count*35,center+27),fill=colors[k])
            label(452+count*35,center,count,43,c=colors[k])
    im.save(here/'effects.png',dpi=(310,310))
chart()
def family():
    data=json.loads((here/'energy/results.json').read_text(encoding='utf8'))
    case=next(z for z in data['cases'] if (z['people'],z['devices'],z['initial'],z['new'])==(3,1,'money','comfort'))
    im=Image.new('RGB',(1860,1030),'white')
    pen=ImageDraw.Draw(im)
    def word(x,y,t,size=48,c='#163147',bold=False,a='lm'):
        font=ImageFont.truetype('C:/Windows/Fonts/msyh'+('bd' if bold else '')+'.ttc',size)
        pen.text((x,y),t,font=font,fill=c,anchor=a)
    names=dict(water_bathing_shorter='缩短淋浴时间',ac_temp_up_1c='空调设定温度调高一度',
               washer_full_load='合并洗涤',ac_clean_filter='清洗空调滤网',
               fridge_temp_setting='调整冰箱温度',water_heater_off_peak='热水器错峰使用')
    for j,txt in enumerate(['未报告已有习惯','已报告合并洗涤为习惯']):
        x=330+760*j
        pen.rectangle((x,15,x+735,147),fill='#214C68')
        word(x+367,78,txt,49,'white',True,'mm')
    for i,title in enumerate(['省钱优先','舒适优先']):
        y=170+i*425
        pen.rectangle((5,y,305,y+402),fill='#DCE9F1')
        word(155,y+198,title,49,'#163147',True,'mm')
        for j in range(2):
            x=330+760*j
            z=case['conditions'][str(i)+str(j)]
            pen.rectangle((x,y,x+735,y+402),fill='#F1F5F7')
            for k,code in enumerate(z['first3']):
                c='#8B421E' if k==2 else '#19344A'
                yy=y+61+k*95
                word(x+50,yy,str(k+1),45,c,True)
                word(x+130,yy,names[code],48,c)
            pen.line((x+46,y+307,x+690,y+307),'#AFC1CD',3)
            word(x+48,y+354,'完整方案共 '+str(len(z['all']))+' 项',40,'#354F62')
    im.save(here/'family.png',dpi=(310,310))
family()
def cell(c,t):
    p=c.paragraphs[0]
    for r in p.runs:r.text=''
    if p.runs:p.runs[0].text=t
    else:run(p,t,10.5)
for row,words in zip(d.tables[1].rows[1:],[
        ['画像怎样更新','改变兴趣强度、确认与记忆来源','5.7、5.8'],
        ['建议怎样变化','分别核对候选、顺序和阶段支持','5.4—5.6、5.9'],
        ['收益如何界定','核查行动基线、估算与执行自报','5.10、6.2.5']]):
    for c,word in zip(row.cells,words):cell(c,word)
kw='绿色智能体；消费者偏好建模；动态画像；个性化推荐；知行鸿沟；绿色行为收益'
cell(d.tables[-1].cell(1,0),kw)
d.core_properties.keywords=kw
d.core_properties.title='基于消费者偏好建模的绿色智能体设计与实现'
for i in [297,316,343,365,394,395,399]:
    assert q[i].style.name.startswith('Heading')
    q[i].text=re.sub(r'^3\.(\d)',lambda m:'3.'+str(int(m[1])+1),q[i].text)
for i in (607,674):q[i].paragraph_format.page_break_before=False
for t in d.tables[:-1]:
    for c in t.rows[0].cells:c.paragraphs[0].paragraph_format.keep_with_next=True
used=set()
for name in ['method.txt','evidence.txt']:
    st=(here/name).read_text(encoding='utf8')
    for block in re.split(r'(?m)^@',st)[1:]:
        bounds,_,body=block.partition('\n')
        ns=list(map(int,bounds.strip().split(':')))
        anchor=q[ns[0]]
        assert ns[0] not in used
        write(anchor,body)
        if len(ns)>1:
            for i in range(ns[0],ns[1]+1):
                used.add(i)
                remove(q[i])
for t in [
    '[80] 生态环境部, 国家统计局. 2023年电力二氧化碳排放因子[EB/OL]. (2025-12-31)[2026-12-13]. https://www.mee.gov.cn/xxgk2018/xxgk/xxgk01/202512/W020251231726284332528.pdf.',
    '[81] 北京市发展和改革委员会. 北京市居民生活用电电价表[EB/OL]. (2026-07-22)[2026-12-13]. https://fgw.beijing.gov.cn/bmcx/djcx/jzldj/202110/t20211025_2520169.htm.']:
    p=q[813].insert_paragraph_before()
    p._p.insert(0,deepcopy(q[812]._p.pPr))
    run(p,t,10.5)
    p.paragraph_format.keep_together=True
for p in d.paragraphs:
    if p.style.name.lower().startswith('toc'):continue
    last=''
    for node in p._p.xpath('.//w:t'):
        text=node.text or ''
        if last in ('表','（') and re.fullmatch(r'3-[1-8] *',text):
            text=text[:2]+str(int(text[2])+(1 if last=='表' else 3))+text[3:]
        text=re.sub(r'表3-([1-6A])(?![0-9])',lambda m:'表3-'+('1' if m[1]=='A' else str(int(m[1])+1)),text)
        text=re.sub(r'（3-([1-8A-D])）',lambda m:'（3-'+str(int(m[1])+3 if m[1].isdigit() else dict(A=1,B=2,C=3,D=12)[m[1]])+'）',text)
        if node.text!=text:node.text=text
        last=text[-1:]
d.save(out/'论文修订稿.docx')
for file in ['export.ps1','inspect_pdf.py']:
    s=(prev/file).read_text(encoding='utf-8-sig').replace(prev.name,here.name).replace('range(1,80)','range(1,82)')
    (here/file).write_text(s,encoding='utf-8-sig' if file.endswith('ps1') else 'utf8')
print(len(d.paragraphs),len(d.tables),len(d.inline_shapes))
print([p.text for p in d.paragraphs if p.text.startswith(('图3-','表3-','　（3-')) and len(p.text)<44])
