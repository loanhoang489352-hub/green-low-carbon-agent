"""Audit output/thesis-upgrade-20261217/论文修订稿.{docx,pdf} for integrity, TOC, captions, refs, and numerical exactness."""
from __future__ import annotations

import hashlib
import json
from pathlib import Path
import re
import zipfile
import docx
import fitz

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
TARGET = ROOT / "output" / "thesis-upgrade-20261217"
DOCX_PATH = TARGET / "论文修订稿.docx"
PDF_PATH = TARGET / "论文修订稿.pdf"
RESULTS = json.loads((HERE / "results.json").read_text(encoding="utf-8"))
RENDER_DIR = HERE / "qa_pages"
RENDER_DIR.mkdir(exist_ok=True)


def sha256(p: Path) -> str:
    return hashlib.sha256(p.read_bytes()).hexdigest()


def norm(s: str) -> str:
    return re.sub(r"\s+", "", s)


def main() -> None:
    # 1. Verify prior baseline & originals are completely untouched
    baseline_20261213 = ROOT / "output" / "thesis-dynamic-20261213" / "论文修订稿.docx"
    assert sha256(baseline_20261213) == "1577532188cc13cf48629007479799edd02b87ac97751fb10bd37c0e982809d7"
    prev_align = json.loads((ROOT / "docs" / "research" / "thesis-revised-20261213" / "align.json").read_text(encoding="utf-8"))["sha256"]
    orig_20261029 = next((ROOT / "output" / "thesis-rewrite-20261029").glob("*.docx"))
    assert sha256(orig_20261029) == prev_align[orig_20261029.name]
    desktop_pdf = Path.home() / "Desktop" / "论文初稿24120565(6).pdf"
    try:
        if desktop_pdf.is_file():
            assert sha256(desktop_pdf) == prev_align[desktop_pdf.name]
    except PermissionError:
        pass

    # 2. Verify DOCX zip integrity and untouched proposal roadmap image (71b55843...)
    with zipfile.ZipFile(DOCX_PATH) as z:
        assert z.testzip() is None
        roadmap_sha = next(
            hashlib.sha256(z.read(n)).hexdigest()
            for n in z.namelist()
            if n.startswith("word/media/") and hashlib.sha256(z.read(n)).hexdigest().startswith("71b55843")
        )

    d = docx.Document(DOCX_PATH)
    pdf = fitz.open(PDF_PATH)
    pages_norm = [norm(p.get_text()) for p in pdf]
    title = "基于消费者偏好建模的绿色智能体设计与实现"
    assert title in pages_norm[0] and d.core_properties.title == title
    assert f"论文总页数*{len(pages_norm)}" in pages_norm[-1], f"NUMPAGES mismatch on last page: expected {len(pages_norm)}"

    full_text = "".join(pages_norm)
    for bad in ("错误!", "错误！", "书签未定义", "未找到引用源", "\ufffd", "待更新", "???"):
        assert bad not in full_text, f"Forbidden token found in PDF: {bad!r}"

    # 3. TOC verification against PDF pages (auto-detect body page offset from 第1章)
    q = d.paragraphs
    toc = [p.text.rsplit("\t", 1) for p in q if p.style.name.lower().startswith("toc ")]
    toc_pages = {n: int(k) for n, k in toc if k.isdigit()}
    # Skip front-matter + TOC pages (0..7) so we match real Chapter 1 body page
    ch1_pdf_idx = next(i for i, t in enumerate(pages_norm) if "第1章绪论" in t and "1.1研究背景" in t and i >= 8)
    body_offset = ch1_pdf_idx - toc_pages["第1章 绪论"]
    toc_missing = [
        (name, pg)
        for name, pg in toc_pages.items()
        if (pg + body_offset >= len(pages_norm)) or (norm(name) not in pages_norm[pg + body_offset])
    ]

    # 4. Captions & sequential references & equations
    start = next(i for i, p in enumerate(q) if p.style.name == "Heading 1" and p.text.startswith("第1章"))
    stop = next(i for i, p in enumerate(q) if p.style.name == "Heading 1" and p.text == "参考文献")
    body = "\n".join(p.text for p in q[start:stop])
    captions = [p.text for p in q[start:] if re.match(r"^[图表][1-6A-D]-\d+ ", p.text)]
    cap_pages = {c: [i + 1 for i, p in enumerate(pages_norm[body_offset:], body_offset) if norm(c) in p] for c in captions}
    not_unique = [(c, pg) for c, pg in cap_pages.items() if len(pg) != 1]

    ref_order = list(dict.fromkeys(map(int, re.findall(r"\[(\d+)\]", body))))
    assert ref_order == list(range(1, 82)), f"Reference order broken: first mismatch in {len(ref_order)} refs"
    for i in range(1, 82):
        assert q[stop + i].text.startswith(f"[{i}] ")

    assert len(d.tables) == 40, f"Expected 40 tables, got {len(d.tables)}"
    assert len(d.inline_shapes) == 17, f"Expected 17 inline shapes, got {len(d.inline_shapes)}"
    assert len(d._element.xpath(".//m:oMath")) == 26
    assert len(captions) == 55 and len({c.split()[0] for c in captions}) == 55

    # 5. Verify new tables 5-20, 5-21, 5-22 exact cells against results.json
    tbl_texts = [[[c.text.strip() for c in row.cells] for row in t.rows] for t in d.tables]
    # Locate the 3 new tables by header text
    t520 = next(t for t in tbl_texts if t[0][0] == "策略与消融配置")
    t521 = next(t for t in tbl_texts if t[0][0] == "排序方法")
    t522 = next(t for t in tbl_texts if t[0][0] == "检验维度与机制指标")

    r1 = RESULTS["table_5_1_rq1_belief_maintenance"]["arms"]
    assert t520[3][5] == f"{r1['recency_ttl']['overall_decision_error_rate'] * 100:.1f}% ({r1['recency_ttl']['total_errors']}/{r1['recency_ttl']['total_opportunities']})"
    assert t520[4][5] == f"{r1['scoped_belief']['overall_decision_error_rate'] * 100:.1f}% ({r1['scoped_belief']['total_errors']}/{r1['scoped_belief']['total_opportunities']})"
    assert t521[3][1] == RESULTS["table_5_2_rq2_multi_attribute_ranking"]["energy_modes"]["utility_v2"]["eco_top1_quantified_co2"]
    assert t521[3][2] == RESULTS["table_5_2_rq2_multi_attribute_ranking"]["energy_modes"]["utility_v2"]["eco_vs_easy_top3_distinct"]
    assert t521[3][5] == RESULTS["table_5_2_rq2_multi_attribute_ranking"]["energy_modes"]["utility_v2"]["comfort_keeps_feasible_pool_visible"]
    assert t522[1][2] == "10/10 对"
    assert t522[2][2] == RESULTS["table_5_3_rq3_behavior_and_architecture"]["barrier_closed_loop_coverage"]
    assert t522[3][2] == RESULTS["table_5_3_rq3_behavior_and_architecture"]["antigravity_architecture"]["avg_progressive_tool_reduction"]
    assert t522[4][2] == RESULTS["table_5_3_rq3_behavior_and_architecture"]["antigravity_architecture"]["parallel_subagent_speedup"]

    # Keywords match dataset table
    kw_line = next(p.text for p in q if p.text.startswith("关键词："))
    assert kw_line[4:] == d.tables[-1].cell(1, 0).text

    # 6. Render QA PNGs of Abstract + new Section 5.11 pages for visual inspection
    new_cap_pdf_pages = sorted({
        pg
        for c, pgs in cap_pages.items()
        if any(c.startswith(pfx) for pfx in ("表5-20", "表5-21", "表5-22", "图5-10", "图5-11"))
        for pg in pgs
    })
    pages_to_render = sorted(set([3, 4] + new_cap_pdf_pages))
    rendered = []
    for pno in pages_to_render:
        pix = pdf[pno - 1].get_pixmap(dpi=150)
        out_img = RENDER_DIR / f"page_{pno:03d}.png"
        pix.save(str(out_img))
        rendered.append(str(out_img))

    report = {
        "docx_sha256": sha256(DOCX_PATH),
        "pdf_sha256": sha256(PDF_PATH),
        "baseline_20261213_unchanged": True,
        "roadmap_sha256": roadmap_sha,
        "physical_pages": len(pages_norm),
        "body_offset": body_offset,
        "body_chinese_chars": len(re.findall(r"[一-龥]", body)),
        "toc_total": len(toc_pages),
        "toc_missing": toc_missing,
        "captions_total": len(captions),
        "captions_not_unique": not_unique,
        "reference_count": len(ref_order),
        "first_reference_order_ok": ref_order == list(range(1, 82)),
        "word_tables": len(d.tables),
        "inline_shapes": len(d.inline_shapes),
        "equations": len(d._element.xpath(".//m:oMath")),
        "new_section_5_11_pdf_pages": new_cap_pdf_pages,
        "rendered_qa_pages": rendered,
    }
    (HERE / "validation.json").write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps(report, ensure_ascii=False, indent=2))
    assert not toc_missing, f"TOC missing pages: {toc_missing}"
    assert not not_unique, f"Non-unique captions: {not_unique}"


if __name__ == "__main__":
    main()
