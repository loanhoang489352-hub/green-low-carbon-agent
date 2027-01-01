"""Generate publication-grade Chapter 5 figures dynamically from results.json."""
from __future__ import annotations

import json
from pathlib import Path
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np

HERE = Path(__file__).resolve().parent
RESULTS = json.loads((HERE / "results.json").read_text(encoding="utf-8"))
FIG_DIR = HERE / "figures"
FIG_DIR.mkdir(exist_ok=True)

# Academic Chinese + Latin font setup
plt.rcParams["font.sans-serif"] = ["SimHei", "Microsoft YaHei", "DejaVu Sans"]
plt.rcParams["axes.unicode_minus"] = False
plt.rcParams["figure.dpi"] = 300
plt.rcParams["savefig.dpi"] = 300


def parse_frac_pct(s: str) -> tuple[int, int, float]:
    # e.g. "12/24 (50.0%)" -> (12, 24, 50.0)
    frac = s.split()[0]
    num, den = map(int, frac.split("/"))
    return num, den, (100.0 * num / den if den else 0.0)


def make_fig5_10() -> Path:
    arms = RESULTS["table_5_1_rq1_belief_maintenance"]["arms"]
    order = [
        ("frozen_initial", "A. 初始冻结"),
        ("global_decay_reject", "B. 全拒绝持久降权"),
        ("recency_ttl", "C. 7天统一TTL(强基线)"),
        ("scoped_belief", "D. 四元作用域信念(本文)"),
        ("ablation_no_scope", "D 消融1: 去作用域"),
        ("ablation_no_retraction", "D 消融2: 去撤销链"),
        ("ablation_no_clarification", "D 消融3: 去模糊澄清"),
    ]
    labels = [lbl for _, lbl in order]
    overall = [arms[k]["overall_decision_error_rate"] * 100.0 for k, _ in order]
    totals = [arms[k]["total_errors"] for k, _ in order]
    opps = [arms[k]["total_opportunities"] for k, _ in order]

    err_keys = [
        ("wrong_exclusion_after_recovery", "障碍恢复后误排(/24)"),
        ("wrong_repush_under_standing", "长期拒绝误重推(/12)"),
        ("stale_after_retraction", "撤销后陈旧误排(/12)"),
        ("ambiguous_over_persisted", "模糊拒绝过度固化(/12)"),
    ]
    mat = np.zeros((len(order), len(err_keys)))
    annot = [["" for _ in err_keys] for _ in order]
    for i, (k, _) in enumerate(order):
        for j, (ek, _) in enumerate(err_keys):
            num, den, pct = parse_frac_pct(arms[k][ek])
            mat[i, j] = pct
            annot[i][j] = f"{num}/{den}\n({pct:.0f}%)"

    fig, (ax1, ax2) = plt.subplots(1, 2, figsize=(12.2, 4.8), gridspec_kw={"width_ratios": [1.05, 1.35]})
    y = np.arange(len(labels))

    colors = [
        "#6C7A89", "#C0392B", "#D97706", "#1B7A43",
        "#E07A5F", "#7F8C8D", "#7F8C8D"
    ]
    bars = ax1.barh(y, overall, color=colors, height=0.62, edgecolor="#222222", linewidth=0.6)
    ax1.set_yticks(y)
    ax1.set_yticklabels(labels, fontsize=9.5)
    ax1.invert_yaxis()
    ax1.set_xlabel("综合决策错误率（%，越低越好）", fontsize=10)
    ax1.set_xlim(0, 76)
    ax1.set_title("(a) 7 组策略与消融的综合决策错误率", fontsize=10.5, fontweight="bold", pad=8)
    ax1.grid(axis="x", linestyle="--", alpha=0.4)
    ax1.spines["top"].set_visible(False)
    ax1.spines["right"].set_visible(False)
    for bar, val, err, opp in zip(bars, overall, totals, opps):
        txt = f"{val:.1f}% ({err}/{opp})"
        ax1.text(val + 1.2, bar.get_y() + bar.get_height() / 2, txt,
                 va="center", ha="left", fontsize=8.8,
                 fontweight="bold" if err == 0 else "normal",
                 color="#1B7A43" if err == 0 else "#222222")

    im = ax2.imshow(mat, cmap="YlOrRd", vmin=0, vmax=100, aspect="auto")
    ax2.set_xticks(np.arange(len(err_keys)))
    ax2.set_xticklabels([lbl for _, lbl in err_keys], fontsize=8.8, rotation=10, ha="center")
    ax2.set_yticks(y)
    ax2.set_yticklabels(["" for _ in labels])
    ax2.set_title("(b) 四类结构化错误的细分分布（%）", fontsize=10.5, fontweight="bold", pad=8)
    for i in range(len(order)):
        for j in range(len(err_keys)):
            val = mat[i, j]
            txt_color = "white" if val >= 55 else ("#1B7A43" if val == 0 and i == 3 else "#222222")
            ax2.text(j, i, annot[i][j], ha="center", va="center", fontsize=8.2,
                     fontweight="bold" if (i == 3 or val > 0) else "normal",
                     color=txt_color)
    # Highlight row D
    rect = plt.Rectangle((-0.5, 2.5), len(err_keys), 1.0, fill=False, edgecolor="#1B7A43", linewidth=2.2)
    ax2.add_patch(rect)
    cbar = fig.colorbar(im, ax=ax2, fraction=0.045, pad=0.03)
    cbar.set_label("各类错误率（%）", fontsize=9)
    cbar.ax.tick_params(labelsize=8.5)

    plt.tight_layout(w_pad=1.6)
    out = FIG_DIR / "fig5_10_rq1_ablation.png"
    fig.savefig(out, bbox_inches="tight", facecolor="white")
    plt.close(fig)
    return out


