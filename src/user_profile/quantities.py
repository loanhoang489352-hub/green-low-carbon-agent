"""Strict spoken CNY amounts; no inference about ownership or billing period.

Callers supply the evidence and slot boundaries. Whole expressions must parse,
so a price with another unit, a range or trailing advice is never truncated.
"""
from decimal import Decimal, InvalidOperation
import re


_DIGITS = {character: value for value, characters in enumerate(
    ('零〇', '一', '二两', '三', '四', '五', '六', '七', '八', '九')) for character in characters}
_TOKEN = r'(?:[0-9]+(?:\.[0-9]+)?|[零〇一二两三四五六七八九十百千]+(?:点[零〇一二三四五六七八九]+)?)'
_DIGIT = r'[0-9零〇一二两三四五六七八九]'
_PER_M3 = r'(?:每吨水?|一吨水?|每立方米水?|一立方米水?|每立方水?|每方水?|一方水?|/\s*(?:吨|立方米|方|m³|m3))'
_PREFIX = re.compile(r'^(?:我家|我们家|家里|家中|我的|我(?=每月|每个月)|现在|目前|的|大概|大约|约|差不多|一般|平均|是|为|[：:\s])+')


def _integer(text):
    if re.fullmatch(r'[0-9]+', text):
        return int(text)
    if len(text) == 1:
        return _DIGITS.get(text, 10 if text == '十' else None)
    total, pending, previous_unit, zero = 0, None, 10000, False
    for character in text:
        if character in _DIGITS:
            digit = _DIGITS[character]
            if digit == 0:
                if pending is not None or zero or previous_unit == 10000:
                    return None
                zero = True
            elif pending is not None:
                return None  # e.g. 三四 is a range, not thirty-four.
            else:
                pending = digit
            continue
        unit = {'十': 10, '百': 100, '千': 1000}.get(character)
        if unit is None or unit >= previous_unit:
            return None
        if pending is None:
            if not (unit == 10 and previous_unit == 10000 and total == 0):
                return None
            pending = 1
        total += pending * unit
        pending, previous_unit, zero = None, unit, False
    if zero and pending is None:
        return None
    if pending is not None:
        # 一百二 has two common readings; require 一百二十 or 一百零二.
        if previous_unit > 10 and previous_unit != 10000 and not zero:
            return None
        total += pending
    return total


def _number(text):
    try:
        if re.fullmatch(r'[0-9]+(?:\.[0-9]+)?', text):
            return Decimal(text)
        whole, separator, fraction = text.partition('点')
        integer = _integer(whole)
        if integer is None:
            return None
        if not separator:
            return Decimal(integer)
        if not fraction or any(character not in _DIGITS for character in fraction):
            return None
        return Decimal(str(integer) + '.' + ''.join(str(_DIGITS[character]) for character in fraction))
    except (InvalidOperation, ValueError):
        return None


def parse_cny_amount(text, *, allow_bare=False):
    """Parse one complete amount, including 两元八/两角八分; return None on ambiguity."""
    value = re.sub(r'\s+', '', text or '')
    value = re.sub(r'^人民币', '', value)
    full = re.fullmatch(r'(' + _TOKEN + r')(?:元|块钱|块)(.*)', value)
    if full:
        whole = _number(full[1])
        tail = full[2]
        if whole is None:
            return None
        if not tail or tail in ('整', '正'):
            return float(whole)
        # A decimal already contains the fractional part.
        if whole != whole.to_integral_value():
            return None
        jiao_fen = re.fullmatch(r'(' + _DIGIT + r')(?:角|毛)(?:(' + _DIGIT + r')分)?', tail)
        fen_only = re.fullmatch(r'[零〇0]?(' + _DIGIT + r')分', tail)
        if jiao_fen:
            fraction = _number(jiao_fen[1]) / 10
            if jiao_fen[2]:
                fraction += _number(jiao_fen[2]) / 100
        elif fen_only:
            fraction = _number(fen_only[1]) / 100
        elif re.fullmatch(_DIGIT, tail):
            fraction = _number(tail) / 10
        else:
            return None
        return float(whole + fraction)
    fraction = re.fullmatch(r'(' + _DIGIT + r')(?:角|毛)(?:(' + _DIGIT + r')分)?', value)
    if fraction:
        return float(_number(fraction[1]) / 10 + (_number(fraction[2]) / 100 if fraction[2] else 0))
    fraction = re.fullmatch(r'(' + _DIGIT + r')分', value)
    if fraction:
        return float(_number(fraction[1]) / 100)
    if allow_bare and re.fullmatch(_TOKEN, value):
        number = _number(value)
        return float(number) if number is not None else None
    return None


def _trim(text, labels):
    value = (text or '').strip()
    while True:
        previous = value
        value = _PREFIX.sub('', value)
        value = re.sub(r'^(?:' + labels + r')', '', value)
        if value == previous:
            break
    return re.sub(r'(?:左右|上下|吧)?[。！!\s]*$', '', value).strip()


def has_water_price_unit(text):
    return bool(re.search(_PER_M3, text or '', re.IGNORECASE))


def parse_water_price(text, *, allow_bare=False):
    value = _trim(text, r'自来水价|水价')
    unit_count = len(re.findall(_PER_M3, value, re.IGNORECASE))
    if unit_count > 1 or (not unit_count and not allow_bare):
        return None
    if unit_count:
        value = re.sub(r'^' + _PER_M3, '', value, flags=re.IGNORECASE)
        value = re.sub(_PER_M3 + r'$', '', value, flags=re.IGNORECASE)
    amount = parse_cny_amount(_trim(value, r'水价'), allow_bare=allow_bare)
    return amount if amount is not None and 0 < amount <= 100 else None


def parse_monthly_bill(text, field, *, allow_bare=False):
    label = {'monthly_electricity_bill': '电费', 'monthly_water_bill': '水费',
             'monthly_gas_bill': '燃气费|煤气费'}.get(field)
    if not label:
        return None
    value = _trim(text, r'每个月|每月|月|' + label)
    value = re.sub(r'/\s*月$', '', value)
    amount = parse_cny_amount(value, allow_bare=allow_bare)
    return amount if amount is not None and 0 <= amount <= 5000 else None
