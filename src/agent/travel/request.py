"""Conservative Chinese travel intent/endpoint parsing without network access.

This separates a destination itinerary from navigation. Parsing preserves missing
slots; route execution may default an omitted origin to validated current location.
"""
from dataclasses import asdict, dataclass, replace
from functools import lru_cache
import json
from pathlib import Path
import re


@dataclass(frozen=True)
class TravelRequest:
    kind: str = "unknown"  # itinerary / route / unknown
    origin: str | None = None
    destination: str | None = None
    origin_kind: str = "missing"  # place / current / home / missing
    city: str | None = None
    days: int | None = None
    mode: str = "all"

    def as_dict(self):
        return asdict(self)


def route_with_default_origin(request):
    """Execution default only; the tool still requires usable current coordinates."""
    if request.kind == 'route' and not request.origin and request.destination:
        return replace(request, origin='当前位置', origin_kind='current')
    return request


# Calendar days, weekdays and day ordinals are not trip durations. Block matching
# just the second digit of a date (e.g. 21日 -> 1日) after rejecting the first.
_DAY = re.compile(r"(?<![第几月/周一二两三四五六七八九十\d-])"
                  r"(?P<n>[一二两三四五六七八九十\d]+)\s*(?:天|日)(?!以后|后)(?:游|的)?")
_TRIP = re.compile(r"日游|天游|旅游|游玩|景点|行程|旅行|游览|攻略")
_NAV = re.compile(r"怎么走|怎么去|如何去|导航|坐公交|坐地铁|通勤|路线|出行|多久|多长时间")
_CURRENT = {"当前位置", "我的当前位置", "我现在的位置", "这里", "我这里", "当前地点", "我所在的位置"}
_HOME = {"家", "我家", "家里", "家中", "我的家", "住所", "住处"}
_SEP = r"[，,；;。！？!?\n]"
_ENDS = re.compile(r"(?:的(?:绿色|低碳|环保)?(?:出行|旅行)?路线|怎么走|怎么去|如何去|怎么坐|如何走|最快|最环保|最省碳|最省时|"
                   r"最方便|多久|多长时间|坐公交|乘公交|坐地铁|乘地铁|打车|步行|骑行|"
                   r"公交路线|地铁路线|出行路线|路线|导航|请帮|帮我).*$")
_MODE_LABELS = {
    "公共交通": "transit", "公交车": "transit", "公交": "transit", "地铁": "transit",
    "骑自行车": "cycling", "骑车": "cycling", "骑行": "cycling",
    "步行": "walking", "走路": "walking", "自驾": "driving", "开车": "driving",
}
_MODE_TOKEN = "|".join(sorted(_MODE_LABELS, key=len, reverse=True))
_MODE_MENTIONS = re.compile(_MODE_TOKEN)
_ONLY_MODE = re.compile(r"(?:只(?:想|愿意|能)?|仅(?:仅)?(?:限)?)(?:选择|考虑|允许|接受|支持|采用|使用|乘坐|乘|坐)?"
                        r"\s*(?P<mode>" + _MODE_TOKEN + r")")
_RESTRICTION_NEGATION = re.compile(
    r"(?:不|没|不是|并非|不要|不用|不必|不想|不能|无需|不一定|未必|不见得)(?:再|想|要|打算)?\s*$")


def _preferred_mode(text):
    """Enforce only an affirmative single-category restriction, never a guess."""
    if re.search(r"只要[^，,；;。]*就", text):
        return "all"
    selected = []
    for match in _ONLY_MODE.finditer(text):
        prefix = text[max(0, match.start() - 10):match.start()]
        if _RESTRICTION_NEGATION.search(prefix):
            continue
        selected.append(match)
    choices = {_MODE_LABELS[match.group("mode")] for match in selected}
    if len(choices) != 1:
        return "all"
    # A second affirmative mode means comparison/alternatives. An explicitly
    # rejected other mode ('只坐公交，不开车') does not cancel the restriction.
    for mention in _MODE_MENTIONS.finditer(text):
        if any(match.start() <= mention.start() < match.end() for match in selected):
            continue
        prefix = re.split(_SEP, text[:mention.start()])[-1]
        if re.search(r"不|没|拒绝|排除|避免|无需|别", prefix):
            continue
        choices.add(_MODE_LABELS[mention.group()])
    return next(iter(choices)) if len(choices) == 1 else "all"


