"""Build output/thesis-upgrade-20261217/论文修订稿.docx from verified 2026-12-13 baseline + 2026-12-17 results.json."""
from __future__ import annotations

import hashlib
import json
from pathlib import Path
import re
import docx
from docx.enum.table import WD_CELL_VERTICAL_ALIGNMENT, WD_TABLE_ALIGNMENT
from docx.enum.text import WD_ALIGN_PARAGRAPH as Align
from docx.oxml import OxmlElement as el
from docx.oxml.ns import qn
from docx.shared import Cm, Pt

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
SRC = ROOT / "output" / "thesis-dynamic-20261213" / "论文修订稿.docx"
EXPECTED_SRC_SHA = "1577532188cc13cf48629007479799edd02b87ac97751fb10bd37c0e982809d7"
OUT_DIR = ROOT / "output" / "thesis-upgrade-20261217"
OUT_DIR.mkdir(parents=True, exist_ok=True)
OUT_DOCX = OUT_DIR / "论文修订稿.docx"

RESULTS = json.loads((HERE / "results.json").read_text(encoding="utf-8"))


def sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def run(p, text: str, size: float = 12, bold: bool | None = None, face: str = "宋体"):
    r = p.add_run(text)
    r.font.name = "Times New Roman"
    r.font.size = Pt(size)
    if bold is not None:
        r.bold = bold
    r._r.get_or_add_rPr().get_or_add_rFonts().set(qn("w:eastAsia"), face)
    return r


def clean(p):
    p.paragraph_format.first_line_indent = Pt(0)
    p.paragraph_format.space_after = Pt(0)
    p.paragraph_format.space_before = Pt(0)
    p.paragraph_format.line_spacing = 1.15


def replace_paragraph_text(p, new_text: str, size: float = 12, face: str = "宋体", keep_indent: bool = True):
    """Replace paragraph text while preserving paragraph formatting and Chinese/Latin font rules."""
    for child in list(p._p):
        if child.tag != qn("w:pPr"):
            p._p.remove(child)
    if not keep_indent:
        p.paragraph_format.first_line_indent = Pt(0)
    for frag in re.split(r"((?:\[\d+\])+)", new_text):
        if not frag:
            continue
        is_ref = bool(re.fullmatch(r"(?:\[\d+\])+", frag))
        r = run(p, frag, 9 if is_ref else size, face=face)
        if is_ref:
            r.font.superscript = True


def insert_body_para(anchor, text: str, size: float = 12):
    p = anchor.insert_paragraph_before()
    p.style = "Normal"
    p.alignment = Align.JUSTIFY
    p.paragraph_format.first_line_indent = Pt(24)
    p.paragraph_format.line_spacing = 1.25
    p.paragraph_format.space_before = Pt(0)
    p.paragraph_format.space_after = Pt(0)
    for frag in re.split(r"((?:\[\d+\])+)", text):
        if not frag:
            continue
        is_ref = bool(re.fullmatch(r"(?:\[\d+\])+", frag))
        r = run(p, frag, 9 if is_ref else size)
        if is_ref:
            r.font.superscript = True
    return p


def insert_heading(anchor, level: int, text: str):
    p = anchor.insert_paragraph_before()
    p.style = f"Heading {level}"
    p.alignment = Align.CENTER if level == 1 else Align.LEFT
    p.paragraph_format.keep_with_next = True
    p.add_run(text)
    return p


def insert_caption(anchor, text: str):
    p = anchor.insert_paragraph_before()
    clean(p)
    p.alignment = Align.CENTER
    p.paragraph_format.space_before = Pt(5)
    p.paragraph_format.space_after = Pt(5)
    p.paragraph_format.keep_with_next = text.startswith("表")
    run(p, text, 10.5)
    return p


def insert_figure(anchor, img_path: Path, caption: str, width_cm: float = 15.05):
    p = anchor.insert_paragraph_before()
    clean(p)
    p.alignment = Align.CENTER
    p.paragraph_format.keep_with_next = True
    p.paragraph_format.space_before = Pt(6)
    p.add_run().add_picture(str(img_path), width=Cm(width_cm))
    insert_caption(anchor, caption)


