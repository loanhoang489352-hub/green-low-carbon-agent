"""Reconcile voluntary, pseudonymous household check-ins; no account lookup or writes."""
from calendar import monthrange
from datetime import date
from decimal import Decimal

from ._lifestyle_inputs import (
    LifestyleCalculator, fields, label, number, parameter, rows, short_id, unique_rows,
)


_METERS = ("electricity_kwh", "water_m3", "gas_m3")


def _date(value, month):
    try:
        day = date.fromisoformat(label(value, "日期", 10))
    except ValueError:
        raise ValueError("请用 YYYY-MM-DD 填写有效日期") from None
    if day.isoformat() != value or value[:7] != month:
        raise ValueError("日期必须在指定月份内")
    return day


def _limits(values, allowed):
    fields(values, allowed)
    return {k: number(v, k, positive=True) for k, v in values.items()}


def _review(target, daily, days, elapsed, limit):
    spent = sum(daily.values())
    complete = len(daily) == elapsed
    balance = target - spent
    warnings = []
    if balance < 0:
        warnings.append("已超月预算")
    elif spent * days > target * elapsed:
        warnings.append("超过按天均分的累计预算")
    if not complete:
        warnings.append("记录不全，余额仅按已报用量计算")
    if limit is not None and any(v > limit for v in daily.values()):
        warnings.append("有用量超过自定日限额")
    return {
        "target": float(target), "recorded": float(spent) if daily else None,
        "balance": float(balance) if daily else None,
        "recorded_days": len(daily), "missing_days": elapsed - len(daily),
        "projected_month": round(float(spent * days / elapsed), 3) if complete else None,
        "daily_remaining": round(float(max(0, balance) / (days - elapsed)), 3)
                           if complete and days > elapsed else None,
        "above_limit_dates": sorted(day for day, v in daily.items() if limit is not None and v > limit),
        "warnings": warnings,
    }


class HouseholdEnergyBudgetTool(LifestyleCalculator):
    name = "household_energy_budget"
    description = "导入家庭成员自愿提供的匿名分日增量打卡，按月复盘电水气预算、超支、缺报和异常日期。无账户读写。"
    parameters = [
        parameter("month", "string", "预算月份 YYYY-MM"),
        parameter("as_of", "string", "已结束的最后统计日 YYYY-MM-DD"),
        parameter("targets", "object", "全家月度目标，可含 electricity_kwh、water_m3、gas_m3"),
        rows("checkins", "每项有全家唯一 id、member 代号、date 与至少一个用量字段，同一笔增量只报一次", limit=500),
        parameter("daily_limits", "object", "家庭自定单日上限，键与 targets 一致", required=False),
        parameter("members", "array", "参与成员匿名代号列表，填入后拒绝名单外记录", required=False,
                  maxItems=32, items={"type": "string"}),
    ]

    def calculate(self, month, as_of, targets, checkins, daily_limits=None, members=None):
        cutoff = _date(as_of, label(month, "month", 7))
        days = monthrange(cutoff.year, cutoff.month)[1]
        goals = _limits(targets, _METERS)
        if not goals:
            raise ValueError("至少提供一项电、水或气月度用量目标")
        limits = {} if daily_limits is None else _limits(daily_limits, goals)
        daily = {meter: {} for meter in goals}
        counts = {short_id(member): 0 for member in members or []}
        if members is not None and (not counts or len(counts) != len(members)):
            raise ValueError("名单为空或成员代号重复")
        entries = unique_rows(checkins)
        for row in entries.values():
            fields(row, {"id", "member", "date", *goals})
            member = short_id(row.get("member"))
            if members is not None and member not in counts:
                raise ValueError("有未列入本次汇总名单的代号")
            day = _date(row.get("date"), month)
            if day > cutoff or not goals.keys() & row.keys():
                raise ValueError("请提供截止日内有明确用量的打卡记录")
            counts[member] = counts.get(member, 0) + 1
            for key in goals.keys() & row.keys():
                by_day = daily[key]
                stamp = day.isoformat()
                by_day[stamp] = by_day.get(stamp, Decimal(0)) + number(row[key], key)
        return {
            "month": month, "as_of": as_of, "member_checkins": counts,
            "duplicate_rows": len(checkins) - len(entries),
            "meters": {key: _review(goal, daily[key], days, cutoff.day, limits.get(key))
                       for key, goal in goals.items()},
            "scope": "本次匿名离线汇总，未核验成员身份或写入账户。"
                     "仅当每天均有完整的家庭增量记录时，按日均用量外推。",
        }