def _days(text):
    # An ordinal day and a relative date are not the trip's duration.
    match = next((item for item in _DAY.finditer(text)
                  if text[max(0, item.start()-1):item.start()] != '第'
                  and not text[item.end():].startswith('后')), None)
    if not match:
        return None
    token = match.group("n")
    numbers = {"一": 1, "二": 2, "两": 2, "三": 3, "四": 4,
               "五": 5, "六": 6, "七": 7, "八": 8, "九": 9, "十": 10}
    if token.isdigit():
        value = int(token)
    elif token in numbers:
        value = numbers[token]
    elif token.startswith("十") and token[1:] in numbers:
        value = 10 + numbers[token[1:]]
    elif token.endswith("十") and token[:-1] in numbers:
        value = numbers[token[:-1]] * 10
    else:
        return None
    return value if 1 <= value <= 90 else None


def _clean_place(value):
    if not value:
        return None
    value = re.split(_SEP, value, maxsplit=1)[0].strip()
    value = re.sub(r"^(?:请|麻烦|帮我|我想|我打算|我准备|计划|明天|今天|后天|上午|下午|晚上)+", "", value)
    value = re.sub(r"^(?:乘坐?|坐)(?:高铁|火车|地铁|公交|汽车|出租车)(?:前往)?", "", value)
    value = re.sub(r"只要(?:乘坐|乘|坐)?(?:" + _MODE_TOKEN + r").*$", "", value)
    restriction = _ONLY_MODE.search(value)
    if restriction and restriction.start() > 0:
        negation = _RESTRICTION_NEGATION.search(value[:restriction.start()])
        value = value[:negation.start() if negation else restriction.start()]
    value = _ENDS.sub("", value)
    value = re.sub(r"(?:出差|开会|参加会议|办事|探亲|就医|看病)(?:[一二两三四五六七八九十\d]+天)?$", "", value)
    value = re.sub(r"(?:做|制定|进行)?(?:绿色低碳|绿色|低碳)?(?:出行规划|出行方案|出行建议|低碳出行|绿色出行)$", "", value)
    value = re.sub(r"(?:乘坐?|坐)(?:高铁|火车|地铁|公交|汽车|出租车)$", "", value)
    value = re.sub(r"(?:出发地|出发|出发点|为起点)$", "", value).strip(" ：:的 ")
    value = re.sub(r"(?:为终点|为目的地|去|到)$", "", value).strip()
    if not value or value in {"我", "你", "我们", "今天", "明天", "后天", "现在", "到达", "目的地"}:
        return None
    return value


def _origin_kind(origin):
    if not origin:
        return "missing"
    if origin in _CURRENT:
        return "current"
    if origin in _HOME:
        return "home"
    return "place"


def _city_hint(text):
    # These are explicit text spans, not geocoding claims. Prefer the city
    # after arrival over a departure station in a preceding clause.
    for pattern in (
        r"[一二两三四五六七八九十\d]+(?:天|日)(?:的)?\s*([^，,；;。！？!?\s]{2,15}?)(?:绿色|低碳|环保)*(?:出游|旅游|游玩|旅行|游)",
        r"到达\s*([^，,；;。！？!?\s]{2,20}?)(?:后|以后|之后)",
        r"(?:在|去|到)\s*([^，,；;。！？!?\s]{2,15}?)(?:玩|游玩|旅游|旅行|安排|规划|推荐|[一二两三四五六七八九十\d]+(?:天|日))",
        r"(?:^|[，,；;。\s])([^，,；;。！？!?\s]{2,15}?)[一二两三四五六七八九十\d]+(?:天|日)游",
    ):
        match = re.search(pattern, text)
        if match:
            candidate = re.sub(r"^(?:请|帮我|给我|推荐|安排|规划|设计|我想|我打算|我准备)+", "", match.group(1))
            city, _ = normalize_city(candidate)
            if city:
                return city
    # A rail arrival names the destination even when the next clause only
    # says 'after arrival'. This remains a textual hint, not a geocode claim.
    station = re.search(r"(?:到|去|前往)\s*([^，,；;。！？!?\s]{2,10}?)(?:[东南西北])?站", text)
    if station:
        return normalize_city(station.group(1))[0]
    return None