def insert_three_line_table(doc, anchor, title: str, widths: list[float], rows: list[list[str]], font_size: float = 9.5):
    assert sum(widths) <= 15.5, f"Table {title} width exceeds 15.5 cm: {sum(widths)}"
    assert all(len(r) == len(widths) for r in rows), f"Column mismatch in {title}"
    insert_caption(anchor, title)
    tbl = doc.add_table(rows=len(rows), cols=len(widths))
    anchor._p.addprevious(tbl._tbl)
    tbl.alignment = WD_TABLE_ALIGNMENT.CENTER
    tbl.autofit = False
    for k, w in enumerate(widths):
        tbl.columns[k].width = Cm(w)
    for j, row in enumerate(tbl.rows):
        trPr = row._tr.get_or_add_trPr()
        trPr.append(el("w:cantSplit"))
        if j == 0:
            trPr.append(el("w:tblHeader"))
        for k, cell in enumerate(row.cells):
            cell.width = Cm(widths[k])
            cell.vertical_alignment = WD_CELL_VERTICAL_ALIGNMENT.CENTER
            borders = el("w:tcBorders")
            for side, sz in [
                ("top", 10 if j == 0 else 0),
                ("bottom", 10 if j == len(rows) - 1 else (6 if j == 0 else 0)),
                ("left", 0),
                ("right", 0),
            ]:
                b = el(f"w:{side}")
                b.set(qn("w:val"), "single" if sz else "nil")
                b.set(qn("w:sz"), str(sz))
                b.set(qn("w:color"), "222222")
                borders.append(b)
            cell._tc.get_or_add_tcPr().append(borders)
            p = cell.paragraphs[0]
            clean(p)
            p.paragraph_format.keep_with_next = (j == 0)
            p.paragraph_format.space_before = Pt(3)
            p.paragraph_format.space_after = Pt(3)
            val = rows[j][k]
            p.alignment = Align.CENTER if (j == 0 or len(val) <= 11) else Align.LEFT
            run(p, val, font_size, bold=(j == 0))
    return tbl


def set_cell_text(cell, text: str, size: float = 10.5):
    p = cell.paragraphs[0]
    for child in list(p._p):
        if child.tag != qn("w:pPr"):
            p._p.remove(child)
    run(p, text, size)


