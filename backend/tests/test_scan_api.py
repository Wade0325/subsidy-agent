"""/api/scan 端點測試：空資料不 500/422、單方案故障不拖垮整批。"""

from __future__ import annotations

import os

from fastapi.testclient import TestClient

# 匯入 app.main 時 load_env() 會把 backend/.env 灌進 os.environ（含 RENT_EMBED_URL 等）。
# 其他測試（test_retrieve）依賴「未設定 → 退回內建 mock」的行為，且遠端嵌入服務
# 未必在線；匯入後把 .env 新增的變數還原，避免整包測試被這裡的匯入副作用污染。
_env_before = dict(os.environ)
from app.calc.schemes.rent import RentScheme  # noqa: E402
from app.main import app  # noqa: E402

for _k in set(os.environ) - set(_env_before):
    del os.environ[_k]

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