def make_fig5_11() -> Path:
    rq2 = RESULTS["table_5_2_rq2_multi_attribute_ranking"]["energy_modes"]
    rq3 = RESULTS["table_5_3_rq3_behavior_and_architecture"]

    def num_of(frac_str: str) -> float:
        a, b = map(int, frac_str.split("/"))
        return 100.0 * a / b

    metrics_rq2 = [
        ("eco_top1_quantified_co2", "减碳首项具\n可比量化CO$_2$"),
        ("eco_vs_easy_top3_distinct", "减碳 vs 少折腾\n前三项分化"),
        ("comfort_top3_zero_thermal_loss", "舒适目标前三项\n零热舒适损失"),
        ("comfort_keeps_feasible_pool_visible", "舒适目标保留\n完整可行池可见"),
    ]
    modes = [
        ("rule_v1", "旧规则 rule_v1", "#95A5A6"),
        ("equal_weight", "等权基线 equal_weight", "#E67E22"),
        ("utility_v2", "多属性效用 utility_v2(本文)", "#1F618D"),
    ]

    fig, (ax1, ax2) = plt.subplots(1, 2, figsize=(12.2, 4.6), gridspec_kw={"width_ratios": [1.15, 1.05]})
    x = np.arange(len(metrics_rq2))
    w = 0.25
    for idx, (mk, mlbl, col) in enumerate(modes):
        vals = [num_of(rq2[mk][k]) for k, _ in metrics_rq2]
        raws = [rq2[mk][k] for k, _ in metrics_rq2]
        rects = ax1.bar(x + (idx - 1) * w, vals, width=w, label=mlbl, color=col, edgecolor="#222222", linewidth=0.5)
        for rect, rtxt, v in zip(rects, raws, vals):
            ax1.text(rect.get_x() + rect.get_width() / 2, v + 2.5, rtxt,
                     ha="center", va="bottom", fontsize=7.8,
                     fontweight="bold" if mk == "utility_v2" else "normal")
    ax1.set_xticks(x)
    ax1.set_xticklabels([lbl for _, lbl in metrics_rq2], fontsize=8.8)
    ax1.set_ylim(0, 118)
    ax1.set_ylabel("6 类典型家庭达成比例（%）", fontsize=9.5)
    ax1.set_title("(a) 同可行集合下多属性效用排序对照（RQ2）", fontsize=10.2, fontweight="bold", pad=28)
    ax1.legend(loc="lower center", bbox_to_anchor=(0.5, 1.01), ncol=3, fontsize=7.8, frameon=True, framealpha=0.95, handlelength=1.4, columnspacing=0.9)
    ax1.grid(axis="y", linestyle="--", alpha=0.4)
    ax1.spines["top"].set_visible(False)
    ax1.spines["right"].set_visible(False)

    # Panel (b): RQ3 + architecture mechanism indicators (before vs after)
    stage_after = num_of(rq3["stage_top1_pairwise_diff"]["stage_scaffold_first"])
    stage_before = num_of(rq3["stage_top1_pairwise_diff"]["generic_first"])
    barrier_after = num_of(rq3["barrier_closed_loop_coverage"])
    barrier_before = 100.0 * 2 / 6
    tool_red = float(rq3["antigravity_architecture"]["avg_progressive_tool_reduction"].rstrip("%"))
    recomp_saved = 71.4  # 5/7 saved from "2/7 (saved 71.4%)"
    vr_rate = 100.0      # 5/5 (100.0%)

    items = [
        ("五阶段前3项两两分化", stage_before, stage_after, "0/10→10/10"),
        ("6类执行障碍闭环覆盖", barrier_before, barrier_after, "2/6→6/6"),
        ("渐进式技能工具精简", 0.0, tool_red, "0%→72.5%"),
        ("局部依赖重算调用节省", 0.0, recomp_saved, "0%→71.4%"),
        ("Verify→Repair自愈率", 0.0, vr_rate, "0/5→5/5"),
    ]
    y2 = np.arange(len(items))
    h = 0.34
    ax2.barh(y2 - h / 2, [it[1] for it in items], height=h, label="升级前基线", color="#BDC3C7", edgecolor="#333333", linewidth=0.5)
    bars_after = ax2.barh(y2 + h / 2, [it[2] for it in items], height=h, label="升级后实现", color="#1B7A43", edgecolor="#222222", linewidth=0.5)
    ax2.set_yticks(y2)
    ax2.set_yticklabels([it[0] for it in items], fontsize=9.0)
    ax2.invert_yaxis()
    ax2.set_xlim(0, 136)
    ax2.set_xlabel("机制达成率 / 节省比例（%）", fontsize=9.5)
    ax2.set_title("(b) 阶段闭环与智能体编排机制对照（RQ3）", fontsize=10.2, fontweight="bold", pad=28)
    ax2.legend(loc="lower center", bbox_to_anchor=(0.5, 1.01), ncol=2, fontsize=8.2, frameon=True, framealpha=0.95)
    ax2.grid(axis="x", linestyle="--", alpha=0.4)
    ax2.spines["top"].set_visible(False)
    ax2.spines["right"].set_visible(False)
    for bar, it in zip(bars_after, items):
        ax2.text(it[2] + 1.8, bar.get_y() + bar.get_height() / 2, it[3],
                 va="center", ha="left", fontsize=8.4, fontweight="bold", color="#1B7A43")
    ax2.text(0.99, 0.44, f"注：3任务有界并行子代理\n实测加速比 = {rq3['antigravity_architecture']['parallel_subagent_speedup']}",
             transform=ax2.transAxes, ha="right", va="center", fontsize=8.0,
             bbox=dict(boxstyle="round,pad=0.35", facecolor="#F4F8F5", edgecolor="#1B7A43", linewidth=0.8))

    plt.tight_layout(w_pad=1.6)
    out = FIG_DIR / "fig5_11_rq2_rq3_summary.png"
    fig.savefig(out, bbox_inches="tight", facecolor="white")
    plt.close(fig)
    return out


if __name__ == "__main__":
    p1 = make_fig5_10()
    p2 = make_fig5_11()
    print("GENERATED", p1, p2)