_ADMIN_SUFFIX_RE = re.compile(
    r"(?:市|地区|盟|(?:白族|傣族|藏族|彝族|哈萨克|土家族苗族|朝鲜族|苗族侗族|布依族苗族|"
    r"蒙古族藏族|藏族羌族|回族|壮族|维吾尔|柯尔克孜|傈僳族|景颇族|哈尼族彝族|壮族苗族|"
    r"傣族景颇族|怒族|羌族|水族|瑶族|侗族|苗族|黎族|蒙古族)*自治州)$"
)

_COUNTY_TOURIST_ALIASES = {
    "香格里拉": "迪庆",
    "九寨沟": "阿坝",
    "腾冲": "保山",
    "阳朔": "桂林",
    "敦煌": "酒泉",
    "婺源": "上饶",
    "凤凰": "湘西",
    "平遥": "晋中",
    "康定": "甘孜",
    "乌镇": "嘉兴",
    "义乌": "金华",
    "昆山": "苏州",
    "大理古城": "大理",
    "丽江古城": "丽江",
}

_PROVINCE_TOP_CITIES = {
    "云南": ["昆明", "大理", "丽江", "香格里拉", "西双版纳"],
    "四川": ["成都", "乐山", "阿坝", "绵阳", "宜宾"],
    "新疆": ["乌鲁木齐", "喀什", "伊犁", "吐鲁番", "阿勒泰"],
    "浙江": ["杭州", "宁波", "嘉兴", "绍兴", "舟山"],
    "江苏": ["南京", "苏州", "无锡", "扬州", "常州"],
    "广东": ["广州", "深圳", "珠海", "佛山", "汕头"],
    "福建": ["厦门", "福州", "泉州", "漳州", "南平"],
    "海南": ["海口", "三亚", "万宁", "琼海", "陵水"],
    "山东": ["青岛", "济南", "烟台", "威海", "泰安"],
    "陕西": ["西安", "延安", "宝鸡", "汉中", "咸阳"],
    "广西": ["桂林", "南宁", "北海", "柳州", "崇左"],
    "贵州": ["贵阳", "遵义", "安顺", "黔东南", "铜仁"],
    "湖南": ["长沙", "张家界", "湘西", "岳阳", "衡阳"],
    "湖北": ["武汉", "宜昌", "恩施", "襄阳", "十堰"],
    "江西": ["南昌", "上饶", "九江", "景德镇", "吉安"],
    "安徽": ["合肥", "黄山", "芜湖", "宣城", "池州"],
    "西藏": ["拉萨", "林芝", "日喀则", "山南", "昌都"],
    "青海": ["西宁", "海北", "海南", "海西", "玉树"],
    "甘肃": ["兰州", "酒泉", "张掖", "天水", "甘南"],
}


