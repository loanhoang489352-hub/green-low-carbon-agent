"""Restore the supplied BJTU cover, unsigned forms and end matter in editable Word paragraphs."""
from pathlib import Path

from docx.enum.table import WD_TABLE_ALIGNMENT, WD_CELL_VERTICAL_ALIGNMENT
from docx.enum.text import WD_ALIGN_PARAGRAPH as Align
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from docx.shared import Pt


TITLE = "基于消费者偏好建模的绿色智能体设计与实现"
ENGLISH = "Design and Implementation of a Green Agent Based on Consumer Preference Modeling"
KEYWORDS = "绿色智能体；消费者偏好建模；情境约束；三层记忆；检索增强生成；阶段支持"


def _run(p, text, size, face="宋体", bold=False):
    run = p.add_run(text)
    run.font.name = "Times New Roman"
    run.font.size = Pt(size)
    run.font.bold = bold
    run._r.get_or_add_rPr().rFonts.set(qn("w:eastAsia"), face)
    return run


def _layout(p, before=0, line=20, indent=0, alignment=Align.LEFT, new=False):
    p.alignment = alignment
    fmt = p.paragraph_format
    fmt.space_before = Pt(before)
    fmt.space_after = Pt(0)
    fmt.line_spacing = Pt(line)
    fmt.first_line_indent = Pt(indent)
    fmt.page_break_before = new
    return p


def _field(paragraph):
    # Update via Word after the table of contents has been repaginated.
    for marker in ["begin", "NUMPAGES", "separate", "待更新", "end"]:
        r = _run(paragraph, "", 9)
        if marker == "NUMPAGES":
            elem = OxmlElement("w:instrText")
            elem.set(qn("xml:space"), "preserve")
            elem.text = " NUMPAGES "
        elif marker == "待更新":
            r.text = marker
            continue
        else:
            elem = OxmlElement("w:fldChar")
            elem.set(qn("w:fldCharType"), marker)
            if marker == "begin":
                elem.set(qn("w:dirty"), "true")
        r._r.append(elem)


def _dataset(doc):
    # Five columns and horizontal merges follow the supplied thesis data form.
    rows = [
        [(1,"关键词*"),(1,"密级*"),(1,"中图分类号"),(1,"UDC"),(1,"论文资助")],
        [(1,KEYWORDS),(1,"待确认"),(1,"待填写"),(1,"待填写"),(1,"待填写")],
        [(2,"学位授予单位名称*"),(1,"学位授予单位代码*"),(1,"学位类别*"),(1,"学位级别*")],
        [(2,"北京交通大学"),(1,"10004"),(1,"学术学位"),(1,"硕士")],
        [(2,"论文题名*"),(2,"并列题名"),(1,"论文语种*")],
        [(2,TITLE),(2,ENGLISH),(1,"中文")],
        [(1,"作者姓名*"),(2,"段瑶"),(1,"学号*"),(1,"24120565")],
        [(2,"培养单位名称*"),(1,"培养单位代码*"),(1,"培养单位地址"),(1,"邮编")],
        [(2,"北京交通大学"),(1,"10004"),(1,"北京市海淀区西直门外上园村3号"),(1,"100044")],
        [(2,"学科专业*"),(1,"研究方向*"),(1,"学制*"),(1,"学位授予年*")],
        [(2,"待填写"),(1,"待填写"),(1,"待填写"),(1,"待填写")],
        [(1,"论文提交日期*"),(4,"待确认")],
        [(1,"导师姓名*"),(2,"待填写"),(1,"职称*"),(1,"待填写")],
        [(1,"评阅人"),(2,"答辩委员会主席*"),(2,"答辩委员会成员")],
        [(1,"待填写"),(2,"待填写"),(2,"待填写")],
        [(5,"电子版论文提交格式　文本（ ）　图像（ ）　视频（ ）　音频（ ）　多媒体（ ）　其他（ ）\n推荐格式：application/msword；application/pdf")],
        [(2,"电子版论文出版（发布）者"),(2,"电子版论文出版（发布）地"),(1,"权限声明")],
        [(2,"待填写"),(2,"待填写"),(1,"待确认")],
        [(1,"论文总页数*"),(4,None)],
        [(5,"共33项，其中带*为必填数据，为21项。")],
    ]
    table = doc.add_table(rows=len(rows), cols=5, style="Table Grid")
    table.alignment = WD_TABLE_ALIGNMENT.CENTER
    table.autofit = False
    for column, width in zip(table.columns, [92,72,93,101,67]):
        column.width = Pt(width)
        for cell in column.cells:
            cell.width = Pt(width)
    borders = OxmlElement("w:tblBorders")
    for edge in ("top","bottom","left","right","insideH","insideV"):
        item = OxmlElement("w:" + edge)
        for key, val in (("val","single"), ("sz","4"), ("color","666666")):
            item.set(qn("w:" + key), val)
        borders.append(item)
    table._tbl.tblPr.append(borders)
    for row, spec in zip(table.rows, rows):
        row._tr.get_or_add_trPr().append(OxmlElement("w:cantSplit"))
        index = 0
        for span, val in spec:
            c = row.cells[index]
            if span > 1:
                c = c.merge(row.cells[index + span - 1])
            c.vertical_alignment = WD_CELL_VERTICAL_ALIGNMENT.CENTER
            p = _layout(c.paragraphs[0], line=13)
            p.paragraph_format.space_before = Pt(1.5)
            p.paragraph_format.space_after = Pt(1.5)
            if val is None:
                _field(p)
            else:
                _run(p, val, 9)
            index += span
    _layout(doc.add_paragraph(), line=2)


