"""Date-specific 12306 observations, kept separate from map routes and rankings."""
from __future__ import annotations

from datetime import date, datetime, timedelta, timezone
import json
import math
import re

from .carbon import assess_route_carbon
from .request import normalize_city

BEIJING = timezone(timedelta(hours=8))
STATION = re.compile(r"[\u3400-\u9fff·]{1,16}")
CLOCK = re.compile(r"(?:[01]\d|2[0-3]):[0-5]\d")
RAIL_TOOL = "mcp_rail_server_rail_tickets"


def ticket_arguments(args):
    if not isinstance(args, dict) or set(args) != {"origin", "destination", "travel_date"}:
        raise ValueError()
    start, end, day = args["origin"], args["destination"], args["travel_date"]
    if not isinstance(day, str) or not re.fullmatch(r"20\d\d-\d\d-\d\d", day):
        raise ValueError()
    now = datetime.now(BEIJING)
    if date.fromisoformat(day) < now.date():
        raise ValueError()
    params = {"date": day, "format": "json", "trainFilterFlags": "GD",
              "limitedNum": 8, "sortFlag": "startTime"}
    if day == now.date().isoformat():
        params.update(earliestStartTime=now.hour, limitedNum=32)
    for prefix, name in (("from", start), ("to", end)):
        if not isinstance(name, str) or not STATION.fullmatch(name):
            raise ValueError()
        exact = name.endswith("站")
        name = name.removesuffix("站") if exact else name.removesuffix("市")
        if not name or re.search(r"住址|位置|小区|单元|街道|我家|公司|家里", name):
            raise ValueError()
        params[prefix + "Station"] = name
        params[prefix + "Scope"] = "exact" if exact else "auto"
    if params["fromStation"] == params["toStation"]:
        raise ValueError()
    return params


def _seat(prices):
    seats = [p for p in prices if isinstance(p, dict)
             and p.get("seat_type_code") == "O" and p.get("seat_name") == "二等座"]
    if len(seats) != 1:
        return None, "未核实"
    price, num = seats[0].get("price"), str(seats[0].get("num"))
    if type(price) not in (float, int) or not 0 < price < 10000:
        price = None
    status = {"有": "有票", "充足": "有票", "无": "无票", "候补": "候补", "0": "无票"}.get(num, "未核实")
    if re.fullmatch(r"[1-9]\d{0,3}", num):
        status = f"余{num}张"
    return price, status


def normalize_result(rows, params):
    """Only emit validated public fields. Never substitute another seat class."""
    if not isinstance(rows, list):
        raise ValueError()
    trains = []
    now = datetime.now(BEIJING)
    valid_rows = 0
    for row in rows[:params["limitedNum"]]:
        try:
            code, start, end = row["start_train_code"], row["from_station"], row["to_station"]
            if (not re.fullmatch(r"[GDC]\d{1,5}", code) or not STATION.fullmatch(start)
                    or not STATION.fullmatch(end) or row["start_date"] != params["date"]
                    or (params["fromScope"] == "exact" and params["fromStation"] != start)
                    or (params["toScope"] == "exact" and params["toStation"] != end)):
                continue
            if not (CLOCK.fullmatch(row["start_time"]) and CLOCK.fullmatch(row["arrive_time"])
                    and re.fullmatch(r"\d{1,2}:[0-5]\d", row["lishi"])):
                continue
            hours, minutes = map(int, row["lishi"].split(":"))
            duration = hours * 60 + minutes
            departure = datetime.fromisoformat(params["date"] + "T" + row["start_time"]).replace(tzinfo=BEIJING)
            arrival = departure + timedelta(minutes=duration)
            if (duration <= 0 or row["arrive_date"] != arrival.date().isoformat()
                    or row["arrive_time"] != arrival.strftime("%H:%M")):
                continue
            price, seat_status = _seat(row.get("prices") or [])
            valid_rows += 1
            if departure <= now:
                continue
            trains.append({"train": code, "origin": start, "destination": end,
                           "departure": row["start_time"], "arrival": row["arrive_time"],
                           "arrival_date": row["arrive_date"], "duration_min": duration,
                           "second_class_cny": price, "second_class_availability": seat_status})
            if len(trains) == 8:
                break
        except (TypeError, KeyError, ValueError):
            continue
    if rows and not valid_rows:
        raise ValueError()
    reference = assess_route_carbon("高铁", 100)
    return {"status": "observed" if trains else "no_matching_trains",
            "source": "https://www.12306.cn/", "via": "12306-mcp@0.3.11",
            "travel_date": params["date"], "checked_at": now.isoformat(timespec="seconds"),
            "trains": trains, "notice": "限直达车次样本，余票及票价随时变化，请以铁路 12306 为准。",
            "reference_only": {"kg_co2e_per_100_passenger_km": reference["carbon_kg"],
                               "version": reference["carbon_factor_version"],
                               "scope": "高铁动车按北京生命周期均值，非本次行程实测",
                               "source": reference["carbon_factor_source"]}}