@lru_cache(maxsize=1)
def _city_names():
    """Unambiguous public names from the existing, versioned offline snapshot."""
    names = {}
    path = Path(__file__).resolve().parents[3] / 'config' / 'regions-cn.json'
    try:
        provinces = json.loads(path.read_text(encoding='utf-8')).get('provinces', [])
        for province in provinces:
            rows = list(province.get('children') or [])
            if province.get('name') in ('北京市', '天津市', '上海市', '重庆市'):
                rows.append(province)
            for row in rows:
                name, code = row.get('name'), row.get('code')
                if not name or name in ('市辖区', '省直辖县级行政区划', '自治区直辖县级行政区划'):
                    continue
                short = _ADMIN_SUFFIX_RE.sub('', name) or name
                code6 = str(code).ljust(6, '0')
                for alias in {name, name.removesuffix('市'), short}:
                    if alias:
                        names.setdefault(alias, set()).add((short, code6))
    except (OSError, ValueError, TypeError, KeyError):
        pass
    resolved = {alias: next(iter(values)) for alias, values in names.items() if len(values) == 1}
    for county, parent in _COUNTY_TOURIST_ALIASES.items():
        if county not in resolved and parent in resolved:
            resolved[county] = resolved[parent]
    return resolved


@lru_cache(maxsize=1)
def _province_catalog():
    """Map non-municipality provinces & autonomous regions to popular destination cities."""
    out = {}
    path = Path(__file__).resolve().parents[3] / 'config' / 'regions-cn.json'
    try:
        provinces = json.loads(path.read_text(encoding='utf-8')).get('provinces', [])
        for province in provinces:
            pname = str(province.get('name') or '').strip()
            if not pname or pname in ('北京市', '天津市', '上海市', '重庆市'):
                continue
            short = re.sub(r'(?:省|壮族自治区|回族自治区|维吾尔自治区|自治区|特别行政区)$', '', pname)
            if not short:
                continue
            curated = _PROVINCE_TOP_CITIES.get(short)
            if not curated:
                curated = []
                for child in (province.get('children') or [])[:6]:
                    cn = _ADMIN_SUFFIX_RE.sub('', str(child.get('name') or ''))
                    if cn and cn not in ('市辖区', '省直辖县级行政区划', '自治区直辖县级行政区划'):
                        curated.append(cn)
            for alias in {pname, short}:
                out[alias] = (short, list(curated[:5]))
    except (OSError, ValueError, TypeError, KeyError):
        pass
    return out


def lookup_province(value):
    """Return (province_short_name, suggested_cities) when value names a province/region."""
    raw = str(value or '').strip(' ：:的 ')
    raw = re.sub(r'^(?:我(?:们)?|请|帮我|给我|推荐|安排|规划|设计|想要|打算|准备|计划|想|要|去|到|在)+', '', raw)
    return _province_catalog().get(raw, (None, []))


def normalize_city(value):
    """Normalize an extracted span, never find a city by arbitrary substring.

    Unknown/ambiguous names remain missing; narration cannot reach citylimit.
    Administrative codes describe the bundled snapshot, not a 2026 census.
    """
    value = str(value or '').strip(' ：:的 ')
    value = re.sub(r'^(?:(?:我|我们)?(?:这|本)?(?:周末|周六|周日|周五|周一|周二|周三|周四|下周|本周|这周|明天|后天|今天)|'
                   r'我(?:们)?|请|帮我|给我|推荐|安排|规划|设计|想要|打算|准备|计划|想|要|去|到|在)+', '', value)
    return _city_names().get(value, (None, None))


def _itinerary_destination(text):
    """Keep an explicit place independently of administrative normalization."""
    duration = r'[一二两三四五六七八九十\d]+(?:天|日)(?:游|行程)?'
    for pattern in (
        r'(?:去|到|前往|在)\s*([^，,；;。！？!?\n]{2,40}?)(?:' + duration + r'|旅游|游玩|游览|旅行|攻略|行程|玩)',
        r'^(?:请|帮我|安排|规划|设计|推荐)*\s*([^，,；;。！？!?\n]{2,40}?)' + duration,
    ):
        match = re.search(pattern, text)
        if match:
            value = _clean_place(match[1])
            if value and not re.search(r'哪里|哪儿|什么|怎么|如何|[<>"{}\[\]]|://', value):
                return normalize_city(value)[0] or value
    return None


