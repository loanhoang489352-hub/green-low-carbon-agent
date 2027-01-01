"""Zero-Latency Domain-Aware Query Rewriter for Three-Way Recall.

Expands colloquial user questions into canonical green/energy/travel/policy terms
and generates focused sub-queries so retrieval succeeds even when the user does not
know official terminology (e.g., "晚上电费便宜" -> "居民峰谷分时电价 低谷时段").
"""
from __future__ import annotations

from dataclasses import dataclass, asdict
import re
from typing import Any, Callable, Dict, List, Optional, Tuple


_SYNONYM_RULES: Tuple[Tuple[str, Tuple[str, ...]], ...] = (
    (r"电费|一度电|几毛钱|用电价格", ("居民阶梯电价", "峰谷分时电价", "元/kWh")),
    (r"谷电|晚上用电|半夜充电|错峰", ("峰谷分时电价", "低谷时段", "错峰用电")),
    (r"碳因子|每度电.*碳|电网.*碳|排多少碳", ("电力二氧化碳排放因子", "公告2025第47号", "kgCO2/kWh")),
    (r"碳足迹", ("电力碳足迹因子", "全生命周期", "kgCO2e/kWh")),
    (r"补贴|国补|换新|换家电|换车|报废", ("以旧换新", "发改环资2025第1745号", "1级能效", "15%")),
    (r"冰箱.*标准|新冰箱|冰箱省电", ("GB 12021.2-2025", "电冰箱耗电量", "智能电网响应")),
    (r"空调.*省电|空调.*一度|空调.*标准|制冷", ("GB 21455", "APF", "空调调高1度", "清洗滤网")),
    (r"热泵|空气能", ("空气源热泵", "COP", "热水器能效对比")),
    (r"燃气|天然气|烧气", ("天然气排放因子", "2.1622", "kgCO2/m3")),
    (r"水费|洗澡|淋浴|花洒", ("自来水隐含碳排", "节水花洒", "热水器耦合节能")),
    (r"光伏|屋顶发电|太阳能", ("户用分布式光伏", "区域电网基准线排放因子", "CCER")),
    (r"反向放电|车网|电动车放电|充放电", ("车网互动", "V2G", "发改办能源2024第718号")),
    (r"高铁|动车|坐飞机|民航|飞过去", ("高速铁路", "民航客运", "gCO2/pkm", "人公里碳排放")),
    (r"地铁|公交|开车|私家车|油车|电车|骑车|共享单车", ("客运交通碳排放因子", "gCO2/pkm", "碳普惠")),
    (r"碳积分|兑换|碳账户|绿色生活季|武碳江湖|低碳星球|碳惠天府", ("碳普惠", "T/ACEF031-2022", "积分兑换")),
    (r"知行|做不到|坚持不了|总忘|怕热|家人反对|习惯", ("知行鸿沟", "If-Then执行意图", "TTM", "COM-B", "障碍闭环")),
    (r"光盘|剩菜|浪费|吃肉|饮食|外卖", ("公民十条", "减少食物浪费", "低碳饮食")),
)

_CITIES_AND_PROVINCES = (
    "北京", "上海", "广州", "深圳", "广东", "江苏", "南京", "苏州", "浙江", "杭州",
    "四川", "成都", "湖北", "武汉", "重庆", "天津", "河北", "山东", "河南", "陕西",
    "西安", "云南", "青海", "湖南", "福建", "安徽", "华北", "华东", "华中", "华南",
    "南方", "西南", "西北", "东北",
)


@dataclass(frozen=True)
class RewrittenQuery:
    original: str
    expanded_query: str
    sub_queries: Tuple[str, ...]
    matched_concepts: Tuple[str, ...]
    detected_regions: Tuple[str, ...]

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)


def rewrite_query(
    query: str,
    *,
    region_hint: Optional[str] = None,
    llm_rewriter: Optional[Callable[[str], List[str]]] = None,
) -> RewrittenQuery:
    """Produce canonical expanded query + focused sub-queries deterministically."""
    text = str(query or "").strip()
    if not text:
        return RewrittenQuery("", "", (), (), ())

    regions: List[str] = []
    for loc in _CITIES_AND_PROVINCES:
        if loc in text or (region_hint and loc in str(region_hint)):
            if loc not in regions:
                regions.append(loc)

    concepts: List[str] = []
    sub_queries: List[str] = []
    for pattern, terms in _SYNONYM_RULES:
        if re.search(pattern, text, re.IGNORECASE):
            for t in terms:
                if t not in concepts:
                    concepts.append(t)
            prefix = (" ".join(regions[:2]) + " ") if regions else ""
            sq = (prefix + " ".join(terms)).strip()
            if sq and sq not in sub_queries:
                sub_queries.append(sq)

    # Also split compound Chinese questions on punctuation/conjunctions
    for clause in re.split(r"[，,？?！!；;、]|以及|并且|还有|和", text):
        cl = clause.strip()
        if 4 <= len(cl) <= 48 and cl not in sub_queries and cl != text:
            sub_queries.append(cl)

    if llm_rewriter is not None:
        try:
            for extra in llm_rewriter(text) or []:
                s = str(extra or "").strip()
                if s and s not in sub_queries:
                    sub_queries.append(s)
        except Exception:
            pass

    expanded_parts = [text]
    if regions:
        for r in regions:
            if r not in text:
                expanded_parts.append(r)
    if concepts:
        expanded_parts.append(" ".join(concepts[:8]))
    expanded = " ".join(expanded_parts).strip()

    return RewrittenQuery(
        original=text,
        expanded_query=expanded,
        sub_queries=tuple(sub_queries[:4]),
        matched_concepts=tuple(concepts[:12]),
        detected_regions=tuple(regions[:4]),
    )


__all__ = ["RewrittenQuery", "rewrite_query"]
