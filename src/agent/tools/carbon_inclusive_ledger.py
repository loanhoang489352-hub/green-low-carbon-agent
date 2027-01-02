"""Offline, one-to-one reconciliation of self-reported activities and receipts."""
from decimal import Decimal
import math
from typing import Any, Dict, Optional, Set, Tuple

from ._lifestyle_inputs import (
    LifestyleCalculator, fields, label, number, parameter, rows, short_id, unique_rows,
)


_METHODS = {
    "北京": "https://sthjj.beijing.gov.cn/bjhrb/resource/cms/article/679767/543356696/2024071011282531431.pdf",
    "上海": "https://sthj.sh.gov.cn/cmsres/f1/f142ce9aaa0c45afad69f0fdeba432f1/7644164675a180f6ed60896c8ecd6389.pdf",
    "广东": "https://gdee.gd.gov.cn/attachment/0/373/373308/2507993.pdf",
}
_SH_POINTS = "https://sthj.sh.gov.cn/hbzhywpt1098/ydqhbh/tph/20241030/a0fd51d73510459e8211da564ce271f5.html"
_BIKES = {
    "上海": (Decimal("98") * Decimal("0.95"), "SHCER02020032026I 共享单车，98 g/km × 95%"),
    "广东": (Decimal("46.3") * Decimal("0.90") * Decimal("0.95"),
           "2019001-V01 试点地区人力租赁车历史缺省值，46.3 g/km × 90% × 95%"),
}
_DEFAULT_PRECISION = Decimal("0.95")
_VOUCHER_STATUSES = frozenset({"points", "user_uploaded", "official_verified"})
_METHOD_VERSIONS = {
    ("上海", "shared_bike"): "SHCER02020032026I",
    ("广东", "shared_bike"): "2019001-V01",
    ("北京", "shared_bike"): "DB11/T 3043-2024",
}
_KINDS = ("shared_bike", "cycling", "metro", "bus", "walking", "electricity_saved")


def _validate_precision(precision: Optional[float]) -> Tuple[Decimal, bool]:
    if precision is None:
        return _DEFAULT_PRECISION, True
    if isinstance(precision, bool) or not isinstance(precision, (int, float)):
        raise ValueError("precision 必须为 (0, 1] 之间的有限数字")
    if not math.isfinite(precision) or not (0 < precision <= 1):
        raise ValueError("precision 必须为 (0, 1] 之间的有限数字")
    return Decimal(str(precision)), False


def _effective_voucher_status(voucher_status: str, platform_connected: bool) -> Tuple[str, bool]:
    if not isinstance(voucher_status, str) or voucher_status not in _VOUCHER_STATUSES:
        raise ValueError(f"voucher_status 仅支持 {sorted(_VOUCHER_STATUSES)}")
    if not isinstance(platform_connected, bool):
        raise ValueError("platform_connected 必须为布尔值")
    if not platform_connected and voucher_status == "official_verified":
        return "user_uploaded", True
    return voucher_status, False


def _classify_delta_source(
    estimated_g: Optional[Decimal],
    delta_g: Optional[Decimal],
) -> str:
    if estimated_g is None or delta_g is None:
        return "missing_regional_factor"
    if delta_g == 0:
        return "exact_match"
    if abs(delta_g) <= Decimal("5") or (estimated_g > 0 and abs(delta_g) / estimated_g <= Decimal("0.05")):
        return "methodology_rounding_or_precision"
    return "activity_or_parameter_discrepancy"


