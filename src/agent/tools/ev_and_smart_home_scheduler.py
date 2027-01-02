"""Exact daily time-of-use search for up to four non-interruptible loads."""
from decimal import Decimal, ROUND_CEILING

from ._lifestyle_inputs import LifestyleCalculator, fields, label, number, parameter, rows


def _hour(value, upper=23):
    if type(value) is not int or not 0 <= value <= upper:
        raise ValueError(f"小时需要 0 至 {upper} 之间的整数")
    return value


def _clock(hour):
    return ("次日 " if hour >= 24 else "") + f"{hour % 24:02d}:00"


def _options(device, rates, green, prefer_green):
    fields(device, {"name", "power_kw", "energy_kwh", "start", "end"})
    name = label(device.get("name"), "name")
    power = number(device.get("power_kw"), "power_kw", positive=True)
    energy = number(device.get("energy_kwh"), "energy_kwh", positive=True)
    start = _hour(device.get("start"))
    end = _hour(device.get("end"), 24)
    if start == end:
        raise ValueError("时窗起止相同，请用 0 至 24 表示全天")
    if end < start:
        end += 24
    if power * (end - start) < energy:
        raise ValueError("设备的可用时间无法满足用电量，请核对时窗和需求")

    # Reserve the full power even during a partial final hour. All starts are
    # on the hour so there is no capacity to lend to a later start in this slot.
    slots = int((energy / power).to_integral_value(rounding=ROUND_CEILING))
    choices = []
    for first in range(start, end - slots + 1):
        hours = tuple(h % 24 for h in range(first, first + slots))
        cost = green_kwh = Decimal(0)
        for i, h in enumerate(hours):
            used = min(power, energy - i * power)
            cost += rates[h] * used
            if h in green:
                green_kwh += used
        rank = (-green_kwh, cost) if prefer_green else (cost, -green_kwh)
        plan = dict(name=name, start=_clock(first), reserved_until=_clock(first + slots),
                    duration_minutes=round(float(60 * energy / power), 3),
                    energy_kwh=float(energy), power_kw=float(power),
                    cost_cny=round(float(cost), 4), green_window_kwh=float(green_kwh))
        choices.append((rank, hours, power, plan))
    return sorted(choices, key=lambda choice: choice[0])


def _best_schedule(options, limit):
    # Independent best scores bound all completions, including overnight overlaps.
    bounds = [(0, 0)] * (len(options) + 1)
    for i in reversed(range(len(options))):
        a, b = options[i][0][0]
        bounds[i] = a + bounds[i+1][0], b + bounds[i+1][1]
    load = [Decimal(0)] * 24
    best, result = None, None

    def search(i, first, second, plans):
        nonlocal best, result
        if i == len(options):
            best, result = (first, second), (plans, max(load))
            return
        for (a, b), hours, power, plan in options[i]:
            x, y = first + a, second + b
            if best is not None and (x + bounds[i+1][0], y + bounds[i+1][1]) >= best:
                break
            if any(load[h] + power > limit for h in hours):
                continue
            for h in hours:
                load[h] += power
            search(i + 1, x, y, plans + [plan])
            for h in hours:
                load[h] -= power

    search(0, 0, 0, [])
    if result is None:
        raise ValueError("功率余量和时窗约束下无可行的整点连续方案，请错开时窗或减少需求")
    return best, result


class EvAndSmartHomeSchedulerTool(LifestyleCalculator):
    name = "ev_and_smart_home_scheduler"
    description = "按峰谷价格和光伏时段安排电车、洗衣机等的连续工作时间，约束同时用电功率。只输出计划。"
    parameters = [
        rows("devices", "1 至 4 项，每项 name、power_kw、表侧 energy_kwh、start 与 end 整点，跨夜用 22 到 7", limit=4),
        parameter("prices", "array", "本地 0 至 23 时的 24 个电价，元/kWh",
                  minItems=24, maxItems=24, items={"type": "number"}),
        parameter("power_limit_kw", "number", "扣除基础负荷后可供这些设备共享的安全功率余量，kW"),
        parameter("green_hours", "array", "光伏或绿电可用时段的开始小时列表", required=False,
                  maxItems=24, items={"type": "integer"}),
        parameter("priority", "string", "cost 电费优先（默认），green 绿电时段优先", required=False),
    ]

    def calculate(self, devices, prices, power_limit_kw, green_hours=(), priority="cost"):
        if not devices or len(prices) != 24:
            raise ValueError("至少提供一台设备和完整的 24 小时电价")
        rates = [number(p, "prices") for p in prices]
        limit = number(power_limit_kw, "power_limit_kw", positive=True)
        green = {_hour(h) for h in green_hours}
        if priority not in ("cost", "green") or (priority == "green" and not green):
            raise ValueError("请选择 cost 或 green，绿电优先需要指定绿电时段")
        options = [_options(device, rates, green, priority == "green") for device in devices]
        if len({group[0][3]["name"] for group in options}) != len(devices):
            raise ValueError("请为每台设备指定不同名称")
        score, (schedule, peak) = _best_schedule(options, limit)
        cost, neg_green = score if priority == "cost" else reversed(score)
        return {
            "schedule": schedule, "priority": priority, "peak_kw": float(peak),
            "cost_cny": round(float(cost), 4), "green_window_kwh": float(-neg_green),
            "scope": "每日循环，整点启动。按表侧恒功率计算，按运行分钟或目标电量停机，预留时段含末小时余量。"
                     "绿电时段用量不等于实发电量，按输入电价计费。未控制设备。",
        }
