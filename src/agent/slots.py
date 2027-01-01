"""声明式槽位规格 + 字段级解析(2026-11-20 线上会话复盘后引入)。

为什么要有这一层:
  同一句「1」在出行问卷里既没被当成天数,又被当成出发地写进了 request_state
  (并标成 user_request/provided),于是「你从哪里出发」这一项根本没问,
  整趟行程停在半路。根因不是某条正则写错,而是解析器**多槽并扫 + 无类型校验**:
  裸值对每个槽位都试一遍,谁长得像就收下。

本模块给出一条统一规则,出行与节能共用:

  * **带线索的值**可以落它对应的槽位(「2天从北京南站出发」「住新街口附近」);
  * **裸值只落当前正在问的那个槽位**(问天数时「1」是 1 天,问出发地时「1」不是地点);
  * 每个槽位有类型与取值域,不合规的值不写、不标 provided;
  * **问题文案里的例子必须在接受词汇表里** —— 问题承诺的,解析器兑现;
    用户给出表外说法时,要么扩表(高频),要么给消歧选项(见 SlotRegistry.disambiguation)。

字段级解析的成熟实现在节能侧(`agent/energy/intake.py::parse_intake_patch` 与
`strict_intake_answer`),本模块把同一套语义抽出来,两侧共用。
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any, Callable, Iterable, Optional, Sequence


# 「这句是不是在向我要信息」和「这句是不是我问题的答案」是两件事。
# 出行侧早就有一份问句探测器,但只用在路由前置,**写槽位时没用**:
# 「南京明天天气怎么样」里的「明天」被当成出发日期写进了已确认槽位,
# 「我从哪走比较好呢」被当成出发地写进了任务信封。
# 出行/节能各抄了一份正则,这里收敛成唯一一份,两边共用。
QUESTION_CUES = re.compile(
    r"[？?]|吗|是否|是不是|有没有|能不能|为什么|为何|怎么|如何|多少|"
    r"什么意思|解释|没听懂|第\s*(?:\d+|[一二三四五六七八九十]+)\s*[条项步点个]|"
    # 「我从哪走比较好呢」「住哪儿」这类反问:「哪」后面不是「都」时算提问
    # (「住哪个都行」是回答,不算提问)。
    r"哪(?!.{0,3}都)|呢[。！!\s]*$"
)


def is_question(text: str) -> bool:
    """用户这句话是不是在提问(而不是回答我刚问的那一项)。

    提问**永远不落槽位**:答案会被当成已确认事实写进任务信封,之后
    每一轮方案都建立在错误前提上,用户还看不出来。
    """
    return bool(QUESTION_CUES.search(str(text or "")))


@dataclass(frozen=True)
class SlotSpec:
    """一个可被提问/被填写的槽位。

    field     槽位名(与任务信封里的键一致)
    question  问题文案(可含 {city} 占位)
    kind      类型标签:count / date / place / choice / text
    example   问题里给出的示例答案(必须在 accepted 里)
    accepted  接受的答案形式(问题发布的答案词汇)
    options   消歧时给用户看的候选
    cue       在自由文本里识别该槽位的线索(带线索的值可落该槽位)
    parse     解析函数 parse(text, *, current: bool, request: dict) -> value | None
    validate  取值校验 validate(value) -> bool
    """

    field: str
    question: str
    kind: str = "text"
    example: str = ""
    accepted: Sequence[str] = ()
    options: Sequence[str] = ()
    cue: Optional[re.Pattern] = None
    parse: Optional[Callable[..., Any]] = None
    validate: Optional[Callable[[Any], bool]] = None
    ordinal: int = 0

    def accepts(self, value: Any) -> bool:
        """取值是否合法(有校验器就交给校验器)。"""
        if value is None:
            return False
        if self.validate is not None:
            try:
                return bool(self.validate(value))
            except Exception:
                return False
        return True


class SlotRegistry:
    """槽位规格登记表;出行与节能各注册自己的槽位。"""

    def __init__(self, name: str = ""):
        self.name = name
        self._specs: dict[str, SlotSpec] = {}

    def register(self, spec: SlotSpec) -> SlotSpec:
        if not spec.field:
            raise ValueError("slot field is required")
        self._specs[spec.field] = spec
        return spec

    def get(self, field_name: str) -> Optional[SlotSpec]:
        return self._specs.get(field_name)

    def fields(self) -> list[str]:
        return list(self._specs.keys())

    def specs(self) -> list[SlotSpec]:
        return list(self._specs.values())

    def question(self, field_name: str, request: Optional[dict] = None) -> str:
        spec = self._specs.get(field_name)
        if spec is None:
            return ""
        return render_question(spec, request or {})

    def disambiguation(self, field_name: str, request: Optional[dict] = None) -> str:
        """没接住时给用户看的消歧问句(具体候选,不是把原题重发一遍)。"""
        spec = self._specs.get(field_name)
        if spec is None:
            return ""
        options = list(spec.options)
        if not options:
            options = list(spec.accepted)[:3]
        if not options:
            return ""
        base = render_question(spec, request or {}).split("（例如")[0].strip()
        return f"{base}\n选一个就行：{' / '.join(options)}（也可以直接跳过，我按默认假设出方案）"


def render_question(spec: SlotSpec, request: Optional[dict] = None) -> str:
    """渲染问题文案 + 示例 + 固定序号。"""
    request = request or {}
    city = str(request.get("city") or request.get("destination") or "")
    text = spec.question
    if "{city}" in text:
        text = text.replace("{city}", city or "目的地")
    tail = ""
    if spec.example:
        tail = f"（例如 {spec.example}）"
    if spec.ordinal:
        tail += f"；这是第 {spec.ordinal} 个问题"
    return text + tail


def parse_slots(text: str, specs: Iterable[SlotSpec], *, current: Optional[str] = None,
                request: Optional[dict] = None, skip_check: Optional[Callable[[str], bool]] = None
                ) -> dict:
    """按规格解析一句回答。

    规则:
      1. 带线索的子句 → 落线索对应的槽位(值从该子句里解析);
      2. 整句没有任何线索 → 裸值只落 **current** 这个槽位;
      3. 同一槽位解析出互相矛盾的值 → 该槽位作废(宁可少答,不猜);
      4. 取值不合法的 → 不写。
    """
    text = str(text or "").strip()
    if not text:
        return {}
    if skip_check is not None and skip_check(text):
        return {}
    specs = list(specs)
    request = request or {}
    candidates: dict[str, list[Any]] = {}

    for clause in [c.strip() for c in re.split(r"[，,；;。\n]", text) if c.strip()]:
        if is_question(clause):
            # 这一句是提问,不是答案:里面的日期/地点不能落槽位。
            continue
        for spec in specs:
            if spec.cue is None or not spec.cue.search(clause):
                continue
            if spec.parse is None:
                continue
            try:
                value = spec.parse(clause, current=False, request=request)
            except TypeError:
                value = spec.parse(clause)
            except Exception:
                value = None
            if value is None or not spec.accepts(value):
                continue
            candidates.setdefault(spec.field, []).append(value)

    if not candidates and current and not is_question(text):
        for spec in specs:
            if spec.field != current or spec.parse is None:
                continue
            try:
                value = spec.parse(text, current=True, request=request)
            except TypeError:
                value = spec.parse(text)
            except Exception:
                value = None
            if value is not None and spec.accepts(value):
                candidates.setdefault(spec.field, []).append(value)

    values: dict[str, Any] = {}
    for name, found in candidates.items():
        first = found[0]
        if all(item == first for item in found):
            values[name] = first
    return values


__all__ = ["SlotSpec", "SlotRegistry", "parse_slots", "render_question"]
