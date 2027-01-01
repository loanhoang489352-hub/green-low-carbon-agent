"""Regression tests for Wave 11 1-Shot Travel Batch Confirm & Travel Ledger Closure."""
from __future__ import annotations

import time
from pathlib import Path

ROOT = Path(r"d:\green-agent")


def test_wave11_selected_points_batch_validates_and_confirms_all_stops():
    from agent.travel.selection import selected_points_batch

    now = time.time()
    task = {
        "task_id": "t_batch_1",
        "version": 2,
        "status": "active",
        "user_id": "u1",
        "conversation_id": "c1",
        "itinerary": {
            "journey": {
                "task_id": "t_batch_1",
                "task_version": 2,
                "days": [{
                    "day": 1,
                    "city": "南京",
                    "observed_at": now,
                    "requested_places": ["夫子庙", "玄武湖"],
                    "places": [
                        {
                            "place_index": 1, "id": "poi_1", "name": "夫子庙", "city": "南京市",
                            "adcode": "320104", "lng": 118.789, "lat": 32.021,
                            "coordinate_system": "gcj02", "status": "verified", "source": "高德地点检索 API",
                        },
                        {
                            "place_index": 2, "id": "poi_2", "name": "玄武湖", "city": "南京市",
                            "adcode": "320102", "lng": 118.798, "lat": 32.072,
                            "coordinate_system": "gcj02", "status": "verified", "source": "高德地点检索 API",
                        },
                    ],
                }],
            },
        },
    }
    pts = selected_points_batch(task, {
        "type": "travel_place_batch",
        "task_id": "t_batch_1",
        "task_version": 2,
        "choices": [
            {"day": 1, "place_index": 1, "poi_id": "poi_1"},
            {"day": 1, "place_index": 2, "poi_id": "poi_2"},
        ],
    })
    assert len(pts) == 2
    assert [p["name"] for p in pts] == ["夫子庙", "玄武湖"]
    assert all(p["selection_status"] == "user_confirmed" for p in pts)


def test_wave11_travel_map_js_has_batch_confirm_button_and_handler_closes_ledger():
    tm = (ROOT / "web/travel-map.js").read_text(encoding="utf-8")
    assert "travel_place_batch" in tm
    assert "ga-batch-confirm-btn" in tm

    h = (ROOT / "src/agent/travel/handler.py").read_text(encoding="utf-8")
    assert "select_poi_batch" in h
    assert "choice_status='chosen'" in h
