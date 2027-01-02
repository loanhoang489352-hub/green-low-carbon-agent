"""Private, local extraction of reviewable energy fields from a single image."""

import base64
from datetime import date, datetime
import hashlib
import io
import os
import re
import subprocess
import threading
from typing import Any, Dict, Iterable, List, Mapping, Optional, Tuple
import unicodedata
from pathlib import Path

from .base import BaseTool, ToolResult


MAX_BYTES = 1_400_000  # Fits the HTTP server's 2 MB JSON limit, including base64.
MAX_PIXELS = 8_000_000
_SLOTS = threading.BoundedSemaphore(2)

# Fixed program, no interpolated data. Only the sanitized raster goes through
# stdin, never a path, a command-line argument, an environment variable or disk.
_WIN_OCR = r"""
$ErrorActionPreference = 'Stop'
[Console]::OutputEncoding = [System.Text.UTF8Encoding]::new($false)
Add-Type -AssemblyName System.Runtime.WindowsRuntime
$null = [Windows.Media.Ocr.OcrEngine, Windows.Foundation, ContentType=WindowsRuntime]
$null = [Windows.Globalization.Language, Windows.Foundation, ContentType=WindowsRuntime]
$null = [Windows.Graphics.Imaging.BitmapDecoder, Windows.Foundation, ContentType=WindowsRuntime]
$null = [Windows.Graphics.Imaging.SoftwareBitmap, Windows.Foundation, ContentType=WindowsRuntime]
$null = [Windows.Media.Ocr.OcrResult, Windows.Foundation, ContentType=WindowsRuntime]
$asTask = [System.WindowsRuntimeSystemExtensions].GetMethods() | Where-Object {
    $_.Name -eq 'AsTask' -and $_.IsGenericMethod -and $_.GetParameters().Count -eq 1 -and
    $_.GetParameters()[0].ParameterType.Name -eq 'IAsyncOperation' + [char]96 + '1'
} | Select-Object -First 1
function Wait-OcrOperation($operation, $type) {
    $task = $asTask.MakeGenericMethod($type).Invoke($null, @($operation))
    return $task.GetAwaiter().GetResult()
}
$engine = [Windows.Media.Ocr.OcrEngine]::TryCreateFromLanguage([Windows.Globalization.Language]::new('zh-Hans-CN'))
if ($null -eq $engine) { exit 3 }
$stream = [System.IO.MemoryStream]::new()
[Console]::OpenStandardInput().CopyTo($stream)
$stream.Position = 0
$source = [System.IO.WindowsRuntimeStreamExtensions]::AsRandomAccessStream($stream)
$decoder = Wait-OcrOperation ([Windows.Graphics.Imaging.BitmapDecoder]::CreateAsync($source)) ([Windows.Graphics.Imaging.BitmapDecoder])
$bitmap = Wait-OcrOperation ($decoder.GetSoftwareBitmapAsync()) ([Windows.Graphics.Imaging.SoftwareBitmap])
$result = Wait-OcrOperation ($engine.RecognizeAsync($bitmap)) ([Windows.Media.Ocr.OcrResult])
foreach ($line in $result.Lines) { [Console]::WriteLine($line.Text) }
"""


def _recognize(raster: bytes) -> str:
    if os.name != "nt":
        raise OSError("Windows OCR unavailable")
    exe = Path(os.environ["SystemRoot"]) / "System32/WindowsPowerShell/v1.0/powershell.exe"
    proc = subprocess.run(
        [str(exe), "-NoLogo", "-NoProfile", "-NonInteractive", "-Command", _WIN_OCR],
        input=raster, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, timeout=12,
        creationflags=subprocess.CREATE_NO_WINDOW, check=True,
        env={k: os.environ[k] for k in ("SystemRoot", "WINDIR", "TEMP", "TMP", "USERPROFILE")
             if k in os.environ},
    )
    return proc.stdout.decode("utf-8", errors="replace")


