"""Isolated browser test. All traffic is intercepted, only the OCR handler is real."""

import io
import os
from pathlib import Path
from types import SimpleNamespace
from urllib.parse import urlparse

import pytest
from PIL import Image, ImageDraw, ImageFont


def synthetic_photo():
    image = Image.new("RGB", (960, 720), "white")
    font = ImageFont.truetype("C:/Windows/Fonts/msyh.ttc", 48)
    draw = ImageDraw.Draw(image)
    for index, line in enumerate(["模拟电费账单", "本月用电量 320 kWh", "峰时电量 192 千瓦时",
                                  "谷时电量 128 千瓦时", "本月电费 201.62 元", "中国能效标识 空调",
                                  "额定输入功率 1050 W", "能效等级 2 级"]):
        draw.text((25, 12 + 86 * index), line, font=font, fill="black")
    output = io.BytesIO()
    image.save(output, format="PNG")
    return {"name": "synthetic.png", "mimeType": "image/png", "buffer": output.getvalue()}


@pytest.mark.skipif(os.getenv("RUN_BROWSER_TESTS") != "1", reason="Explicit local browser integration test")
@pytest.mark.parametrize("width", [1440, 1280, 390, 360])
def test_bill_ocr_browser(width):
    from playwright.sync_api import sync_playwright
    from server.router import RouterRegistry
    from server.routers.bill_ocr import register_bill_ocr_routes

    project = Path(__file__).resolve().parents[1]
    web = Path(os.getenv("BILL_OCR_RELEASE_ROOT", project)) / "web"
    out = project / ".dev-run" / "bill-ocr"
    out.mkdir(parents=True, exist_ok=True)
    registry = RouterRegistry()
    register_bill_ocr_routes(registry)
    handler = registry.find("POST", "/api/energy/bill-ocr").handler
    errors, saves, uploads, writes = [], [], [], []
    mode = "real"

    def serve(route):
        request = route.request
        url = urlparse(request.url)
        if url.netloc != "ocr.test":
            errors.append("unexpected external request")
            return route.abort()
        path = url.path
        if path == "/energy.html" or (path.endswith(".js") and (web / path[1:]).is_file()):
            return route.fulfill(path=str(web / path[1:]))
        if path == "/api/energy/profile":
            if request.method == "POST":
                saves.append(request.post_data_json)
            return route.fulfill(json={"ok": True, "profile": {"monthly_electricity_bill": 110, "city": "shanghai"}})
        if path == "/api/energy/private-sync":
            if request.method == "GET":
                return route.fulfill(json={"ok": True, "calendar": mode == "bound", "obsidian": mode == "bound"})
            body = request.post_data_json
            if body["action"] == "calendar_get":
                assert "confirmed" not in body
                result = dict(status="found", event_id=body["arguments"]["event_id"], title="<b>提醒</b>",
                              start="2027-01-01T09:00:00+08:00", duration_min=30,
                              etag=None if body["arguments"]["event_id"] == "readonly" else '"v1"')
            else:
                assert body["confirmed"] is True
                writes.append(body)
                result = {"status": "conflict" if len(writes) == 1 else "saved"}
            return route.fulfill(json={"ok": True, "result": result})
        if path == "/api/energy/bill-ocr":
            assert request.headers["authorization"] == "Bearer test-token"
            body = request.post_data_json
            assert list(body) == ["image_base64"] and body["image_base64"].startswith("data:image/jpeg;base64,")
            assert len(request.post_data_buffer) < 2000000
            uploads.append(mode)
            if mode == "empty":
                return route.fulfill(json={"fields": {}, "warnings": ["请换清晰照片。"], "requires_confirmation": True})
            if mode == "failure":
                return route.fulfill(status=503, json={"error": {"message": "识别暂时不可用，请手动填写。" * 6}})
            if mode == "expired":
                return route.fulfill(status=401, json={})
            mock = SimpleNamespace(current_user={"user_id": "fixture-user"})
            mock.send_json = lambda data: route.fulfill(json=data)
            handler(mock, body)
            return
        if "image_base64" in (request.post_data or ""):
            errors.append("image sent outside OCR")
        route.fulfill(json={"ok": True, "week": None})

    with sync_playwright() as pw:
        browser = pw.chromium.launch(channel="msedge", headless=True)
        page = browser.new_page(viewport={"width": width, "height": 860}, has_touch=width < 400)
        page.set_default_timeout(8000)
        page.route("**/*", serve)
        page.on("pageerror", lambda error: errors.append(str(error)))
        page.add_init_script("""localStorage.setItem("green_agent_session_id","test-token");
            localStorage.setItem("green_agent_username","演示家庭");
            localStorage.setItem("green_agent_user_id","fixture-user");""")
        page.goto("https://ocr.test/energy.html")
        page.wait_for_function("document.getElementById('f-elecBill').value === '110'")
        pick = page.locator("#billPick")
        assert pick.bounding_box()["height"] >= 44
        assert page.evaluate("document.documentElement.scrollWidth <= window.innerWidth")
        pick.focus()
        with page.expect_file_chooser() as chooser:
            pick.press("Enter")
        photo = synthetic_photo()
        chooser.value.set_files(photo)
        page.locator("#billReview").wait_for(timeout=20000)
        assert page.locator("#bill-monthly_electricity_bill").input_value() == "201.62"
        assert page.locator("#bill-offpeak_pct").input_value() == "40"
        assert page.locator("#bill-rated_power_w").input_value() == "1050"
        assert page.locator("#bill-appliance").input_value() == "空调"
        assert page.locator("#f-elecBill").input_value() == "110" and not saves
        assert page.evaluate("document.documentElement.scrollWidth <= window.innerWidth")
        page.locator("#billOcr").evaluate("el=>el.scrollIntoView({block:'nearest'})")
        page.screenshot(path=str(out / f"review-{width}.png"))
        page.locator("#bill-monthly_electricity_bill").fill("211.5")
        page.locator("#bill-period").select_option("peak")
        page.locator("#billReview button[type=submit]").click()
        assert page.locator("#f-elecBill").input_value() == "211.5" and not saves
        assert page.locator("#f-peak").input_value() == "peak"
        assert page.locator("#f-appliances .chip.on").inner_text() == "空调"
        assert page.locator("#billReview").is_hidden()
        assert "image_base64" not in page.evaluate("JSON.stringify(localStorage)")
        page.locator("#saveProfileBtn").click()
        page.locator("#profileResult").wait_for()
        assert saves[0]["monthly_electricity_bill"] == 211.5 and saves[0]["appliances"] == ["空调"]
        assert not {"image_base64", "efficiency_grade", "monthly_kwh"}.intersection(saves[0])
        for mode, message in [("empty", "请换清晰照片"), ("failure", "识别暂时不可用")]:
            page.locator("#billFile").set_input_files(photo)
            page.locator("#billStatus", has_text=message).wait_for()
            assert page.locator("#billReview").is_hidden()
            assert page.evaluate("document.documentElement.scrollWidth <= window.innerWidth")
        toggle = page.locator("#privateSync summary")
        toggle.click()
        page.locator("#syncStatus", has_text="尚未绑定").wait_for()
        assert not writes and page.locator("#syncWrite").is_hidden() and page.locator("#noteSave").is_hidden()
        toggle.click()
        mode = "bound"
        toggle.click()
        page.locator("#syncId").fill("readonly")
        page.locator("#syncRead").click()
        page.locator("#calendarNotice", has_text="仅可查看").wait_for()
        assert page.locator("#syncWrite").is_disabled() and not writes
        page.locator("#syncId").fill("test-id")
        page.locator("#syncRead").click()
        page.locator("#calendarNotice", has_text="已读取").wait_for()
        assert page.locator("#syncTitle").input_value() == "<b>提醒</b>"
        page.locator("#syncId").fill("changed-id")
        page.locator("#syncWrite").click()
        assert not writes
        page.locator("#syncCheck").check()
        page.locator("#syncWrite").click()
        page.locator("#calendarNotice", has_text="请重新读取").wait_for()
        assert len(writes) == 1 and "etag" not in writes[0]["arguments"]
        page.locator("#syncRead").click()
        page.locator("#calendarNotice", has_text="已读取").wait_for()
        page.locator("#syncTitle").fill("节能复盘")
        page.locator("#syncCheck").check()
        page.locator("#syncWrite").click()
        page.locator("#calendarNotice", has_text="已写入").wait_for()
        assert writes[1]["arguments"]["etag"] == '"v1"' and writes[1]["arguments"]["event_id"] == "changed-id"
        assert writes[1]["arguments"]["start"] == "2027-01-01T01:00:00.000Z"
        page.locator("#noteTitle").fill("本周电费")
        page.locator("#noteBody").fill("本月用电量 320 度")
        page.locator("#noteCheck").check()
        page.locator("#privateSync").screenshot(path=str(out / f"private-{width}.png"))
        assert page.evaluate("document.documentElement.scrollWidth <= window.innerWidth")
        page.locator("#noteSave").click()
        page.locator("#noteNotice", has_text="已存入").wait_for()
        assert len(writes) == 3 and writes[2]["arguments"] == {"title": "本周电费", "body": "本月用电量 320 度"}
        mode = "expired"
        page.locator("#billFile").set_input_files(photo)
        page.locator("#loginView").wait_for()
        assert page.locator("#f-elecBill").input_value() == ""
        assert page.locator("#syncTitle").input_value() == "" and page.locator("#calendarForm").is_hidden()
        assert page.locator("#billFields input").count() == 0
        assert uploads == ["real", "empty", "failure", "expired"]
        assert not errors, errors
        browser.close()
