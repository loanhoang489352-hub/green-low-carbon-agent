from pathlib import Path
from io import BytesIO
import hashlib,json
from pypdf import PdfReader,PdfWriter
from pypdf.generic import ByteStringObject
from reportlab.pdfgen import canvas
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
import pypdfium2 as pdfium
import numpy as np

R=Path(__file__).resolve().parent
source=Path('D:/应用软件/WeChat/xwechat_files/wxid_8r3pbv461qj022_94de/msg/file/2026-11/论文初稿24120565(6).pdf')
out=Path('D:/green-agent/output/pdf/论文初稿24120565(6)_封面修订.pdf')
out.parent.mkdir(parents=True,exist_ok=True)
sha=lambda p:hashlib.sha256(p.read_bytes()).hexdigest()
before_sha=sha(source)
reader=PdfReader(source)
assert len(reader.pages)==116
assert '作者：待填写' in reader.pages[0].extract_text() and '导师：待填写' in reader.pages[0].extract_text()
writer=PdfWriter();writer.clone_document_from_reader(reader)
page=writer.pages[0];stream=page.get_contents()
for index,expected in [(79,b'\x01\x02\x03\x04\x05\x06'),(89,b'\x07\x08\x03\x04\x05\x06')]:
    args,op=stream.operations[index]
    assert op==b'Tj' and args[0].original_bytes==expected
    stream.operations[index]=([ByteStringObject(expected[:3])],op)
page.replace_contents(stream)
buf=BytesIO()
pdfmetrics.registerFont(TTFont('CoverSimSun','C:/Windows/Fonts/simsun.ttc',subfontIndex=0))
c=canvas.Canvas(buf,pagesize=(float(page.mediabox.width),float(page.mediabox.height)))
c.setFont('CoverSimSun',16)
c.drawString(311.95,358.239,'段瑶')
c.drawString(311.95,326.239,'栾静')
c.save();buf.seek(0)
overlay=PdfReader(buf)
page.merge_page(overlay.pages[0])
writer.write(out)
assert sha(source)==before_sha
fixed=PdfReader(out)
assert len(fixed.pages)==116
text=fixed.pages[0].extract_text()
compact=''.join(text.split())
assert '段瑶' in compact and '栾静' in compact and '待填写' not in compact
original_text=reader.pages[0].extract_text().replace('作者：待填写','作者：').replace('导师：待填写','导师：')
assert ''.join(text.replace('段瑶','').replace('栾静','').split())==''.join(original_text.split())
unchanged=[]
for i in range(1,116):
    a,b=reader.pages[i],fixed.pages[i]
    assert a.get_contents().get_data()==b.get_contents().get_data(),i+1
    assert a.extract_text()==b.extract_text(),i+1
    unchanged.append(i+1)
src_doc=pdfium.PdfDocument(str(source));dst_doc=pdfium.PdfDocument(str(out))
old=src_doc[0].render(scale=1.5).to_pil().convert('RGB')
new=dst_doc[0].render(scale=1.5).to_pil().convert('RGB')
new.save(R/'after-cover.png')
diff=np.any(np.asarray(old)!=np.asarray(new),axis=2)
allowed=np.zeros_like(diff)
for rect in [(310,468,362,487),(310,500,362,519)]:
    x0,y0,x1,y1=rect
    allowed[int(y0*1.5):int(y1*1.5)+2,int(x0*1.5):int(x1*1.5)+2]=True
assert not np.any(diff & ~allowed),'Unexpected cover changes outside names'
render_equal=[]
for i in range(1,116):
    a=src_doc[i].render(scale=.5).to_pil().tobytes()
    b=dst_doc[i].render(scale=.5).to_pil().tobytes()
    assert a==b, f'Page {i+1} render differs'
    render_equal.append(i+1)
ys,xs=np.where(diff)
result={'date':'2026-11-09','pages':116,'author':'段瑶','supervisor':'栾静','font':'SimSun 16pt','source_sha256':before_sha,'output_sha256':sha(out),'source_unchanged':True,'original_placeholders_removed':True,'other_page_content_and_text_unchanged':len(unchanged),'other_page_render_unchanged':len(render_equal),'cover_diff_bbox_pixels':[int(xs.min()),int(ys.min()),int(xs.max()+1),int(ys.max()+1)],'only_two_name_regions_changed':True,'output':str(out),'method':'Truncate two original glyph strings after labels; overlay embedded SimSun names at existing baselines; clone entire PDF'}
(R/'verification.json').write_text(json.dumps(result,ensure_ascii=False,indent=2),encoding='utf-8')
print(json.dumps(result,ensure_ascii=False))
