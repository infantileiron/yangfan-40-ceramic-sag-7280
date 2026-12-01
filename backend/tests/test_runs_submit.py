import pytest
from fastapi import HTTPException
from pydantic import ValidationError

from src.constants.workflow import RunKind
from src.models.dataset import Dataset
from src.models.run import Run
from src.schemas.requests import RunRequest
from src.services import runs


def _make_request(dataset_id, sag_line, parameter=0.035):
    return RunRequest(
        dataset_id=dataset_id, label="挂具对比", parameter=parameter,
        kind=RunKind.FIXTURE_COMPARE, sag_line_mm=sag_line,
    )


def test_duplicate_fixture_submission_returns_409(db_session):
    with db_session.begin() as db:
        ds = Dataset(name="挂具试烧.csv", checksum="dup-sum", rows=[{
            "sample_id": "S1", "lane": "D-02", "tray": "T1", "pocket": 1,
            "stage": "待复验", "sag_mm": 5.0, "fixture": "旧挂具", "firing_batch": "B1",
        }], author="analyst")
        db.add(ds)
        db.flush()
        dataset_id = ds.id

    first = runs.submit(_make_request(dataset_id, 4.0), "analyst@demo.local")
    assert first["kind"] == RunKind.FIXTURE_COMPARE.value
    with pytest.raises(HTTPException) as exc:
        runs.submit(_make_request(dataset_id, 4.0), "analyst@demo.local")
    assert exc.value.status_code == 409

    # 不同高挠度线视为新一轮重算，允许提交。
    second = runs.submit(_make_request(dataset_id, 3.5), "analyst@demo.local")
    assert second["id"] != first["id"]
    with db_session() as db:
        assert db.query(Run).filter(Run.kind == RunKind.FIXTURE_COMPARE.value).count() == 2


def test_sag_line_out_of_range_is_rejected(db_session):
    with db_session.begin() as db:
        ds = Dataset(name="挂具试烧.csv", checksum="range-sum", rows=[{
            "sample_id": "S1", "lane": "D-02", "tray": "T1", "pocket": 1,
            "stage": "待复验", "sag_mm": 5.0, "fixture": "旧挂具", "firing_batch": "B1",
        }], author="analyst")
        db.add(ds)
        db.flush()
        dataset_id = ds.id
    with pytest.raises(HTTPException) as exc:
        runs.submit(_make_request(dataset_id, 999.0), "analyst@demo.local")
    assert exc.value.status_code == 422


def test_request_rejects_unknown_kind():
    with pytest.raises(ValidationError):
        RunRequest(
            dataset_id="x" * 36, label="x", parameter=0.035,
            kind="mystery", sag_line_mm=4.0,
        )
