"""Authenticated, transient image intake and no-persistence bill comparison preview.

Only the user can confirm profile changes. Preview endpoints never write to
persistence layers.
"""

from typing import Any, Dict

from agent.energy.ipmvp_baseline import energy_baseline_estimator
from agent.tools.bill_and_label_ocr import (
    BillAndLabelOCRTool,
    DEFAULT_CONFIDENCE_THRESHOLD,
    validate_candidate_bill,
)
from agent.tools.energy_bill_compare import compare_energy_bills
from server.errors import APIError
from server.identity import is_logged_in, resolve_user_id


def _require_authenticated_user(handler) -> str:
    user_id = resolve_user_id(handler)
    if not is_logged_in(handler) or user_id.startswith(("anonymous", "temp_")):
        raise APIError("UNAUTHORIZED", "请先登录")
    return user_id


def _merge_manual_corrections(base: Dict[str, Any], corrections: Any) -> Dict[str, Any]:
    merged = dict(base)
    if isinstance(corrections, dict):
        merged.update(corrections)
    return merged


def register_bill_ocr_routes(registry) -> None:
    def bill_ocr(handler, data):
        _require_authenticated_user(handler)
        if not isinstance(data, dict) or "image_base64" not in data:
            raise APIError("BAD_REQUEST", "请上传账单或能效标识图片。")
        result = BillAndLabelOCRTool().execute(image_base64=data["image_base64"])
        if not result.success:
            raise APIError(result.metadata["code"], result.error)
        if data.get("enhanced") or data.get("include_review_metadata"):
            handler.send_json(result.data)
            return
        # Preserve exact legacy 3-key payload for existing callers/tests.
        handler.send_json({
            "fields": result.data["fields"],
            "warnings": result.data["warnings"],
            "requires_confirmation": result.data["requires_confirmation"],
        })

    def bill_ocr_compare_preview(handler, data):
        """No-persistence preview with manual correction merge, B01 guards, and B02 comparison."""
        _require_authenticated_user(handler)
        if not isinstance(data, dict):
            raise APIError("BAD_REQUEST", "请求体必须为 JSON 对象。")
        previous = data.get("previous")
        current = data.get("current")
        if not isinstance(previous, dict) or not isinstance(current, dict):
            raise APIError("BAD_REQUEST", "请提供 previous 和 current 两期账单对象。")

        manual_corrections = data.get("manual_corrections") or {}
        if not isinstance(manual_corrections, dict):
            raise APIError("BAD_REQUEST", "manual_corrections 必须为对象。")

        prev_merged = _merge_manual_corrections(previous, manual_corrections.get("previous"))
        curr_merged = _merge_manual_corrections(current, manual_corrections.get("current"))

        confidence_threshold = data.get("confidence_threshold", DEFAULT_CONFIDENCE_THRESHOLD)
        if isinstance(confidence_threshold, bool) or not isinstance(confidence_threshold, (int, float)):
            raise APIError("BAD_REQUEST", "confidence_threshold 必须为 0 到 1 之间的数值。")
        confidence_threshold = float(confidence_threshold)

        prev_validation = validate_candidate_bill(
            prev_merged,
            confidence_threshold=confidence_threshold,
        )
        curr_validation = validate_candidate_bill(
            curr_merged,
            existing_periods=[prev_merged],
            confidence_threshold=confidence_threshold,
        )
        overlap_detected = bool(curr_validation["validation_flags"]["overlap_detected"])
        requires_manual_review = bool(
            prev_validation["requires_manual_review"]
            or curr_validation["requires_manual_review"]
            or overlap_detected
        )

        reference_year = data.get("reference_year", 2024)
        if isinstance(reference_year, bool) or not isinstance(reference_year, int):
            raise APIError("BAD_REQUEST", "reference_year 必须为整数年份。")

        try:
            comparison = compare_energy_bills(
                prev_merged,
                curr_merged,
                tariff_ref=data.get("tariff_ref"),
                region=data.get("region", "national"),
                reference_year=reference_year,
                pinned_factor_version=data.get("pinned_factor_version"),
                confidence_threshold=confidence_threshold,
            )
        except (TypeError, ValueError) as exc:
            raise APIError("VALIDATION", str(exc))

        baseline_periods = data.get("baseline_periods") if isinstance(data.get("baseline_periods"), list) else []
        reporting_periods = data.get("reporting_periods") if isinstance(data.get("reporting_periods"), list) else []
        ipmvp_result = None
        if baseline_periods or reporting_periods or data.get("include_ipmvp"):
            ipmvp_result = energy_baseline_estimator(baseline_periods, reporting_periods)

        handler.send_json({
            "preview_only": True,
            "persisted": False,
            "previous_validation": prev_validation,
            "current_validation": curr_validation,
            "overlap_detected": overlap_detected,
            "requires_manual_review": requires_manual_review,
            "comparison": comparison,
            "ipmvp_verification": ipmvp_result,
        })

    def bill_verify_pipeline(handler, data):
        """End-to-end two-period bill verification: optional OCR -> daily compare -> IPMVP baseline gate."""
        _require_authenticated_user(handler)
        if not isinstance(data, dict):
            raise APIError("BAD_REQUEST", "请求体必须为 JSON 对象。")

        previous = data.get("previous") if isinstance(data.get("previous"), dict) else {}
        current = data.get("current") if isinstance(data.get("current"), dict) else {}
        if not previous and data.get("previous_image_base64"):
            ocr_prev = BillAndLabelOCRTool().execute(image_base64=data["previous_image_base64"])
            if ocr_prev.success:
                previous = dict(ocr_prev.data.get("fields") or {})
        if not current and data.get("current_image_base64"):
            ocr_curr = BillAndLabelOCRTool().execute(image_base64=data["current_image_base64"])
            if ocr_curr.success:
                current = dict(ocr_curr.data.get("fields") or {})

        if not previous or not current:
            raise APIError("BAD_REQUEST", "请提供两期电费单数据或上传两张电费单图片。")

        try:
            comparison = compare_energy_bills(
                previous,
                current,
                tariff_ref=data.get("tariff_ref"),
                region=data.get("region", "national"),
                reference_year=int(data.get("reference_year", 2024)),
            )
        except (TypeError, ValueError) as exc:
            raise APIError("VALIDATION", str(exc))

        baseline_periods = data.get("baseline_periods") if isinstance(data.get("baseline_periods"), list) else []
        reporting_periods = data.get("reporting_periods") if isinstance(data.get("reporting_periods"), list) else [
            {
                "period": str(current.get("start") or "current")[:7],
                "kwh": current.get("energy_kwh"),
                "days": current.get("days") or 30,
                "hdd": current.get("hdd"),
                "cdd": current.get("cdd"),
            }
        ]
        ipmvp_result = energy_baseline_estimator(baseline_periods, reporting_periods)
        honest_badge = (
            "已核证真实节电"
            if ipmvp_result.get("status") == "verified"
            else "未核证 · 样本不足待累积（仅展示日均对比）"
        )
        handler.send_json({
            "ok": True,
            "comparison": comparison,
            "ipmvp_verification": ipmvp_result,
            "honest_status_badge": honest_badge,
            "verified_savings_kwh": ipmvp_result.get("verified_savings_kwh"),
        })

    registry.add_route(
        "POST",
        "/api/energy/bill-ocr",
        bill_ocr,
        auth_required=True,
        description="本机识别电费单和家电能效标识，返回待核对字段",
    )
    registry.add_route(
        "POST",
        "/api/bill-ocr/compare-preview",
        bill_ocr_compare_preview,
        auth_required=True,
        description="无持久化两期账单预览：合并人工更正、执行校对守卫并输出两期对照与碳排回执",
    )
    registry.add_route(
        "POST",
        "/api/energy/bill-verify",
        bill_verify_pipeline,
        auth_required=True,
        description="两期电费单日均对比与 IPMVP 真实节电核验（短样本/缺气象诚实标未核证）",
    )