def reconcile_local_voucher(
    *,
    region: str,
    kind: str,
    quantity: float,
    voucher_grams: float,
    platform_code: str,
    order_alias: str,
    method_version: Optional[str] = None,
    precision: Optional[float] = None,
    voucher_status: str = "user_uploaded",
    platform_connected: bool = False,
    points: Optional[float] = None,
    factor_g: Optional[float] = None,
    source: Optional[str] = None,
    seen_orders: Optional[Set[Tuple[str, str]]] = None,
) -> Dict[str, Any]:
    """Reconcile a local carbon-inclusive voucher against regional methodology (C04).

    Guarantees:
    - Missing precision defaults to 0.95 (Shanghai shared-bike 5% deduction).
    - Duplicate imports with the same (platform_code, order_alias) add 0 new credit.
    - When platform_connected=False, voucher_status is NEVER 'official_verified'
      (downgraded to 'user_uploaded' for local reconciliation only).
    """
    region_clean = label(region, "region")
    if region_clean not in _METHODS:
        raise ValueError("仅支持北京、上海或广东，请按地区分别核对")
    if kind not in _KINDS:
        raise ValueError("请核实活动类型")
    qty = number(quantity, "quantity", positive=True)
    voucher_g = number(voucher_grams, "voucher_grams")
    platform_clean = short_id(platform_code)
    order_clean = short_id(order_alias)
    points_dec = number(points, "points") if points is not None else None
    precision_dec, precision_defaulted = _validate_precision(precision)
    eff_status, status_downgraded = _effective_voucher_status(voucher_status, platform_connected)

    resolved_method_version = (
        label(method_version, "method_version", 64)
        if method_version is not None
        else _METHOD_VERSIONS.get((region_clean, kind))
    )

    # Determine base factor (g per unit before precision adjustment) and estimated grams.
    if factor_g is not None or source is not None:
        base_factor_g = number(factor_g, "factor_g", positive=True)
        resolved_source = label(source, "source", 240)
        estimated_g: Optional[Decimal] = qty * base_factor_g * precision_dec
        rule = "用户口径，待核对"
    elif region_clean == "上海" and kind == "shared_bike":
        base_factor_g = Decimal("98")
        resolved_source = _METHODS["上海"]
        estimated_g = qty * base_factor_g * precision_dec
        rule = f"{resolved_method_version or 'SHCER02020032026I'} 共享单车，98 g/km × {float(precision_dec):.0%}"
    elif region_clean == "广东" and kind == "shared_bike":
        base_factor_g = Decimal("46.3") * Decimal("0.90")
        resolved_source = _METHODS["广东"]
        estimated_g = qty * base_factor_g * precision_dec
        rule = f"{resolved_method_version or '2019001-V01'} 试点地区人力租赁车历史缺省值，46.3 g/km × 90% × {float(precision_dec):.0%}"
    elif region_clean == "北京" and kind != "electricity_saved":
        base_factor_g = None
        resolved_source = _METHODS["北京"]
        estimated_g = None
        rule = "DB11/T 3043—2024 需另行发布的基准线与出行因子之差"
    else:
        base_factor_g = None
        resolved_source = None
        estimated_g = None
        rule = "缺该项目净减排因子和出处"

    delta_g = (voucher_g - estimated_g) if estimated_g is not None else None
    delta_source = _classify_delta_source(estimated_g, delta_g)

    order_key = (platform_clean, order_clean)
    duplicate = False
    if seen_orders is not None:
        if order_key in seen_orders:
            duplicate = True
        else:
            seen_orders.add(order_key)

    new_credit_g = Decimal("0") if duplicate else voucher_g
    new_credit_points = (
        Decimal("0")
        if duplicate
        else (points_dec if points_dec is not None else Decimal("0"))
    )

    notes = []
    if precision_defaulted:
        notes.append("未提供测量精度，按方法学缺省精度 0.95（扣减 5%）处理。")
    if status_downgraded:
        notes.append("未建立平台官方授权连接（platform_connected=False），凭证状态已降级为 user_uploaded，仅作本地对账。")
    if duplicate:
        notes.append("检测到重复导入（同一 platform_code 与 order_alias），新增抵扣为 0。")

    return {
        "region": region_clean,
        "kind": kind,
        "quantity": float(qty),
        "unit": "kWh" if kind == "electricity_saved" else "km",
        "platform_code": platform_clean,
        "order_alias": order_clean,
        "method_version": resolved_method_version,
        "precision": float(precision_dec),
        "precision_defaulted": precision_defaulted,
        "voucher_status": eff_status,
        "requested_voucher_status": voucher_status,
        "status_downgraded": status_downgraded,
        "platform_connected": platform_connected,
        "reconciliation_mode": "platform_authorized" if platform_connected else "local_only",
        "estimated_g": float(estimated_g) if estimated_g is not None else None,
        "estimated_co2_kg": float(estimated_g / Decimal("1000")) if estimated_g is not None else None,
        "voucher_g": float(voucher_g),
        "delta_g": float(delta_g) if delta_g is not None else None,
        "delta_source": delta_source,
        "duplicate": duplicate,
        "new_credit_g": float(new_credit_g),
        "new_credit_co2_kg": float(new_credit_g / Decimal("1000")),
        "reported_points": float(points_dec) if points_dec is not None else None,
        "new_credit_points": float(new_credit_points),
        "rule": rule,
        "source": resolved_source,
        "notes": notes,
    }


def _factor(row, region):
    if "source" in row or "factor_g" in row:
        return number(row.get("factor_g"), "factor_g", positive=True), "用户口径，待核对", label(
            row.get("source"), "source", 240)
    if row["kind"] == "shared_bike" and region in _BIKES:
        return *_BIKES[region], _METHODS[region]
    if region == "北京" and row["kind"] != "electricity_saved":
        return None, "DB11/T 3043—2024 需另行发布的基准线与出行因子之差", _METHODS[region]
    return None, "缺该项目净减排因子和出处", None


_RECEIPT_ALLOWED_FIELDS = {
    "id", "activity_id", "grams", "points", "region",
    "platform_code", "order_alias", "method_version",
    "precision", "voucher_status", "platform_connected",
}


