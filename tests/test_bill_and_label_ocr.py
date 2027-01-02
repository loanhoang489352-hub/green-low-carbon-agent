"""Only synthetic images are sent to the local OCR process."""

import base64
import io
import os
import subprocess
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock

import pytest
from PIL import Image, ImageDraw, ImageFont

from agent.tools import bill_and_label_ocr as ocr
from server.errors import APIError
from server.router import RouterRegistry
from server.routers.bill_ocr import register_bill_ocr_routes


def encoded(image, fmt="PNG", **kwargs):
    output = io.BytesIO()
    image.save(output, format=fmt, **kwargs)
    return base64.b64encode(output.getvalue()).decode("ascii")


def route():
    registry = RouterRegistry()
    register_bill_ocr_routes(registry)
    entry = registry.find("POST", "/api/energy/bill-ocr")
    assert entry.auth_required
    return entry.handler


def test_tool_contract_and_billing_privacy():
    tool = ocr.BillAndLabelOCRTool()
    assert tool.get_schema()["name"] == "bill_and_label_ocr"
    assert tool.description and not tool.validate()
    result = ocr.parse_fields(
        "户号 12345678 地址 测试街一号\n本期用电量（千瓦时）：320\n"
        "峰时电量 192 千瓦时 谷时电量 96 千瓦时\n本月电费：２０１·６２元"
    )
    assert result["fields"] == dict(monthly_kwh=320, peak_kwh=192, offpeak_kwh=96,
                                    peak_pct=60, offpeak_pct=30, monthly_electricity_bill=201.62)
    assert result["requires_confirmation"] and not result["warnings"]
    assert "12345678" not in str(result) and "测试街" not in str(result)


def test_label_power_and_grade_not_consumption_or_thermal_capacity():
    assert ocr.parse_fields("中国能效标识\n空调\n一级能效\n额定制冷量 3500 W\n额定输入功率:1.2 kW")["fields"] == {
        "appliance": "空调", "efficiency_grade": 1, "rated_power_w": 1200,
    }
    assert not ocr.parse_fields("制冷量 3500W\n额定功率 42kWh\n用电量 200元\n耗电量 0.7千瓦时/24h")["fields"]
    assert ocr.parse_fields("冰箱\n能 效 等 级 : 2 级\n额定功率(瓦):80")["fields"] == {
        "appliance": "冰箱", "efficiency_grade": 2, "rated_power_w": 80,
    }


def test_ambiguous_measurements_and_invalid_percentages():
    result = ocr.parse_fields("本月电费10元\n本月电费20元\n总用电量60度\n峰电量40度\n谷电量30度")
    assert result["fields"] == {"monthly_kwh": 60, "peak_kwh": 40, "offpeak_kwh": 30}
    assert len(result["warnings"]) == 2
    assert ocr.parse_fields("峰电量 50 度\n谷电量 40 度")["fields"] == {"peak_kwh": 50, "offpeak_kwh": 40}
    assert ocr.parse_fields("峰时占比 20％\n谷时占比 80%")["fields"] == {"peak_pct": 20, "offpeak_pct": 80}
    assert not ocr.parse_fields("峰时占比 90%\n谷时占比 80%")["fields"]
    assert not ocr.parse_fields("峰时占比105%")["fields"]
    assert not ocr.parse_fields("峰时用电量 30度")["fields"].get("monthly_kwh")


@pytest.mark.parametrize("identity", [None, {}, {"user_id": "anonymous"}, {"user_id": "temp_1"}])
def test_no_guest_or_forged_user(identity):
    with pytest.raises(APIError) as exc:
        route()(SimpleNamespace(current_user=identity), {"user_id": "someone_else", "image_base64": "xx"})
    assert exc.value.status == 401


def test_unsupported_images_rejected_before_recognition(monkeypatch):
    recognize = Mock()
    monkeypatch.setattr(ocr, "_recognize", recognize)
    photo = Image.new("RGB", (80, 80), "white")
    invalid = [None, [], "../file.jpg", "https://example.org/photo", "abcde", "x" * 2_000_000,
               encoded(photo, "GIF"), encoded(Image.new("L", (4001, 2000))),
               encoded(photo, save_all=True, append_images=[Image.new("RGB", photo.size, "black")])]
    for value in invalid:
        with pytest.raises(APIError) as exc:
            route()(SimpleNamespace(current_user={"user_id": "test"}), {"image_base64": value})
        assert exc.value.status == 422
    recognize.assert_not_called()


def test_private_preview_errors_and_capacity(monkeypatch):
    handler = SimpleNamespace(current_user={"user_id": "test"}, send_json=Mock())
    photo = Image.new("RGB", (128, 128), "white")
    payload = {"image_base64": "data:image/png;base64," + encoded(photo)}
    recognize = Mock(side_effect=[subprocess.TimeoutExpired("ocr", 12), OSError("internal"), "本月电费210元"])
    monkeypatch.setattr(ocr, "_recognize", recognize)
    for status in (504, 503):
        with pytest.raises(APIError) as exc:
            route()(handler, payload)
        assert exc.value.status == status and "internal" not in str(exc.value)
    with ocr._SLOTS, ocr._SLOTS, pytest.raises(APIError) as exc:
        route()(handler, payload)
    assert exc.value.status == 429
    route()(handler, payload)
    assert recognize.call_args.args[0].startswith(b"BM")
    handler.send_json.assert_called_once_with(
        {"fields": {"monthly_electricity_bill": 210}, "requires_confirmation": True, "warnings": []}
    )


@pytest.mark.skipif(os.name != "nt" or not Path("C:/Windows/Fonts/msyh.ttc").exists(),
                    reason="Requires the local Chinese Windows OCR engine and font")
def test_real_windows_chinese_ocr_from_synthetic_jpeg():
    image = Image.new("RGB", (960, 720), "white")
    font = ImageFont.truetype("C:/Windows/Fonts/msyh.ttc", 48)
    draw = ImageDraw.Draw(image)
    for index, line in enumerate(["国家电网 2026年10月电费账单", "本月用电量 320 kWh", "峰时电量 192 千瓦时",
                                  "谷时电量 128 千瓦时", "本月电费 201.62 元", "中国能效标识 空调",
                                  "额定输入功率 1050 W", "能效等级 2 级"]):
        draw.text((25, 12 + 86 * index), line, font=font, fill="black")
    result = ocr.BillAndLabelOCRTool().execute(image_base64=encoded(image, "JPEG", quality=91))
    assert result.success, result.error
    assert result.data["requires_confirmation"] and not result.data["warnings"]
    assert result.data["fields"] == {
        "monthly_kwh": 320, "peak_kwh": 192, "offpeak_kwh": 128, "peak_pct": 60, "offpeak_pct": 40,
        "monthly_electricity_bill": 201.62, "rated_power_w": 1050, "efficiency_grade": 2, "appliance": "空调",
    }