def _raster(value: str) -> bytes:
    """Reject oversized, animated or malformed uploads before passing pixels to OCR."""
    from PIL import Image, ImageOps

    if not isinstance(value, str) or not value or len(value) > 4 * ((MAX_BYTES + 2) // 3) + 32:
        raise ValueError
    value = re.sub(r"^data:image/(?:jpeg|png);base64,", "", value)
    raw = base64.b64decode(value, validate=True)
    if len(raw) > MAX_BYTES:
        raise ValueError
    try:
        with Image.open(io.BytesIO(raw), formats=("JPEG", "PNG")) as photo:
            if (photo.width * photo.height > MAX_PIXELS or max(photo.size) > 8192
                    or min(photo.size) < 32 or getattr(photo, "is_animated", False)):
                raise ValueError
            image = ImageOps.exif_transpose(photo).convert("RGB")
            image.thumbnail((2400, 2400))
            image.info.clear()
            output = io.BytesIO()
            image.save(output, format="BMP")
            return output.getvalue()
    except (Image.DecompressionBombError, OSError, SyntaxError, OverflowError) as exc:
        raise ValueError from exc


DEFAULT_CONFIDENCE_THRESHOLD = 0.90

_KWH = r"kwh|千瓦时|干瓦时|度"
_FIELDS = (
    ("monthly_kwh", "月用电量", r"(?:本月|当月|本期|月度|合计|总)?(?:用电量(?:合计)?|电量合计)|(?:本月|当月|本期|总)电量", _KWH),
    ("monthly_electricity_bill", "月电费", r"(?:本月|当月|本期|应缴|应付|合计|总)?电费(?:合计|金额|总额)?", "元"),
    ("peak_kwh", "峰时电量", r"(?:高峰|峰)(?:段|时段|时)?用?电量", _KWH),
    ("offpeak_kwh", "谷时电量", r"(?:低谷|谷)(?:段|时段|时)?用?电量", _KWH),
    ("peak_pct", "峰时占比", r"(?:高峰|峰)(?:段|时段|时)?(?:用?电量)?占比", "%"),
    ("offpeak_pct", "谷时占比", r"(?:低谷|谷)(?:段|时段|时)?(?:用?电量)?占比", "%"),
    ("rated_power_w", "额定功率", r"额定(?:输入|消耗|制冷输入|制热输入)?功率", r"(?:kw|千瓦|w|瓦)(?!h|时)"),
)

_DATE_TOKEN = r"(\d{4})[年./-](\d{1,2})[月./-](\d{1,2})日?"
_PERIOD_RANGE_RE = re.compile(
    rf"(?:抄表(?:周期|起止|日期|时间)|计费(?:周期|起止)|用电(?:周期|起止)|账期)[:：=]?\n?"
    rf"{_DATE_TOKEN}(?:至|到|~|—|–|-){_DATE_TOKEN}"
)
_GENERIC_RANGE_RE = re.compile(rf"{_DATE_TOKEN}(?:至|到|~|—|–){_DATE_TOKEN}")
_INVOICE_DATE_RE = re.compile(
    rf"(?:开票日期|出账日期|账单日期|制单日期|发行日期)[:：=]?\n?{_DATE_TOKEN}"
)
_YEAR_MONTH_ONLY_RE = re.compile(r"(\d{4})年(\d{1,2})月(?!\d|日)")
_METER_ID_RE = re.compile(r"(?:户号|表号|电表(?:编号|号)|计量点(?:编号|号))[:：=]?\n?([a-z0-9_-]{4,32})")
_ESTIMATED_RE = re.compile(r"估抄|预估|估算|推算")
_ACTUAL_RE = re.compile(r"实抄|实际抄表|自动抄表|远传抄表|智能表实抄")
_NET_METER_RE = re.compile(r"净计量|余电上网|光伏并网|双向表|净电量")


def _safe_iso_date(year: str, month: str, day: str) -> Optional[str]:
    try:
        return date(int(year), int(month), int(day)).isoformat()
    except ValueError:
        return None


def _parse_iso_dt(value: Any) -> Optional[datetime]:
    if not isinstance(value, str) or not value.strip():
        return None
    text = value.strip()
    norm = text[:-1] + "+00:00" if text.endswith("Z") else text
    try:
        if "T" in norm or " " in norm:
            return datetime.fromisoformat(norm)
        d = date.fromisoformat(norm)
        return datetime(d.year, d.month, d.day)
    except ValueError:
        return None


def _anonymize_meter_id(raw_meter_id: Optional[str]) -> str:
    if not raw_meter_id or not str(raw_meter_id).strip():
        return "meter-unidentified"
    digest = hashlib.sha256(str(raw_meter_id).strip().encode("utf-8")).hexdigest()[:8]
    return f"meter-{digest}"


def _detect_periods_overlap(
    start: Optional[str],
    end: Optional[str],
    meter_alias: Optional[str],
    existing_periods: Optional[Iterable[Mapping[str, Any]]],
) -> bool:
    if not existing_periods:
        return False
    s_dt = _parse_iso_dt(start)
    e_dt = _parse_iso_dt(end)
    if s_dt is None or e_dt is None or e_dt <= s_dt:
        return False
    for other in existing_periods:
        if not isinstance(other, Mapping):
            continue
        other_meter = other.get("meter_alias")
        if meter_alias and other_meter and str(meter_alias) != str(other_meter):
            continue
        o_s = _parse_iso_dt(other.get("start"))
        o_e = _parse_iso_dt(other.get("end"))
        if o_s is None or o_e is None or o_e <= o_s:
            continue
        if s_dt < o_e and o_s < e_dt:
            return True
    return False


def validate_candidate_bill(
    candidate: Mapping[str, Any],
    *,
    existing_periods: Optional[Iterable[Mapping[str, Any]]] = None,
    confidence_threshold: float = DEFAULT_CONFIDENCE_THRESHOLD,
) -> Dict[str, Any]:
    """Validate an OCR or manually corrected bill candidate before comparison.

    Never fabricates missing readings/periods and nulls low-confidence fields
    for accounting when below ``confidence_threshold``.
    """
    if not isinstance(candidate, Mapping):
        raise ValueError("candidate must be a mapping")

    raw_conf = candidate.get("field_confidences")
    field_confidences: Dict[str, float] = {}
    if isinstance(raw_conf, Mapping):
        for k, v in raw_conf.items():
            if isinstance(v, (int, float)) and not isinstance(v, bool):
                field_confidences[str(k)] = max(0.0, min(1.0, float(v)))

    ambiguous_fields = set(
        str(x) for x in (candidate.get("ambiguous_fields") or []) if isinstance(x, str)
    )
    low_confidence_fields: List[str] = [
        k for k, score in field_confidences.items() if score < confidence_threshold
    ]

    meter_alias = str(candidate.get("meter_alias") or "meter-unidentified").strip()
    read_type = str(candidate.get("read_type") or "unknown").strip()
    if read_type not in {"actual", "estimated", "unknown", "meter_replaced"}:
        read_type = "unknown"
    measurement_scope = str(candidate.get("measurement_scope") or "grid_import").strip()
    if measurement_scope not in {"grid_import", "net_meter"}:
        measurement_scope = "grid_import"

    estimated_read_notice = (
        "检测到估抄读数，暂不代表实际用电量，请以实抄账单核对后再用于节能评估。"
        if read_type == "estimated"
        else None
    )

    energy_kwh = candidate.get("energy_kwh", candidate.get("monthly_kwh"))
    billed_amount = candidate.get("billed_amount_cny", candidate.get("monthly_electricity_bill"))
    peak_kwh = candidate.get("peak_kwh")
    valley_kwh = candidate.get("valley_kwh", candidate.get("offpeak_kwh"))
    start_reading = candidate.get("start_reading")
    end_reading = candidate.get("end_reading")

    def _trusted(field_key: str, val: Any, aliases: Tuple[str, ...] = ()) -> Any:
        keys = (field_key, *aliases)
        if any(k in ambiguous_fields for k in keys):
            return None
        for k in keys:
            if k in field_confidences and field_confidences[k] < confidence_threshold:
                return None
        return val

    trusted_energy = _trusted("energy_kwh", energy_kwh, ("monthly_kwh",))
    trusted_billed = _trusted("billed_amount_cny", billed_amount, ("monthly_electricity_bill",))
    trusted_peak = _trusted("peak_kwh", peak_kwh)
    trusted_valley = _trusted("valley_kwh", valley_kwh, ("offpeak_kwh",))
    trusted_start_reading = _trusted("start_reading", start_reading)
    trusted_end_reading = _trusted("end_reading", end_reading)

    start = candidate.get("start")
    end = candidate.get("end")
    invoice_date = candidate.get("invoice_date")
    s_dt = _parse_iso_dt(start)
    e_dt = _parse_iso_dt(end)

    invalid_period = False
    ambiguous_date = False
    days: Optional[int] = None
    if s_dt is not None and e_dt is not None:
        if e_dt <= s_dt:
            invalid_period = True
            ambiguous_date = True
        else:
            days = int((e_dt - s_dt).total_seconds() // 86400)
    else:
        ambiguous_date = True

    overlap_detected = _detect_periods_overlap(start, end, meter_alias, existing_periods)

    tou_exceeds_total = False
    if (
        isinstance(energy_kwh, (int, float))
        and not isinstance(energy_kwh, bool)
        and measurement_scope != "net_meter"
    ):
        p_val = float(peak_kwh) if isinstance(peak_kwh, (int, float)) and not isinstance(peak_kwh, bool) else 0.0
        v_val = float(valley_kwh) if isinstance(valley_kwh, (int, float)) and not isinstance(valley_kwh, bool) else 0.0
        if p_val + v_val > float(energy_kwh) + 1e-6:
            tou_exceeds_total = True

    tou_accounting_available = (
        isinstance(trusted_peak, (int, float))
        and not isinstance(trusted_peak, bool)
        and isinstance(trusted_valley, (int, float))
        and not isinstance(trusted_valley, bool)
        and not tou_exceeds_total
    )

    missing_fields: List[str] = []
    if trusted_energy is None:
        missing_fields.append("monthly_kwh")
    if s_dt is None:
        missing_fields.append("billing_period_start")
    if e_dt is None:
        missing_fields.append("billing_period_end")

    review_reasons: List[str] = []
    if missing_fields:
        review_reasons.append("missing_required_fields")
    if low_confidence_fields:
        review_reasons.append("low_confidence_fields")
    if ambiguous_fields:
        review_reasons.append("ambiguous_fields")
    if ambiguous_date:
        review_reasons.append("invoice_date_only" if invoice_date and (s_dt is None or e_dt is None) else "ambiguous_date")
    if invalid_period:
        review_reasons.append("invalid_period")
    if overlap_detected:
        review_reasons.append("overlap_detected")
    if tou_exceeds_total:
        review_reasons.append("tou_exceeds_total")
    if read_type == "estimated":
        review_reasons.append("estimated_read")

    requires_manual_review = bool(review_reasons)

    return {
        "meter_alias": meter_alias,
        "read_type": read_type,
        "measurement_scope": measurement_scope,
        "estimated_read_notice": estimated_read_notice,
        "confidence_threshold": confidence_threshold,
        "field_confidences": field_confidences,
        "low_confidence_fields": list(dict.fromkeys(low_confidence_fields)),
        "missing_fields": missing_fields,
        "requires_manual_review": requires_manual_review,
        "tou_accounting_available": tou_accounting_available,
        "billing_period": {
            "start": start if s_dt is not None else None,
            "end": end if e_dt is not None else None,
            "days": days,
            "invoice_date": invoice_date,
        },
        "accounting_fields": {
            "energy_kwh": trusted_energy,
            "billed_amount_cny": trusted_billed,
            "peak_kwh": None if tou_exceeds_total else trusted_peak,
            "valley_kwh": None if tou_exceeds_total else trusted_valley,
            "start_reading": trusted_start_reading,
            "end_reading": trusted_end_reading,
        },
        "validation_flags": {
            "overlap_detected": overlap_detected,
            "tou_exceeds_total": tou_exceeds_total,
            "ambiguous_date": ambiguous_date,
            "invalid_period": invalid_period,
            "review_reasons": list(dict.fromkeys(review_reasons)),
        },
    }


def parse_fields(
    text: str,
    *,
    existing_periods: Optional[Iterable[Mapping[str, Any]]] = None,
    confidence_threshold: float = DEFAULT_CONFIDENCE_THRESHOLD,
) -> dict:
    """Keep only identified measurements. Do not echo addresses or account numbers."""
    text = unicodedata.normalize("NFKC", text[:16000]).lower()
    text = re.sub(r"[^\S\n]+", "", text)
    text = re.sub(r"(?<=\d)[·。](?=\d)", ".", text)
    text = re.sub(r"(?<=\d)(千瓦时|干瓦时|元|度|瓦|级)(?=[\u4e00-\u9fff])", r"\1\n", text)
    fields: Dict[str, Any] = {}
    warnings: List[str] = []
    field_confidences: Dict[str, float] = {}
    multiple_values_conflict = False

    for key, title, label, unit in _FIELDS:
        # Require both a nearby label and a unit, either in the table heading
        # or after the value. Never treat raw unidentified digits as readings.
        pattern = (rf"(?<![\u4e00-\u9fff])(?:{label})(?:[:=]|为)?"
                   rf"(?:\(?({unit})\)?:?)?\n?([0-9]{{1,6}}(?:\.[0-9]{{1,4}})?)(?![0-9.,])"
                   rf"({unit})?")
        values = set()
        for prefix, number, suffix in re.findall(pattern, text):
            if not (prefix or suffix) or (prefix and suffix and prefix != suffix):
                continue
            value = float(number)
            if (prefix or suffix) in {"kw", "千瓦"}:
                value = round(value * 1000, 4)
            if (key.endswith("_pct") and value > 100) or (key == "rated_power_w" and not 0 < value <= 100000):
                warnings.append(f"{title}超出范围，请核对原图。")
                continue
            values.add(value)
        if len(values) == 1:
            fields[key] = values.pop()
            field_confidences[key] = 0.94
        elif values:
            multiple_values_conflict = True
            field_confidences[key] = 0.40
            warnings.append(f"{title}出现多个数值，请手动核对。")

    grades = set(re.findall(r"能[效耗]等级:?\n?([一二三四五1-5])(?!\d)", text))
    grades.update(re.findall(r"(?<!\d)([一二三四五1-5])级\n?能效", text))
    grades = {int(v) if v.isdigit() else "一二三四五".index(v) + 1 for v in grades}
    if len(grades) == 1:
        fields["efficiency_grade"] = grades.pop()
        field_confidences["efficiency_grade"] = 0.95
    devices = [item for item in ("空调", "冰箱", "洗衣机", "热水器", "电视机", "电饭锅") if item in text]
    if len(devices) == 1 and ("efficiency_grade" in fields or "rated_power_w" in fields):
        fields["appliance"] = devices[0]
        field_confidences["appliance"] = 0.95

    tou_exceeds_total = False
    total = fields.get("monthly_kwh")
    periods = ("peak", "offpeak")
    if total is not None and sum(fields.get(f"{p}_kwh", 0) for p in periods) > total + 1e-6:
        tou_exceeds_total = True
        warnings.append("分时电量超过总量，未换算占比，请核对。")
        for p in periods:
            fields.pop(f"{p}_pct", None)
            if f"{p}_kwh" in field_confidences:
                field_confidences[f"{p}_kwh"] = min(field_confidences[f"{p}_kwh"], 0.45)
    elif total:
        for p in periods:
            if f"{p}_kwh" in fields:
                pct = round(fields[f"{p}_kwh"] / total * 100, 2)
                key = f"{p}_pct"
                if key in fields and abs(fields[key] - pct) > 0.5:
                    warnings.append("分时占比与电量不一致，请核对。")
                    fields.pop(key)
                    field_confidences[key] = 0.45
                else:
                    fields[key] = pct
                    field_confidences[key] = 0.92
    if sum(fields.get(f"{p}_pct", 0) for p in periods) > 100.01:
        warnings.append("峰谷占比合计超过 100%，请核对。")
        for p in periods:
            fields.pop(f"{p}_pct", None)
            field_confidences[f"{p}_pct"] = 0.40
    if not fields:
        warnings.append("未识别到可核对的字段。请裁剪至清晰的数值与单位，或手动填写。")

    # B01 metadata extraction (strictly anonymized; never echo raw account/meter IDs).
    meter_match = _METER_ID_RE.search(text)
    meter_alias = _anonymize_meter_id(meter_match.group(1) if meter_match else None)

    if _ESTIMATED_RE.search(text):
        read_type = "estimated"
    elif _ACTUAL_RE.search(text):
        read_type = "actual"
    else:
        read_type = "unknown"

    measurement_scope = "net_meter" if _NET_METER_RE.search(text) else "grid_import"
    estimated_read_notice = (
        "检测到估抄读数，暂不代表实际用电量，请以实抄账单核对后再用于节能评估。"
        if read_type == "estimated"
        else None
    )

    # Billing period extraction: NEVER treat invoice date as usage period!
    invoice_match = _INVOICE_DATE_RE.search(text)
    invoice_date = _safe_iso_date(*invoice_match.groups()) if invoice_match else None

    explicit_ranges = _PERIOD_RANGE_RE.findall(text)
    if not explicit_ranges:
        explicit_ranges = _GENERIC_RANGE_RE.findall(text)

    parsed_ranges: List[Tuple[str, str]] = []
    for y1, m1, d1, y2, m2, d2 in explicit_ranges:
        s_iso = _safe_iso_date(y1, m1, d1)
        e_iso = _safe_iso_date(y2, m2, d2)
        if s_iso and e_iso:
            parsed_ranges.append((s_iso, e_iso))

    unique_ranges = list(dict.fromkeys(parsed_ranges))
    period_start: Optional[str] = None
    period_end: Optional[str] = None
    period_days: Optional[int] = None
    invalid_period = False
    ambiguous_date = False
    date_status = "missing"
    overlap_detected = False

    if len(unique_ranges) == 1:
        period_start, period_end = unique_ranges[0]
        s_dt = _parse_iso_dt(period_start)
        e_dt = _parse_iso_dt(period_end)
        if s_dt is not None and e_dt is not None and e_dt > s_dt:
            period_days = int((e_dt - s_dt).total_seconds() // 86400)
            date_status = "explicit_period"
            field_confidences["billing_period_start"] = 0.94
            field_confidences["billing_period_end"] = 0.94
        else:
            invalid_period = True
            ambiguous_date = True
            date_status = "ambiguous"
            field_confidences["billing_period_start"] = 0.35
            field_confidences["billing_period_end"] = 0.35
    elif len(unique_ranges) > 1:
        ambiguous_date = True
        date_status = "ambiguous"
        field_confidences["billing_period_start"] = 0.40
        field_confidences["billing_period_end"] = 0.40
        # Check if multiple ranges in the same document overlap.
        for idx, (s1, e1) in enumerate(unique_ranges):
            if _detect_periods_overlap(s1, e1, None, [{"start": s2, "end": e2} for s2, e2 in unique_ranges[idx + 1:]]):
                overlap_detected = True
                break
    elif invoice_date is not None:
        ambiguous_date = True
        date_status = "invoice_date_only"
    elif _YEAR_MONTH_ONLY_RE.search(text):
        ambiguous_date = True
        date_status = "ambiguous"

    if not overlap_detected and period_start and period_end and not invalid_period:
        overlap_detected = _detect_periods_overlap(period_start, period_end, meter_alias, existing_periods)

    is_label_only = (
        any(k in fields for k in ("efficiency_grade", "rated_power_w", "appliance"))
        and not any(k in fields for k in ("monthly_kwh", "monthly_electricity_bill", "peak_kwh", "offpeak_kwh"))
        and invoice_date is None
        and not unique_ranges
    )

    missing_fields: List[str] = []
    if is_label_only:
        for req in ("appliance", "efficiency_grade", "rated_power_w"):
            if req not in fields:
                missing_fields.append(req)
    else:
        if "monthly_kwh" not in fields:
            missing_fields.append("monthly_kwh")
        if period_start is None:
            missing_fields.append("billing_period_start")
        if period_end is None:
            missing_fields.append("billing_period_end")

    low_confidence_fields = [
        k for k, score in field_confidences.items() if score < confidence_threshold
    ]

    review_reasons: List[str] = []
    if missing_fields:
        review_reasons.append("missing_required_fields")
    if low_confidence_fields:
        review_reasons.append("low_confidence_fields")
    if ambiguous_date and not is_label_only:
        review_reasons.append(date_status if date_status in {"invoice_date_only", "ambiguous"} else "ambiguous_date")
    if invalid_period:
        review_reasons.append("invalid_period")
    if overlap_detected:
        review_reasons.append("overlap_detected")
    if tou_exceeds_total:
        review_reasons.append("tou_exceeds_total")
    if multiple_values_conflict:
        review_reasons.append("multiple_values_conflict")
    if read_type == "estimated":
        review_reasons.append("estimated_read")
    if warnings:
        review_reasons.append("parser_warnings")

    requires_manual_review = bool(review_reasons)
    tou_accounting_available = (
        "peak_kwh" in fields
        and "offpeak_kwh" in fields
        and not tou_exceeds_total
        and field_confidences.get("peak_kwh", 0.0) >= confidence_threshold
        and field_confidences.get("offpeak_kwh", 0.0) >= confidence_threshold
    )

    return {
        "fields": fields,
        "warnings": list(dict.fromkeys(warnings)),
        "requires_confirmation": True,
        "confidence_threshold": confidence_threshold,
        "field_confidences": field_confidences,
        "low_confidence_fields": low_confidence_fields,
        "missing_fields": missing_fields,
        "requires_manual_review": requires_manual_review,
        "tou_accounting_available": tou_accounting_available,
        "meter_alias": meter_alias,
        "read_type": read_type,
        "measurement_scope": measurement_scope,
        "estimated_read_notice": estimated_read_notice,
        "billing_period": {
            "start": period_start,
            "end": period_end,
            "days": period_days,
            "invoice_date": invoice_date,
            "date_status": date_status,
        },
        "validation_flags": {
            "overlap_detected": overlap_detected,
            "tou_exceeds_total": tou_exceeds_total,
            "ambiguous_date": ambiguous_date and not is_label_only,
            "multiple_values_conflict": multiple_values_conflict,
            "invalid_period": invalid_period,
            "review_reasons": list(dict.fromkeys(review_reasons)),
        },
    }


class BillAndLabelOCRTool(BaseTool):
    name = "bill_and_label_ocr"
    description = "本机识别电费单或家电能效标识照片，仅供用户核对。请从家庭节能页上传，不在聊天中索要图片编码。"
    parameters = [
        {"name": "image_base64", "type": "string", "required": True,
         "description": "用户在节能页提交的 JPEG/PNG 图片，最大 1.4 MB。禁止文件路径和网址。"}
    ]

    def execute(self, **kwargs) -> ToolResult:
        if not _SLOTS.acquire(blocking=False):
            return ToolResult(False, error="识别繁忙，请稍后再试。", metadata={"code": "RATE_LIMITED"})
        try:
            try:
                raster = _raster(kwargs.get("image_base64"))
            except ValueError:
                return ToolResult(False, error="请上传 1.4 MB 以内、最多 800 万像素的单张 JPEG 或 PNG。",
                                  metadata={"code": "VALIDATION"})
            return ToolResult(True, data=parse_fields(_recognize(raster)))
        except subprocess.TimeoutExpired:
            return ToolResult(False, error="识别超时，请裁剪图片后再试。", metadata={"code": "TIMEOUT"})
        except (OSError, KeyError, ImportError, subprocess.CalledProcessError):
            return ToolResult(False, error="本机中文识别暂不可用，请手动填写。", metadata={"code": "DEPENDENCY_DOWN"})
        finally:
            _SLOTS.release()
