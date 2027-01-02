"""Bounded, in-memory inputs shared by the four lifestyle calculators."""
from __future__ import annotations

import re
from decimal import Decimal

from .base import BaseTool, ToolResult


def parameter(name, kind, description, *, required=True, **bounds):
    return dict(name=name, type=kind, description=description, required=required, **bounds)


def rows(name, description, *, required=True, limit=100):
    return parameter(name, "array", description, required=required,
                     maxItems=limit, items={"type": "object"})


def label(value, field, limit=64):
    if (not isinstance(value, str) or not value.strip() or len(value) > limit
            or not value.isprintable()):
        raise ValueError(f"{field} 需要 1 到 {limit} 个可显示字符")
    return value.strip()


def short_id(value):
    value = label(value, "匿名编号", 32)
    if not re.fullmatch(r"[\w.-]+", value) or re.search(r"\d{11}", value):
        raise ValueError("请用简短匿名代号，勿填账户、电话或凭证原文")
    return value


def number(value, field, *, positive=False):
    if type(value) not in (int, float) or not 0 <= value <= 1_000_000_000:
        raise ValueError(f"{field} 需为 0 至 10 亿之间的有限数字")
    result = Decimal(str(value))
    if positive and not result:
        raise ValueError(f"{field} 必须大于 0")
    if result and result < Decimal("0.000000001"):
        raise ValueError(f"{field} 数值太小，请核对输入单位")
    return result


def unique_rows(records):
    """Identical imports are idempotent. Never guess a winner for an ID collision."""
    seen = {}
    for row in records:
        key = short_id(row.get("id"))
        if key in seen and (seen[key] != row or any(
                isinstance(value, bool) != isinstance(seen[key][field], bool) for field, value in row.items())):
            raise ValueError("同一匿名编号有冲突记录，请核对后重新导入")
        seen[key] = row
    return seen


def fields(record, allowed):
    if not isinstance(record, dict) or set(record).difference(allowed):
        raise ValueError("存在未声明字段，请按工具格式仅提供必要数据")


class LifestyleCalculator(BaseTool):
    """No account or side effects. Validate calls from both the host and dispatcher."""

    def execute(self, **kwargs):
        try:
            fields(kwargs, {p["name"] for p in self.parameters})
            for p in self.parameters:
                key = p["name"]
                if key not in kwargs:
                    if p["required"]:
                        raise ValueError(f"缺少 {key}")
                    continue
                if p["type"] == "array":
                    values = kwargs[key]
                    if not isinstance(values, list) or len(values) > p["maxItems"]:
                        raise ValueError(f"{key} 需要不超过 {p['maxItems']} 项的列表")
                    if p["items"]["type"] == "object" and not all(isinstance(v, dict) for v in values):
                        raise ValueError(f"{key} 每项必须为对象")
                elif p["type"] == "object" and not isinstance(kwargs[key], dict):
                    raise ValueError(f"{key} 必须为对象")
            return ToolResult(success=True, data=self.calculate(**kwargs))
        except ValueError as exc:
            return ToolResult(success=False, error=str(exc))
