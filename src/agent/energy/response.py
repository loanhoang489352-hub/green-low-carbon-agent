"""Short, evidence-preserving chat summaries; full plans remain in the report."""
from __future__ import annotations

import os
import math

from .variants import quantified_fields


def explanation_enabled() -> bool:
    """Personalized model reasoning is enabled unless explicitly disabled."""
    return os.getenv("ENERGY_LLM_EXPLANATION", "true").strip().lower() in {
        "1", "true", "yes", "on",
    }


def explanation_timeout_seconds() -> float:
    """One provider attempt with a bounded transport timeout."""
    try:
        value = float(os.getenv("ENERGY_LLM_TIMEOUT_SECONDS", "18"))
    except (TypeError, ValueError):
        value = 18
    return max(5.0, min(30.0, value))


def explanation_call_options(client) -> dict:
    """Budget a short final answer without spending all tokens on hidden reasoning.

    DeepSeek and MiniMax-M3 support disabling thinking for this single request.
    Keep the selected model, credentials and conversation defaults unchanged.
    Always-thinking models need a separate output allowance, still one attempt
    with the same transport timeout. The explanation prompt remains 2–3 sentences.
    """
    options = {'max_tokens': 500, 'temperature': 0.2,
               'timeout': explanation_timeout_seconds(), 'max_retries': 0}
    provider = type(client).__name__
    model = str(getattr(client, 'model', '') or '').lower()
    if provider == 'DeepSeekClient' or (provider == 'MiniMaxClient' and model == 'minimax-m3'):
        options['thinking'] = {'type': 'disabled'}
    elif provider == 'MiniMaxClient' and model.startswith('minimax-m'):
        options['max_tokens'] = 2000
        if model == 'minimax-m3.1-flash-preview':
            options['reasoning_effort'] = 'low'
    return options


def action_estimate(action) -> str:
    details = getattr(action, 'estimate_details', None) or {}
    money = format_estimate_range(details.get('saving_cny_range'))
    carbon = format_estimate_range(details.get('carbon_kg_range'))
    water = format_estimate_range(details.get('water_m3_range'))
    if money or carbon or water:
        parts = []
        if money:
            parts.append(f"省 ¥{money}")
        if carbon:
            parts.append(f"减排 {carbon} kgCO₂")
        if water and not carbon:
            parts.append(f"节水 {water} m³")
        return "年度情景估算：" + "、".join(parts)
    known = quantified_fields(action.to_dict())
    parts = []
    if 'estimated_saving_cny' in known:
        parts.append(f"约 ¥{action.estimated_saving_cny:g}")
    if 'estimated_saving_co2_kg' in known:
        parts.append(f"减排约 {action.estimated_saving_co2_kg:g} kgCO₂")
    if not parts:
        return "收益待估算"
    label = "年度估算" if action.estimate_kind == "calculated" else "年度参考"
    return f"{label}" + "、".join(parts)


def format_estimate_range(value, decimals=1) -> str:
    """Present a finite interval; missing data never displays as zero."""
    if not isinstance(value, dict):
        return ''
    low, high = value.get('low'), value.get('high')
    if any(isinstance(v, bool) or not isinstance(v, (int, float)) or not math.isfinite(v) for v in (low, high)):
        return ''
    if not 0 <= low <= high:
        return ''
    def number(v):
        return f'{v:.{decimals}f}'.rstrip('0').rstrip('.') if decimals else f'{v:.0f}'
    return number(low) if low == high else f'{number(low)}～{number(high)}'