def parse_travel_request(text):
    """Return parsed intent/slots; general itinerary never requires live GPS."""
    text = str(text or "").strip()
    days = _days(text)
    mode = _preferred_mode(text)
    intent = re.sub(r"(?:不(?:需要|用|要|想|必)?|无需|别)(?:安排|推荐|规划|去|看|逛|参观)?(?:任何)?(?:景点|景区|旅游|游玩|游览|旅行|行程|攻略)", "", text)
    transport = re.search(r"出差|办事|开会|参加会议|探亲|就医|看病|(?:只|仅)(?:要|看|查|规划)?(?:交通|导航|路线|怎么走)", text)
    itinerary = bool(_TRIP.search(intent) or (days and re.search(r"安排|推荐|规划|玩", intent)))
    if (transport or intent != text) and not re.search(r"日游|天游|旅游|游玩|游览|攻略|推荐景点", intent):
        itinerary = False
    # 'Travel route from A to B' still requests a precise route. A day plan,
    # attractions or an arrival itinerary retains the itinerary branch.
    point_to_point = bool(re.search(r"从[^，,；;。！？!?\n]{1,40}(?:到|去|前往)", text))
    if point_to_point and not days and not re.search(r"景点|行程|游玩|旅游|游览|攻略", text):
        itinerary = False
    if itinerary:
        city = _city_hint(text)
        # A departure clause still helps the advice, but does not turn the
        # request into point-to-point navigation or imply current location.
        departure = re.search(r"从\s*([^，,；;。！？!?到去\n]{1,30})", text)
        origin = _clean_place(departure.group(1)) if departure else None
        destination = city or _itinerary_destination(text)
        return TravelRequest("itinerary", origin, destination, _origin_kind(origin), city, days, mode)

    # From A, [transport], to B. Never let a Chinese comma become part of B.
    match = re.search(r"从\s*([^，,；;。！？!?到去\n]{1,40})\s*"
                      r"(?:[，,]\s*(?:(?:乘坐?|坐)(?:高铁|火车|地铁|公交|汽车)[，,]?\s*)?)?"
                      r"(?:到|去|前往)\s*([^，,；;。！？!?\n]+)", text)
    origin = destination = None
    if match:
        origin, destination = _clean_place(match.group(1)), _clean_place(match.group(2))
    if not destination:
        direct = re.fullmatch(r'(?:请|帮我)?\s*(?:我(?:们)?(?:现在|今天|明天|后天)?(?:想|要|准备|打算|计划)?(?:要)?\s*)?'
                              r'(?:去|到|前往)\s*([^，,；;。！？!?\n]+)[。！？!?\s]*', re.split(_SEP, text, maxsplit=1)[0])
        if direct and not re.match(r'到(?:时候|时|现在|今天|明天|后天|周[一二三四五六日天])', text):
            destination = _clean_place(direct[1])
    if not destination:
        # A to B, with no 'from'. Require route language to avoid extracting a
        # relative-time phrase as a place in ordinary conversation.
        if _NAV.search(text):
            match = re.search(r"(?:^|[，,；;。])\s*([^，,；;。！？!?到去\n]{1,40})"
                              r"(?:到|去|前往)\s*([^，,；;。！？!?\n]+)", text)
            if match:
                origin, destination = _clean_place(match.group(1)), _clean_place(match.group(2))
    if not destination:
        match = re.search(r"(?:去|到|前往)\s*([^，,；;。！？!?\n]+)", text)
        if match and _NAV.search(text):
            destination = _clean_place(match.group(1))
    kind = "route" if destination or _NAV.search(text) else "unknown"
    scope = re.search(r"(?:^|[，,；;。])\s*在\s*([^，,；;。！？!?\s]{2,12}?)(?:市内|[，,；;。])", text)
    city = _clean_place(scope.group(1)) if scope else None
    return TravelRequest(kind, origin, destination, _origin_kind(origin), city, mode=mode)