def requested_ticket_args(message, origin, destination, day):
    """Explicit lookup in this turn only. Never convert home or GPS to a station."""
    text = str(message or "")
    if not re.search(r"(?:查|核对|看看|对比|比较)[^，。；\n]{0,12}(?:12306|高铁票|动车票|火车票|余票|二等座|高铁车次|动车车次)", text):
        return None
    if re.search(r"(?:不|没|禁止|别|无需|取消|拒绝|勿)[^，。；\n]{0,9}(?:查|看|核对|高铁|铁路|票|联网|12306)", text):
        return None
    city = normalize_city(destination)[0]
    start = origin if str(origin).endswith("站") else normalize_city(origin)[0]
    if not city or not start or not day:
        return {}
    args = {"origin": start, "destination": city, "travel_date": day}
    try:
        ticket_arguments(args)
    except ValueError:
        return {}
    return args


def _rail_length(train, routes):
    """No city-to-city proxy. Match just the same train and both station names."""
    distances = set()
    for route in routes:
        if not isinstance(route, dict) or not route.get("recommendation_eligible", True):
            continue
        for leg in route.get("journey_legs") or []:
            if not isinstance(leg, dict) or leg.get("mode") != "rail":
                continue
            codes = re.findall(r"(?<![A-Z0-9])[GDC]\d{1,5}(?![A-Z0-9])", str(leg.get("line")))
            distance = leg.get("distance_km")
            if (codes == [train["train"]] and train["origin"] == str(leg.get("boarding_stop")).removesuffix("站")
                    and train["destination"] == str(leg.get("arrival_stop")).removesuffix("站")
                    and type(distance) in (int, float) and math.isfinite(distance) and distance > 0):
                distances.add(distance)
    return distances.pop() if len(distances) == 1 else None


def render_quote(result, args, routes):
    unavailable = "铁路 12306 暂未取得可核验的班次和票价，请在官方渠道核对。"
    try:
        if not result.success:
            return unavailable
        data = json.loads(result.data["text"])
        if data.get("travel_date") != args["travel_date"]:
            return unavailable
        if data["status"] == "no_matching_trains":
            return "铁路 12306 本次未查到符合条件的直达高铁动车，不能据此判定售罄。"
        if data["status"] != "observed" or not data["trains"]:
            return unavailable
        stamp = datetime.fromisoformat(data["checked_at"]).astimezone(BEIJING)
        lines = [f"**首程铁路 12306 · {data['travel_date']}**（社区 MCP，{stamp:%m-%d %H:%M} 北京时间查询）"]
        for train in data["trains"][:8]:
            price = train["second_class_cny"]
            cost = f"{price:g} 元" if price is not None else "票价未核实"
            next_day = "次日 " if train["arrival_date"] != data["travel_date"] else ""
            distance = _rail_length(train, routes)
            carbon = "铁路里程待核对"
            if distance is not None:
                kg = assess_route_carbon("高铁", distance)["carbon_kg"]
                carbon = f"高德铁路段 {distance:g} km，约 {kg:g} kg CO₂e/人"
            lines.append(f"- {train['train']} {train['origin']} {train['departure']} → "
                         f"{train['destination']} {next_day}{train['arrival']}（{train['duration_min']} 分钟）"
                         f" · 二等座 {cost}，{train['second_class_availability']} · {carbon}")
        rate = data["reference_only"]["kg_co2e_per_100_passenger_km"]
        lines.append(f"直达样本，票价和余票以铁路 12306 为准。高铁按北京生命周期参考值 {rate:g} kg CO₂e/百人公里"
                     "估算，仅匹配同车次同站段，不含接驳，不计入路线排序。")
        return "\n".join(lines)
    except (AttributeError, KeyError, TypeError, ValueError, OverflowError):
        return unavailable
