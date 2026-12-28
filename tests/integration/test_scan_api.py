"""/api/scan 端點測試：空資料不 500/422、單方案故障不拖垮整批。"""

from __future__ import annotations

import logging

import pytest
from app.calc.schemes.rent import RentScheme
from app.main import app
from fastapi.testclient import TestClient

client = TestClient(app)


def test_empty_profile_returns_missing_info():
    resp = client.post("/api/scan", json={})
    assert resp.status_code == 200
    results = resp.json()["results"]
    assert results
    for r in results:
        assert r["status"] == "missing_info"
        assert r["missing_fields"]


def test_full_profile_rent_eligible():
    resp = client.post(
        "/api/scan",
        json={
            "county": "臺北市", "age": 30, "married": False, "owns_home": False,
            "monthly_income_total": 30000, "housing_legal": True,
            "other_housing_subsidy": False,
        },
    )
    assert resp.status_code == 200
    by_id = {r["scheme_id"]: r for r in resp.json()["results"]}
    rent = by_id["rent"]
    assert rent["status"] == "eligible"
    assert rent["estimated_amount"] == 3600
    assert rent["citations"]


def test_age_one_only_mostly_ineligible():
    # 只填 1 歲：年齡已足以判定四個方案不符（附原因），只有長照留在缺資料
    #（失能給付不分年齡，缺的是失能等級）——不該五張全掛「再補幾題」
    resp = client.post("/api/scan", json={"age": 1})
    assert resp.status_code == 200
    status = {r["scheme_id"]: r["status"] for r in resp.json()["results"]}
    assert status == {
        "rent": "ineligible",
        "pioneer": "ineligible",
        "training_reward": "ineligible",
        "unemployment": "ineligible",
        "ltc": "missing_info",
    }


def test_scheme_crash_is_isolated(monkeypatch):
    def boom(self, profile):
        raise RuntimeError("boom")

    monkeypatch.setattr(RentScheme, "evaluate", boom)
    resp = client.post("/api/scan", json={})
    assert resp.status_code == 200
    by_id = {r["scheme_id"]: r for r in resp.json()["results"]}
    assert by_id["rent"]["status"] == "ineligible"
    assert any("故障" in reason for reason in by_id["rent"]["reasons"])


# 38765 只出現在填的內容裡：視窗的訊息會被貼到公開的 Issue，日誌有它就是漏出去了
FILLED = {
    "county": "臺北市", "age": 37, "married": False, "num_children": 0, "household_size": 1,
    "monthly_income_total": 38765, "owns_home": False, "housing_legal": True, "other_housing_subsidy": False,
}


@pytest.mark.parametrize("path, filled", [
    ("/api/scan", FILLED),
    ("/api/estimate", FILLED),
    ("/api/estimate", {**FILLED, "monthly_income_total": 3876500}),  # 超過門檻：不符原因會寫出所得
])
def test_the_window_never_shows_what_was_filled_in(path, filled, caplog):
    client.post(path, json=filled)  # 第一次會讀語料，日誌裡的字數可能剛好有 37
    caplog.clear()
    with caplog.at_level(logging.INFO):
        assert client.post(path, json=filled).status_code == 200
    assert "monthly_income_total" in caplog.text  # 填了哪些欄位還是看得到
    # 「←」那一行有耗時，可能剛好是 37.x ms
    text = "".join(message for message in caplog.messages if not message.startswith("←")).replace(",", "")
    for value in ("38765", "臺北市", "37"):
        assert value not in text


def test_a_crash_is_logged_without_the_values_in_its_message(monkeypatch, caplog):
    def boom(self, profile):
        raise ValueError(f"input_value={profile.monthly_income_total}")

    monkeypatch.setattr(RentScheme, "evaluate", boom)
    client.post("/api/scan", json=FILLED)
    assert "ValueError" in caplog.text and "test_scan_api.py" in caplog.text  # 出了什麼錯、在哪裡
    assert "38765" not in caplog.text