def main() -> None:
    assert SRC.is_file(), f"Missing baseline DOCX: {SRC}"
    actual_sha = sha256(SRC)
    assert actual_sha == EXPECTED_SRC_SHA, f"Baseline SHA mismatch: {actual_sha}"

    d = docx.Document(SRC)
    q = d.paragraphs
    assert len(q) == 1101 and len(d.tables) == 37, f"Unexpected baseline shape: {len(q)} paras, {len(d.tables)} tables"

    # 1. Update Chinese & English Abstracts (preserve original findings + integrate 5.11 verified upgrades)
    replace_paragraph_text(
        q[15],
        "本文将主题关注、明确取舍、可行条件与行动记录分别表示，并进一步在原型中将动态状态投影为四元作用域信念账本（固定事实、长期偏好、条件或限时约束与四维属性权重），以保留语境边界、逐字证据与撤销链。智能体通过领域知识生成备选行动，严格区分可行性过滤与同可行集合内的多属性效用排序，结合分阶段行动脚手架、执行意图卡与可验证自愈编排记录并响应后续反馈。",
    )
    replace_paragraph_text(
        q[16],
        "在20组主题转换中，将新主题的询问由一次增加至三次，所有组的新主题累计分均高于旧主题，但没有一组改变建议列表；明确确认后，20组均将新主题排在首位。在36种家庭条件下，使用规范表达更正行动目标后，前三项有序列表均改变，首项改变24次；记录合并洗涤已成习惯后，36种条件均排除该项。进一步针对前期识别的薄弱环节开展隔离消融：在48组多轮轨迹（60次判错机会）中，四元作用域信念引擎在不增加追问预算的条件下，将强基线7天统一有效期的综合决策错误率由40.0%（24/60）降至0.0%（0/60），并将12句口语偏好改写通过率由6/12提升至12/12（6条反例误写0/6）；在6类典型家庭的同可行集合多属性效用对照中，减碳首项具可比量化二氧化碳与减碳、少折腾前三项分化均由旧规则的0/6升至6/6，舒适目标通过软降权同时保持前三项零热舒适损失与完整可行池可见（6/6），北京公开首档电价校准下前三项零反转（0/3）；五阶段首槽位脚手架将前三项两两分化由0/10升至10/10，6类执行障碍全部形成算法闭环，渐进式技能路由、有界并行子代理、局部依赖重算与验证修复闭环分别实现72.5%工具精简、2.91倍并发加速、71.4%外部调用节省与5/5故障自愈。本文进一步用家庭淋浴情境计算节水、费用和电力排放差额，并区分计划估算、自报执行与可核实收益。",
    )
    replace_paragraph_text(
        q[17],
        "研究发现，个人资料持续更新能否产生个性化行动支持，取决于系统能否区分关注、约束作用域与属性取舍，能否在同可行集合内平衡多属性效用并把阶段支持送达有限展示位置，以及能否依据原有习惯确定收益基线。隔离合成试验验证了动态信念维护、多属性效用排序与行动闭环等程序机制及其边界，真实消费者的独立选择、长期采纳与实测减排仍需另行开展真人实验检验。",
    )
    replace_paragraph_text(
        q[21],
        "The agent distinguishes topical interest, stated priorities, feasibility conditions, and action history, and implements a four-ledger scoped belief store separating factual attributes, standing preferences, scoped temporary or conditional constraints, and multi-attribute weights with verbatim evidence spans and retraction chains. Feasibility gating is separated from multi-attribute utility ranking over the same feasible pool, paired with stage-specific action scaffolds, barrier-closing feedback loops, and verify-and-repair orchestration.",
    )
    replace_paragraph_text(
        q[22],
        "Across 20 ordered topic pairs, raising inquiries about a new topic from one to three increased its score above the earlier topic in every case yet left all lists unchanged, whereas explicit confirmation placed the new topic first in all 20 cases. Across 36 household conditions, normatively stated priority changes altered every ordered top-three list and 24 first choices, while reporting an existing laundry habit removed that option in all 36 conditions. In isolated ablation benchmarks addressing earlier prototype bottlenecks, the scoped belief engine reduced overall decision error from 40.0% (24/60) under a 7-day uniform TTL baseline to 0.0% (0/60) across 48 multi-turn trajectories without increasing clarification budget, and lifted colloquial preference recognition from 6/12 to 12/12 with 0/6 negative-control false writes. Over identical feasible pools across 6 typical households, multi-attribute utility ranking raised quantified carbon top-1 coverage, eco-versus-easy top-3 differentiation, and comfort-preserving full-pool visibility from 0/6 to 6/6 with 0/3 top-3 inversions under Beijing public first-tier tariff calibration. Top-slot stage scaffolds increased five-stage top-3 pairwise differentiation from 0/10 to 10/10 with 6/6 barrier closure, while progressive skill routing, bounded parallel subagents, local dependency recompute, and verify-repair self-healing achieved 72.5% tool reduction, 2.91x concurrency speedup, 71.4% external-call savings, and 5/5 recovery. A household shower scenario further illustrates how baseline habits, equipment, and tariffs govern estimated water, cost, and carbon savings.",
    )
    replace_paragraph_text(
        q[23],
        "The tests verify when dynamic belief maintenance, multi-attribute ranking, and staged action scaffolds alter recommendations and where their boundaries lie. All benchmarks use isolated synthetic conditions and do not establish changes in real consumer adoption or metered savings; closing the real-world knowledge-action gap requires independent human choice and longitudinal field studies.",
    )

    # 2. Update Ch 1 Table 1-2 to align with new Section 5.11
    tbl_1_2 = d.tables[1]
    set_cell_text(tbl_1_2.cell(1, 2), "5.7、5.8、5.11.1")
    set_cell_text(tbl_1_2.cell(2, 2), "5.4—5.6、5.9、5.11.2—5.11.3")
    set_cell_text(tbl_1_2.cell(3, 2), "5.10、5.11.2、6.2.5")

    # 3. Update Ch 3.1 (four-ledger symbol bridge + soft preference vs hard feasibility separation)
    replace_paragraph_text(
        q[318],
        "这是一组分析变量。为在工程实现中避免不同生命周期的信息互相覆盖，原型进一步将上述状态投影为四元作用域信念账本：客观家庭与设备事实账本（对应F）、长期稳定偏好账本（对应持久W与长期拒绝）、条件与限时约束账本（按会话级、限时型、条件型和待澄清作用域管理临时障碍），以及四维属性取舍权重向量（省钱、减碳、舒适、省心，归一化于单纯形）。当仅获知“省钱优先”这类有序目标时，系统映射为明确但可校准的权重先验；只有另行取得独立权衡证据时，才进一步开展个体化权重更新。第4章与第5章分别检验规则基线与多属性效用排序在同可行集合下的表现边界。",
    )
    replace_paragraph_text(
        q[325],
        "增强后的原型将上述修订操作落实为混合提取与作用域门控流程：首先通过确定性口语解析与带逐字原文片段校验的受控语义提取分离事实、偏好与临时条件，拦截假设、疑问、引用、他人、否定与历史回溯六类误写；随后按对象与作用域写入信念账本并维护版本撤销链，使已到期或条件已解除的约束自动退出当前决策，而明确的长期拒绝保持生效直至用户显式撤销。对超出单轮上下文边界的跨期真实变化，后文通过隔离多轮轨迹对照核验其机制边界。",
    )
    replace_paragraph_text(
        q[332],
        "该式统一描述不同路径的可观察位置，并进一步明确可行性筛选G与属性排序R的职责边界。只有客观设备缺失、权限限制、既有习惯或仍处于有效作用域内的明确拒绝，才经由G缩减可行集合Cₜ；消费者在省钱、减碳、舒适与省心之间的偏好取舍原则上进入R，通过多属性效用函数对完整可行集合重排，而非直接删除合法候选。旧版原型曾将“舒适优先”实现为在G中硬删除调温与淋浴类措施；增强版原型改为在R中对热舒适损失施加软降权，同时保留完整可行池可见以支持消费者自主比较。把不同入口的结果合并为一个准确率，会丢失判断差异来源所需的信息。",
    )

    # 4. Update Ch 4.2, 4.4, 4.5
    replace_paragraph_text(
        q[474],
        "两条路径都能影响建议，但一条偏好声明能否进入后续决策取决于口语提取与作用域持久化是否闭环。前期探针发现，仅覆盖规范词表的规则抽取在口语改写下存在漏提风险。为此，增强实现引入确定性口语模式库与受控语义抽取相结合的混合信念提取器，对每条候选信念强制核验其原文证据片段是否逐字出现在当前输入中，并对假设、疑问、引用、他人、否定及历史陈述设置反污染护栏；同时建立独立曝光与选择账本，在每次输出前冻结完整候选集合与展示位序，为后续区分“未进入候选”与“进入后落选”提供可追溯审计记录。",
    )
    replace_paragraph_text(
        q[534],
        "家庭规划器先根据设备提取行动模板，按既有习惯、明确排除项和客观适用条件通过筛选函数G形成可行候选集合。原型同时保留旧版离散规则排序（rule_v1，用于消融对照）与增强版多属性效用排序（utility_v2，默认启用）。在utility_v2中，排序函数R在统一归一化尺度上综合费用节约、二氧化碳减排、热舒适保持与日常操作频次省心度四项属性：省钱、减碳、舒适与省心目标分别对应差异化权重向量；对缺少可比量化依据的候选单独标示而不将缺失值视作零或混入可比排序；对“舒适优先”改为软降权而非硬删，从而在不损失前三项热舒适的前提下保持完整可行集合可见。同样的多属性效用框架也扩展至低碳出行路径排序，结合天气与个人权重在骑行、公交、地铁与自驾之间自适应排序。",
    )
    replace_paragraph_text(
        q[535],
        "式（4-7）和式（4-8）用于分析连续权重与可识别性。增强版规划器在同可行集合内显式计算多属性效用得分并保留各属性分项贡献，既能检验不同目标下排序分化与电价口径敏感性，也能确保排序依据可人工复核。需要指出的是，默认权重仍属基于目标声明的先验配置，尚未从真实消费者的独立选择序列中拟合个体效用参数；要判断效用排序是否更符合消费者真实意愿，仍须结合曝光账本开展独立选择检验。",
    )
    insert_body_para(
        q[556],
        "为避免阶段策略在有限展示槽位中被通用建议挤出，增强实现将分阶段行动脚手架前置至首槽位并细化为五类互异功能：无意向阶段聚焦个人账单与生活关联说明，意向阶段呈现费用、舒适与减碳多属性利弊对照，准备阶段生成含具体触发时机、微行动与应急替补的“如果—那么”执行意图卡，行动阶段将原有偏离需求的“分享成果”修正为障碍诊断与降摩擦方案，维持阶段则强化自我效能并预警反弹。当周反馈上报六类执行障碍（舒适不适、家人协调、容易遗忘、临时障碍、设备不支持、本来就在做）时，系统全部形成算法级闭环：分别触发降幅替代、个人独立行动提权、习惯锚点与执行意图提醒、限时作用域记录及可行集剔除，并借助贝塔—伯努利后验按近期完成率弹性调节任务难度与失足恢复幅度。在多轮工具编排层面，系统引入渐进式技能路由、有界只读并行子代理、跨城行程局部依赖重算与“验证—修复”自愈闭环，在保持账户隔离与低延迟的前提下防止违规或未核验建议直接返回。",
    )

    # 5. Insert New Section 5.11 before old q[792] ("5.11 结果适用范围与误差来源"), and renumber old 5.11 -> 5.12
    # Preserve Word TOC bookmarkStart/bookmarkEnd inside q[792] so Word COM TOC update never deadlocks!
    anchor_5_11 = q[792]
    if q[792].runs:
        q[792].runs[0].text = "5.12 结果适用范围与误差来源"
        for extra_run in q[792].runs[1:]:
            extra_run.text = ""
    else:
        q[792].add_run("5.12 结果适用范围与误差来源")

    # Build Section 5.11 dynamically from results.json
    r1 = RESULTS["table_5_1_rq1_belief_maintenance"]
    r2 = RESULTS["table_5_2_rq2_multi_attribute_ranking"]
    r3 = RESULTS["table_5_3_rq3_behavior_and_architecture"]

    insert_heading(anchor_5_11, 2, "5.11 增强机制与编排架构的隔离消融检验")
    insert_body_para(
        anchor_5_11,
        "前文5.4至5.10节的基准探针暴露了旧版原型的四项关键瓶颈：统一有效期规则无法同时应对短期条件解除与长期明确拒绝、口语偏好改写存在漏提、减碳与少折腾目标同序且舒适优先依赖硬删除候选、行动阶段建议在有限槽位中错配且缺少障碍算法闭环。本节围绕增强后的四元作用域信念引擎、多属性效用排序、分阶段行动闭环及智能体编排架构开展隔离对照与消融检验。全部实验均在全新临时数据库目录中执行，零外部网络调用、零生产数据读取，属于服务端确定性机制验证。",
    )

    # 5.11.1
    insert_heading(anchor_5_11, 3, "5.11.1 相同历史与追问预算下的动态信念维护消融")
    insert_body_para(
        anchor_5_11,
        "围绕动态偏好与作用域约束维护（对应研究问题1），构造4类情境族各12组独立多轮轨迹（共48组轨迹、60次判错机会）：①定期临时障碍到期恢复（7天期障碍，第14天再访）；②情境条件障碍解除（如下雨或家中有客，第2天条件解除即再访，仍在7天统一窗口内）；③明确长期拒绝持久保持（第21天再访）及显式撤销（第22天恢复）；④模糊短拒绝（“算了/不了”等次日再访不应永久固化）。在完全相同的对话历史与最大追问预算下，比较初始画像冻结（A）、全拒绝持久降权（B）、最近值加7天统一有效期强基线（C）、本文四元作用域信念引擎（D）及其三项组件消融，结果见表5-20与图5-10。",
    )

    arm_labels = [
        ("frozen_initial", "A. 初始画像冻结"),
        ("global_decay_reject", "B. 全拒绝持久降权"),
        ("recency_ttl", "C. 7天统一TTL（强基线）"),
        ("scoped_belief", "D. 四元作用域信念（本文）"),
        ("ablation_no_scope", "D消融1：去除作用域区分"),
        ("ablation_no_retraction", "D消融2：去除撤销链"),
        ("ablation_no_clarification", "D消融3：去除模糊澄清"),
    ]
    rows_5_20 = [
        ["策略与消融配置", "恢复后误排", "长期误重推", "撤销陈旧", "模糊固化", "综合错误率", "追问", "复用率"]
    ]
    for key, label in arm_labels:
        arm = r1["arms"][key]
        err_pct = f"{arm['overall_decision_error_rate'] * 100:.1f}% ({arm['total_errors']}/{arm['total_opportunities']})"
        rows_5_20.append([
            label,
            arm["wrong_exclusion_after_recovery"].split()[0],
            arm["wrong_repush_under_standing"].split()[0],
            arm["stale_after_retraction"].split()[0],
            arm["ambiguous_over_persisted"].split()[0],
            err_pct,
            str(arm["clarifications_used"]),
            f"{arm['avg_memory_reuse_ratio']:.2f}",
        ])
    insert_three_line_table(
        d,
        anchor_5_11,
        "表5-20 相同历史与追问预算下七组信念维护策略的决策错误对照",
        [3.8, 1.55, 1.55, 1.4, 1.4, 2.55, 1.15, 1.3],
        rows_5_20,
        font_size=8.8,
    )
    insert_figure(
        anchor_5_11,
        HERE / "figures" / "fig5_10_rq1_ablation.png",
        "图5-10 不同信念维护策略及消融配置的四类决策错误与综合错误率对照",
    )
    insert_body_para(
        anchor_5_11,
        f"表5-20与图5-10表明，强基线C（7天统一有效期）在两类高频情境中存在结构性权衡困境：当情境条件在第2天即已解除时，统一窗口仍错误排除可行方案（12/24，50.0%）；而当用户明确长期拒绝在第21天再访时，窗口过期又导致全部误重推（12/12，100.0%），综合错误率达40.0%（24/60）。本文四元作用域信念引擎D在保持相同12次追问预算下，将四类错误同时降至0/60（0.0%）。三项消融验证了各组件的不可替代性：去除作用域区分后恢复后误排反弹至24/24（综合错误率40.0%），去除撤销链后撤销陈旧错误反弹至12/12（20.0%），去除模糊澄清后模糊固化错误反弹至12/12（20.0%）。在口语泛化与反污染核验中，前期冻结的12句口语偏好改写通过率由旧版6/12（50.0%）提升至{r1['colloquial_probe_pass']}（100.0%），6条反例（假设、疑问、引用、他人、否定与历史陈述）的误写次数为{r1['negative_control_false_writes']}。",
    )

    # 5.11.2
    insert_heading(anchor_5_11, 3, "5.11.2 同可行集合下的多属性效用排序与跨场景迁移")
    insert_body_para(
        anchor_5_11,
        "围绕偏好取舍与候选可见性（对应研究问题2），选取北京、上海、广州与成都6种典型家庭配置（1至5人，覆盖有无燃气及洗碗机组合）乘以4种明确目标（省钱、减碳、舒适、少折腾），在完全相同的可行候选池上比较旧规则rule_v1、等权基线equal_weight与本文多属性效用排序utility_v2，结果见表5-21。",
    )
    em = r2["energy_modes"]
    rows_5_21 = [
        ["排序方法", "减碳首项量化CO₂", "减碳与少折腾分化", "省钱与减碳分化", "舒适零热损失", "舒适保留可行池可见"],
        [
            "旧规则 rule_v1",
            em["rule_v1"]["eco_top1_quantified_co2"],
            em["rule_v1"]["eco_vs_easy_top3_distinct"],
            em["rule_v1"]["money_vs_eco_top3_distinct"],
            em["rule_v1"]["comfort_top3_zero_thermal_loss"] + "（硬删）",
            em["rule_v1"]["comfort_keeps_feasible_pool_visible"],
        ],
        [
            "等权基线 equal_weight",
            em["equal_weight"]["eco_top1_quantified_co2"],
            em["equal_weight"]["eco_vs_easy_top3_distinct"],
            em["equal_weight"]["money_vs_eco_top3_distinct"],
            em["equal_weight"]["comfort_top3_zero_thermal_loss"],
            em["equal_weight"]["comfort_keeps_feasible_pool_visible"],
        ],
        [
            "多属性效用 utility_v2（本文）",
            em["utility_v2"]["eco_top1_quantified_co2"],
            em["utility_v2"]["eco_vs_easy_top3_distinct"],
            em["utility_v2"]["money_vs_eco_top3_distinct"],
            em["utility_v2"]["comfort_top3_zero_thermal_loss"] + "（软降权）",
            em["utility_v2"]["comfort_keeps_feasible_pool_visible"],
        ],
    ]
    insert_three_line_table(
        d,
        anchor_5_11,
        "表5-21 同可行集合下三种排序方法在六类家庭中的表现对照",
        [3.6, 2.2, 2.3, 2.2, 2.4, 2.3],
        rows_5_21,
        font_size=9.0,
    )
    tp = r2["travel_persona_top1"]
    insert_body_para(
        anchor_5_11,
        f"表5-21显示，旧规则rule_v1在减碳目标下首项均缺少可比二氧化碳量化值且与少折腾完全同序（均为0/6），在舒适目标下虽保持前三项零热舒适损失，但以硬删除可行候选为代价（可行池可见0/6）；等权基线保留了完整可行池，却无法响应不同目标间的权重取舍（舒适零热损失0/6、目标间分化0/6）。本文多属性效用排序utility_v2在减碳首项可比量化、减碳与少折腾前三项分化、舒适零热损失以及保留完整可行池可见四项关键指标上全部达到6/6；在省钱与减碳对比中，由于节电同时带来费效与减排正相关，2/6类含燃气热水器等高碳密度差异家庭出现前三项分化，其余4/6类在合理范围内保持主项一致。进一步将北京3户样本由旧本地电价（0.5469元/千瓦时）切换为北京市公开居民阶梯首档电价（0.4883元/千瓦时），前三项排序反转次数为{r2['beijing_tariff_top3_inversions']}，说明多属性排序对合理电价口径校准具备稳定性。在低碳出行跨场景迁移验证中，面对完全相同的4条候选路径，系统随偏好与天气组合自适应调整首位推荐：晴天减碳优先推荐{tp['eco_sunny']}、雨天舒适优先推荐{tp['comfort_rainy']}、晴天省钱优先推荐{tp['money_sunny']}、快捷省心优先推荐{tp['easy_fast']}。",
    )

    # 5.11.3
    insert_heading(anchor_5_11, 3, "5.11.3 分阶段行动闭环与智能体编排效能检验")
    insert_body_para(
        anchor_5_11,
        "围绕阶段支持送达与执行障碍闭环（对应研究问题3），以及复杂多轮任务下的工程编排效能，对升级前后的固定三槽位输出、六类障碍反馈、技能加载、并行子代理、局部依赖重算与验证修复机制进行对照实测，结果见表5-22与图5-11。",
    )
    arch = r3["antigravity_architecture"]
    rows_5_22 = [
        ["检验维度与机制指标", "升级前基线", "升级后实测", "机制说明与边界"],
        [
            "五阶段前三项两两分化（固定3槽位）",
            r3["stage_top1_pairwise_diff"]["generic_first"] + " 对",
            r3["stage_top1_pairwise_diff"]["stage_scaffold_first"] + " 对",
            f"实现{r3['distinct_stage_functions']}互异阶段功能，行动阶段修正为排障降摩擦，准备阶段生成If-Then执行意图卡",
        ],
        [
            "六类执行障碍算法级闭环覆盖",
            "2/6",
            r3["barrier_closed_loop_coverage"],
            "舒适不适触发降幅、家人反对触发个人独立行动提权、遗忘触发习惯锚点、临时障碍写入限时作用域",
        ],
        [
            "渐进式技能加载工具精简率（8类查询）",
            "0.0%（全量）",
            arch["avg_progressive_tool_reduction"],
            "单域请求仅暴露2至3个相关工具，复合跨城或跨领域查询自动按并集加载",
        ],
        [
            "有界只读并行子代理加速比（3并发）",
            "1.00x（串行）",
            arch["parallel_subagent_speedup"],
            "单任务超时或异常隔离，不阻塞同批其余子领域信息检索与规划",
        ],
        [
            "跨城行程局部依赖重算外部调用",
            "7/7（全量）",
            arch["local_recompute_external_calls"].replace("saved ", "节省"),
            "修改第2天天气约束时保留已选酒店及第1、3天路段，仅重查受影响第2天2段路径",
        ],
        [
            "验证—修复（Verify→Repair）自愈通过率",
            "0/5",
            arch["verify_repair_self_healing_rate"],
            "5次故障注入均拦截违规模式并触发受控重规划或补查修复，无纯文案敷衍",
        ],
    ]
    insert_three_line_table(
        d,
        anchor_5_11,
        "表5-22 分阶段行动闭环与智能体编排机制的升级前后对照",
        [4.1, 2.0, 2.2, 6.7],
        rows_5_22,
        font_size=8.8,
    )
    insert_figure(
        anchor_5_11,
        HERE / "figures" / "fig5_11_rq2_rq3_summary.png",
        "图5-11 多属性效用排序对照与分层行动闭环及智能体编排机制实测汇总",
    )
    insert_body_para(
        anchor_5_11,
        "综合表5-20至表5-22可见，增强架构在动态信念维护、同可行集合多属性排序、阶段脚手架送达及复杂任务编排四个环节均消除了旧版原型的结构性瓶颈。需要严格区分的是，本节全部指标刻画的是系统在受控合成轨迹与隔离代码复现中的决策一致性和工程鲁棒性，不能直接外推为真实消费者的采纳率、习惯维持率或电表实测减排量；相关行为效应仍须依托本研究已内置的独立曝光与选择账本开展经伦理审查的真人实验加以检验。",
    )

    # 6. Update Chapter 6 conclusions, contributions, and honest limitations
    replace_paragraph_text(
        q[801],
        "可核对的作用域与解除日信息使系统能够区别记录年龄相同但当前状态不同的行动。5.11.1节的隔离消融进一步表明，相较于7天统一有效期强基线（综合错误率40.0%，在短期条件解除时误排50.0%且在长期拒绝过期后误重推100.0%），四元作用域信念引擎在同等追问预算下将四类决策错误同时降至0/60，并结合逐字证据校验将12句口语偏好改写通过率提升至12/12（反例误写0/6）。同时须承认，若现实交互中用户未提供解除线索或记录存在误报，系统的决策精度仍受限于输入信息质量，因此保留核对入口与显式撤销链同样必要。",
    )
    replace_paragraph_text(
        q[805],
        "通用推荐中，增加询问次数提高了累计分，却没有把任何一组的首项从原类别切换到另一类别；明确确认带来的变化则进入了推荐。家庭节能的36组对照显示，规范表达的目标更正全部进入新会话，改变了36份前三项列表和24个首位，而周行动反馈主要决定哪些措施仍有资格作为新增行动。5.11.2节的同可行集合效用对照进一步证明，将舒适优先由硬删改为软降权并引入可比量化二氧化碳与持续频次省心度后，多属性效用排序使6类典型家庭的减碳首项量化覆盖、减碳与少折腾分化及舒适完整可行池可见均达到6/6，在北京公开首档电价校准下实现0/3前三项反转，并可迁移至低碳出行跨场景排序。",
    )
    replace_paragraph_text(
        q[807],
        "在旧版原型中，五份阶段提示只有三类完整建议列表，取前三个位置时差异完全消失，且行动阶段“分享成果”偏离了排除执行障碍的需要。5.11.3节表明，将五类互异的阶段行动脚手架前置至首槽位，并为准备阶段补足“如果—那么”执行意图卡、为行动阶段修正排障降摩擦方案后，五阶段前三项两两分化由0/10提升至10/10，6类执行障碍全部形成算法级闭环。第三项命题在输出送达与反馈闭环层面得到了程序机制支持；至于支持方式是否被消费者理解并促成持续行动，仍须独立真人取证。",
    )
    replace_paragraph_text(
        q[831],
        "第一，构建面向绿色消费连续决策的四元作用域动态信念模型，将客观实施条件、长期稳定偏好、条件或限时约束与四维属性取舍清晰分离，并引入逐字原文证据校验与显式撤销链。既有研究多关注单轮偏好抽取或统一时间衰减[57][58][59]，本文通过隔离消融证明，在同等追问预算下区分作用域与撤销语义能够同时消除短期误排与长期误重推，并避免反例陈述污染长期画像。",
    )
    replace_paragraph_text(
        q[832],
        "第二，建立可行性过滤与同可行集合多属性效用排序相分离的个性化决策与检验框架，并延伸至分阶段行动脚手架与可验证智能体编排。通过将舒适偏好由硬删转为软降权、单独标示缺失量化项、前置五类互异阶段脚手架并形成六类执行障碍算法闭环，系统在家庭节能与低碳出行场景中兼顾了目标分化、可行池可见性与多轮鲁棒性，同时借助独立曝光与选择账本支持追溯“未入候选”与“排序落选”两类不同成因。",
    )
    replace_paragraph_text(
        q[833],
        "第三，将行动推荐与相对于个人原有行为的收益核算衔接起来。家庭事实限定可用的计量方法，原有习惯限定可主张的新增潜力，实际执行决定何时可以开始估算已发生的变化。论文给出可复算的条件情景，并完成公开电价口径敏感性核验与误差来源分析。该贡献属于面向决策的可核查评价设计，真实行为采纳与电表净减排的因果归属仍待后续实证检验。",
    )
    replace_paragraph_text(
        q[839],
        "虽然5.11节已通过混合提取器将前期冻结的12句口语偏好改写通过率提升至12/12（反例误写0/6），并通过多属性效用排序解决了减碳与少折腾同序及舒适硬删问题，但上述测试集规模仍有限且来源于研究团队整理的诊断语料。后续评估应由未参与规则设计的人员独立提供自然表达，严格隔离开发与测试语料，进一步检验隐含多对象冲突、跨地域方言及语义模型波动下的稳健性；对多属性权重也应从目标先验进一步推进至基于独立选择序列的个体化学习。",
    )

    # Save updated DOCX
    d.save(OUT_DOCX)
    print(
        json.dumps(
            {
                "output_docx": str(OUT_DOCX),
                "paragraphs": len(d.paragraphs),
                "tables": len(d.tables),
                "inline_shapes": len(d.inline_shapes),
                "equations": len(d._element.xpath(".//m:oMath")),
                "sha256": sha256(OUT_DOCX),
            },
            ensure_ascii=False,
            indent=2,
        )
    )


if __name__ == "__main__":
    main()