def _receipt_index(records, region):
    result = {}
    for key, row in records.items():
        fields(row, _RECEIPT_ALLOWED_FIELDS)
        if row.get("region", region) != region:
            raise ValueError("凭证与对账地区不一致")
        activity_id = short_id(row.get("activity_id"))
        if activity_id in result:
            raise ValueError("同一行为关联多张凭证，请核实后按一笔一证导入")
        grams = number(row.get("grams"), "grams")
        points = number(row["points"], "points") if "points" in row else None
        extra = {}
        if "platform_code" in row:
            extra["platform_code"] = short_id(row["platform_code"])
        if "order_alias" in row:
            extra["order_alias"] = short_id(row["order_alias"])
        if "method_version" in row:
            extra["method_version"] = label(row["method_version"], "method_version", 64)
        if "precision" in row:
            prec_dec, _ = _validate_precision(row["precision"])
            extra["precision"] = float(prec_dec)
        if "voucher_status" in row or "platform_connected" in row:
            p_conn = row.get("platform_connected", False)
            req_status = row.get("voucher_status", "user_uploaded")
            eff_status, downgraded = _effective_voucher_status(req_status, p_conn)
            extra["voucher_status"] = eff_status
            extra["platform_connected"] = p_conn
            extra["status_downgraded"] = downgraded
        result[activity_id] = (key, grams, points, extra)
    return result


class CarbonInclusiveLedgerTool(LifestyleCalculator):
    name = "carbon_inclusive_ledger"
    description = "按北京、上海、广东口径，离线核对已确认行为与匿名减排凭证、积分，识别漏单和差额。无官方核验或签发。"
    parameters = [
        parameter("region", "string", "单一地区，北京、上海或广东"),
        rows("activities", "每项 id、confirmed(布尔)、kind(shared_bike/cycling/metro/bus/walking 公里或"
             "electricity_saved 度)、quantity。除沪粤共享单车，需提供每单位净减排 factor_g 及 source"),
        rows("receipts", "每项匿名 id、activity_id、grams，选填 points、region。缺凭证传空数组"),
    ]

    @staticmethod
    def reconcile_local_voucher(**kwargs) -> Dict[str, Any]:
        """Expose C04 local inclusive voucher reconciliation directly on the tool."""
        return reconcile_local_voucher(**kwargs)

    def calculate(self, region, activities, receipts):
        region = label(region, "region")
        if region not in _METHODS:
            raise ValueError("仅支持北京、上海或广东，请按地区分别核对")
        confirmed = unique_rows(activities)
        vouchers = unique_rows(receipts)
        reported = _receipt_index(vouchers, region)
        seen_order_keys: Set[Tuple[str, str]] = set()
        lines = []
        for key, event in confirmed.items():
            fields(event, {"id", "confirmed", "kind", "quantity", "source", "factor_g", "region"})
            if event.get("region", region) != region or event.get("kind") not in _KINDS:
                raise ValueError("请核实活动地区与类型")
            if type(event.get("confirmed")) is not bool:
                raise ValueError("请明确提供 confirmed 布尔值，只有用户已确认完成的行动才可估算")
            quantity = number(event.get("quantity"), "quantity", positive=True)
            factor, rule, source = _factor(event, region)
            estimate = quantity * factor if event["confirmed"] and factor is not None else None
            receipt_id, grams, points, extra = reported.get(key, (None, None, None, {}))
            delta = grams - estimate if grams is not None and estimate is not None else None
            if not event["confirmed"]:
                status = "unconfirmed"
            elif factor is None:
                status = "missing_factor"
            elif grams is None:
                status = "missing_receipt"
            else:
                status = "matched" if delta == 0 else "difference"
            line = {
                "activity_id": key, "kind": event["kind"], "status": status,
                "quantity": float(quantity), "unit": "kWh" if event["kind"] == "electricity_saved" else "km",
                "rule": rule, "source": source, "factor_g": float(factor) if factor is not None else None,
                "estimated_grams": float(estimate) if estimate is not None else None,
                "receipt_id": receipt_id, "reported_grams": float(grams) if grams is not None else None,
                "difference_grams": float(delta) if delta is not None else None,
                "reported_points": float(points) if points is not None else None,
            }
            if extra:
                line.update(extra)
                if "delta_source" not in line:
                    line["delta_source"] = _classify_delta_source(estimate, delta)
                if "platform_code" in extra and "order_alias" in extra:
                    order_key = (extra["platform_code"], extra["order_alias"])
                    if order_key in seen_order_keys:
                        line["duplicate"] = True
                        line["new_credit_g"] = 0.0
                    else:
                        seen_order_keys.add(order_key)
                        line["duplicate"] = False
                        line["new_credit_g"] = float(grams) if grams is not None else 0.0
            if region == "上海" and event["kind"] in ("shared_bike", "metro", "bus") and estimate is not None:
                line.update(points_if_fully_converted=int(estimate), points_source=_SH_POINTS)
            lines.append(line)
        return {
            "region": region, "lines": lines,
            "unlinked_receipt_ids": [v[0] for k, v in reported.items() if k not in confirmed],
            "duplicate_rows": len(receipts) + len(activities) - len(confirmed) - len(vouchers),
            "scope": "仅核对本次输入。差额为申报凭证克数减情景估算克数。"
                     "上海适用场景按每整克一分演示全额兑换。未验证资格、真伪和实际到账，未签发凭证。",
        }
