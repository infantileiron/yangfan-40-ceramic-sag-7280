from datetime import timedelta

import pytest
from fastapi.testclient import TestClient

from src.config.settings import Session
from src.constants.workflow import RunKind, Stage
from src.main import app
from src.models.account import Account
from src.models.dataset import Dataset
from src.services import executor
from src.utils.passwords import hash_password

from tests.test_fixture_pipeline import fixture_dataset_rows


@pytest.fixture()
def client(db_session, monkeypatch):
    monkeypatch.setattr(executor, "LEASE", timedelta(minutes=-10))
    with Session.begin() as db:
        db.add(Account(email="analyst@demo.local", role="analyst", password_hash=hash_password("pw-12345678")))
        ds = Dataset(name="挂具试烧.csv", checksum="api-sum-1", rows=fixture_dataset_rows(), author="analyst")
        db.add(ds)
        db.flush()
        dataset_id = ds.id
    with TestClient(app) as test_client:
        token = test_client.post("/api/auth/login", json={
            "email": "analyst@demo.local", "password": "pw-12345678",
        }).json()["token"]
        test_client.headers["Authorization"] = f"Bearer {token}"
        yield test_client, dataset_id


def test_submit_progress_and_atomic_switch_via_api(client):
    http, dataset_id = client

    # 重算开始前没有已发布结果。
    assert http.get("/api/domain/fixture-comparison/current").status_code == 404

    created = http.post("/api/runs", json={
        "dataset_id": dataset_id, "label": "新旧挂具对比",
        "parameter": 0.035, "kind": RunKind.FIXTURE_COMPARE.value, "sag_line_mm": 4.0,
    })
    assert created.status_code == 202, created.text
    run_id = created.json()["id"]
    assert created.json()["kind"] == RunKind.FIXTURE_COMPARE.value

    # 推进第一个窑道后单据回队列；此时仍无发布结果（不发布半成品）。
    executor.execute(executor.claim())
    detail = http.get(f"/api/runs/{run_id}").json()
    assert detail["status"] == Stage.QUEUED.value
    assert detail["checkpoint_lanes"] == ["D-02"]
    assert http.get("/api/domain/fixture-comparison/current").status_code == 404

    # 完成全部窑道后一次性发布。
    executor.execute(executor.claim())
    published = http.get("/api/domain/fixture-comparison/current")
    assert published.status_code == 200
    body = published.json()
    assert body["id"] == run_id
    by_lane = {item["lane"]: item for item in body["result"]["lane_results"]}
    assert by_lane["D-02"]["status"] == "结论可发布"
    assert by_lane["D-05"]["status"] == "证据不足"

    # 第二轮重算未完成前，读取方继续拿到上一份完整结果。
    second = http.post("/api/runs", json={
        "dataset_id": dataset_id, "label": "新旧挂具对比-3.5",
        "parameter": 0.035, "kind": RunKind.FIXTURE_COMPARE.value, "sag_line_mm": 3.5,
    }).json()["id"]
    executor.execute(executor.claim())
    assert http.get("/api/domain/fixture-comparison/current").json()["id"] == run_id
    executor.execute(executor.claim())
    assert http.get("/api/domain/fixture-comparison/current").json()["id"] == second


def test_fixture_run_requires_sag_line(client):
    http, dataset_id = client
    response = http.post("/api/runs", json={
        "dataset_id": dataset_id, "label": "缺高挠度线",
        "parameter": 0.035, "kind": RunKind.FIXTURE_COMPARE.value,
    })
    assert response.status_code == 422
    assert "高挠度线" in response.json()["detail"]


def test_fixture_run_accepts_omitted_tail_parameter(client):
    http, dataset_id = client
    response = http.post("/api/runs", json={
        "dataset_id": dataset_id, "label": "无尾概率线的挂具对比",
        "kind": RunKind.FIXTURE_COMPARE.value, "sag_line_mm": 4.0,
    })
    assert response.status_code == 202, response.text
    assert response.json()["parameter"] == 0.0


def test_tail_risk_requires_parameter(client):
    http, dataset_id = client
    response = http.post("/api/runs", json={
        "dataset_id": dataset_id, "label": "缺尾概率线",
    })
    assert response.status_code == 422
    assert "尾概率线" in response.json()["detail"]


def test_tail_risk_default_kind_still_accepted(client):
    http, dataset_id = client
    response = http.post("/api/runs", json={
        "dataset_id": dataset_id, "label": "尾部复验", "parameter": 0.035,
    })
    assert response.status_code == 202
    assert response.json()["kind"] == RunKind.TAIL_RISK.value