def apply(doc):
    paragraphs = doc.paragraphs
    anchor = paragraphs[4]
    assert anchor._p.xpath("./w:pPr/w:sectPr"), "unexpected section layout"
    for p in paragraphs[:4]:
        p._p.getparent().remove(p._p)
    section = doc.sections[0]
    for part in [section.header, section.footer]:
        for p in part.paragraphs:
            p.clear()

    def front(text="", size=12, before=0, line=20, indent=0,
              align=Align.CENTER, new=False, face="宋体"):
        p = _layout(anchor.insert_paragraph_before(), before, line, indent, align, new)
        if text:
            _run(p, text, size, face)
        return p

    p = front(line=96)
    p.add_run().add_picture(str(Path(__file__).with_name("bjtu-wordmark.png")),
                            width=Pt(303.5), height=Pt(78.2))
    front("硕士学位论文", 26, 8, 36)
    front(TITLE[:10] + "\n" + TITLE[10:], 22, 52, 32)
    front(ENGLISH.replace("Agent Based", "Agent\nBased"), 16, 23, 23)
    p = front("作者：", 16, 65, 32, 0, Align.LEFT)
    p.paragraph_format.left_indent = Pt(165)
    _run(p, "段瑶", 16, bold=True)
    p = front("导师：", 16, 0, 32, 0, Align.LEFT)
    p.paragraph_format.left_indent = Pt(165)
    front("北京交通大学\n2026 年 12 月", 16, 101, 22)

    front("学位论文版权使用授权书", 16, 0, 30, new=True, face="黑体")
    front("本学位论文作者完全了解北京交通大学有关保留、使用学位论文的规定。特授权北京交通大学可以将学位论文的全部或部分内容编入有关数据库进行检索，提供阅览服务，并采用影印、缩印或扫描等复制手段保存、汇编以供查阅和借阅。同意学校向国家有关部门或机构送交论文的复印件和磁盘。学校可以为存在馆际合作关系的兄弟高校用户提供文献传递服务和交换服务。",
          before=16, indent=24, align=Align.JUSTIFY)
    front("（保密的学位论文在解密后适用本授权说明）", indent=24, align=Align.LEFT)
    for i, text in enumerate(("学位论文作者签名：\t导师签名：", "签字日期：　　年　月　日\t签字日期：　　年　月　日")):
        p = front(text, before=95 if i == 0 else 0, align=Align.LEFT)
        p.paragraph_format.tab_stops.add_tab_stop(Pt(225))

    def heading(title):
        p = _layout(doc.add_paragraph(style="Heading 1"), 18, 28, 0, Align.CENTER, True)
        p.paragraph_format.space_after = Pt(14)
        _run(p, title, 16, "黑体")

    heading("作者简历及攻读硕士学位期间取得的研究成果")
    for line in ["一、作者简历", "二、发表论文", "三、参与科研项目", "四、专利"]:
        _run(_layout(doc.add_paragraph()), line, 12)
        _run(_layout(doc.add_paragraph()), "待作者补充。", 12)
    heading("独创性声明")
    _run(_layout(doc.add_paragraph(), indent=24, alignment=Align.JUSTIFY),
         "本人声明所呈交的学位论文是本人在导师指导下进行的研究工作和取得的研究成果，除了文中特别加以标注和致谢之处外，论文中不包含其他人已经发表或撰写过的研究成果，也不包含为获得北京交通大学或其他教育机构的学位或证书而使用过的材料。与我一同工作的同志对本研究所做的任何贡献均已在论文中作了明确的说明并表示了谢意。", 12)
    p = _layout(doc.add_paragraph(), before=70)
    p.paragraph_format.tab_stops.add_tab_stop(Pt(210))
    _run(p, "学位论文作者签名：\t签字日期：　　年　月　日", 12)
    heading("学位论文数据集")
    _dataset(doc)