def chat_summary(profile, plan, *, historical=False, explanation="", saved=True,
                 profile_saved=True, has_new_hints=False, draft=False, stage="") -> list[str]:
    """Show at most three priorities, never invent a missing amount or total."""
    focus = {"comfort": "保持舒适", "money": "省钱", "easy": "少折腾",
             "environment": "减碳"}.get(profile.priority, "容易开始")
    devices = "、".join(profile.appliances[:4])
    if len(profile.appliances) > 4:
        devices += "等设备"
    if draft:
        stage_cue = {
            "无意向": "先看最省心的切入点，零压力了解收益与舒适度。",
            "意向": "先把最影响取舍的 1 个低摩擦动作放前面，方便决定是否尝试。",
            "准备": "已挑出今天就能顺手试 1 次的微步，确认后即可生成完整交互式报告。",
            "行动": "延续你已在做的节奏，优先保留低摩擦动作；如有不便可直接说。",
            "维持": "保留自主节奏，可按需微调重点或尝试进阶项。",
        }.get(str(stage or "").strip(), "")
        lines = [f"**家庭节能草稿 · {focus}优先**", f"按{profile.family_size}人家庭和{devices}筛选。"]
        if stage_cue:
            lines.append(stage_cue)
        if plan.actions:
            first = plan.actions[0]
            lines.extend(["", f"**先试一件事 · {first.title}**",
                          f"{first.when_to_do}，{first.description}" if first.when_to_do else first.description,
                          action_estimate(first) + "。"])
            if explanation:
                short = " ".join(explanation.split())
                lines.append("选择依据 · " + (short[:277] + "…" if len(short) > 280 else short))
            elif first.fit_reason:
                lines.append(first.fit_reason)
            if len(plan.actions) > 1:
                lines.append("也可改选" + "、".join(a.title for a in plan.actions[1:3]) + "。")
            lines.append("单项年度参考尚未实测，不合计，也不代表保证收益。")
        if historical:
            lines.append("有历史记录，请核对人数、设备和账单。")
        if has_new_hints and not profile_saved:
            lines.append("本次补充仅用于建议，尚未保存到长期画像。")
        if not saved:
            lines.append("当前方案仅供预览，尚未保存。")
        return lines
    lines = [f"**家庭节能建议 · {focus}优先**",
             f"按已记录的{profile.family_size}人家庭、{devices}安排，先做以下 {min(3, len(plan.actions))} 项：", ""]
    from .estimation import household_electricity_scenario
    baseline = household_electricity_scenario(profile)
    if baseline:
        emission = format_estimate_range(baseline.get('emission_kg_range'))
        target = format_estimate_range(baseline.get('saving_target_kg_range'))
        lines[1:1] = [f"按月电费和登记电价粗估，用电排放约 **{emission} kgCO₂/月**；"
                      f"若将用电降低5%～10%，对应减排约 **{target} kgCO₂/月**。这是目标情景，未计作实际减排。"]
        lines[2:2] = ["碳排分段口径：月电费÷登记电价范围→用电量；用电量×地区电力因子→排放；排放×5%～10%→目标情景。缺少设备分项用电量和燃气用量，暂不编造分项碳排。"]
    for index, action in enumerate(plan.actions[:3], 1):
        lines.append(f"{index}. **{action.title}**：{action.description}（{action_estimate(action)}）")
    if not plan.actions:
        lines[-2] = "当前措施已执行或不适用，暂不增加新行动。"
    from .variants import summarize_actions
    combination = summarize_actions([action.to_dict() for action in plan.actions])
    lines.extend(["", "费用是年度参考或参数估算，尚未实测；不代表保证收益。"])
    if combination['action_count'] > 1:
        lines.append("多个行动暂不合计；尚缺设备用量分摊与联合效果依据，单项参考不能直接相加。")
    if any((getattr(action, 'estimate_details', None) or {}).get('status') == 'estimated_scenario'
           for action in plan.actions[:3]):
        lines.append("情景范围含流量、频次或热水温升等明确假设；完整公式、采用值与来源见方案，补充实测值可缩小范围。")
    if historical:
        lines.append("部分信息来自历史记录，人数、设备或账单有变化可直接告诉我。")
    if explanation:
        # The full, guard-checked explanation is retained in the HTML report.
        short = " ".join(explanation.split())
        lines.append("选择依据：" + (short[:357] + "…" if len(short) > 360 else short))
    if has_new_hints and not profile_saved:
        lines.append("本次补充已用于建议，尚未保存到长期画像。")
    if not saved:
        lines.append("当前方案仅供预览，尚未保存。")
    return lines
