import pytest

from src.business.profile import PROFILE
from src.utils.csv_data import parse_csv, render_csv

COLUMNS = PROFILE["columns"]
KEYS = [field["key"] for field in COLUMNS]
LEGACY_KEYS = [field["key"] for field in COLUMNS if not field.get("optional")]


def _csv(keys, rows):
    return render_csv(rows, keys)


def test_legacy_six_column_header_still_imports_with_null_fixture_fields():
    legacy = [{
        "sample_id": "S-1", "lane": "D-02", "tray": "T-1", "pocket": 1,
        "stage": "历史拟合", "sag_mm": 1.23,
    }]
    parsed = parse_csv(_csv(LEGACY_KEYS, legacy), COLUMNS)
    assert parsed[0]["fixture"] is None
    assert parsed[0]["firing_batch"] is None
    assert parsed[0]["sag_mm"] == 1.23


def test_full_header_imports_fixture_and_batch():
    full = [{
        "sample_id": "S-2", "lane": "D-02", "tray": "T-2", "pocket": 2,
        "stage": "待复验", "sag_mm": 5.6, "fixture": "新挂具", "firing_batch": "F-B01",
    }]
    parsed = parse_csv(_csv(KEYS, full), COLUMNS)
    assert parsed[0]["fixture"] == "新挂具"
    assert parsed[0]["firing_batch"] == "F-B01"


def test_unknown_fixture_choice_is_rejected():
    bad = [{
        "sample_id": "S-3", "lane": "D-02", "tray": "T-3", "pocket": 3,
        "stage": "待复验", "sag_mm": 5.6, "fixture": "杂牌挂具", "firing_batch": "F-B01",
    }]
    with pytest.raises(ValueError):
        parse_csv(_csv(KEYS, bad), COLUMNS)


def test_demo_rows_round_trip_through_parser():
    from src.business.demo import demo_rows

    parsed = parse_csv(render_csv(demo_rows(), KEYS), COLUMNS)
    assert len(parsed) == len(demo_rows())
    fixture_records = [row for row in parsed if row["fixture"] is not None]
    assert {row["fixture"] for row in fixture_records} == {"旧挂具", "新挂具"}
    lanes = {row["lane"] for row in fixture_records}
    assert lanes == {"D-02", "D-05"}
