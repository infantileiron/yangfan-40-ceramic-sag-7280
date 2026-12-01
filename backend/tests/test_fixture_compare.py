import math

import pytest

from src.business.fixture_compare import (
    CONFIDENCE,
    INSUFFICIENT,
    MIN_PAIRS,
    compare_fixtures,
    compare_lane,
    group_lanes,
    paired_differences,
    paired_t_interval,
)


def row(lane, batch, fixture, sag, tray=None, pocket=1):
    return {
        "sample_id": f"{lane}-{batch}-{fixture}-{tray or fixture}-{pocket}",
        "lane": lane, "tray": tray or f"{fixture}-{batch}", "pocket": pocket,
        "firing_batch": batch, "fixture": fixture, "sag_mm": sag,
    }


def paired_dataset(lane="L1", batches=("B1", "B2"), old_hot=(5, 5), new_hot=(0, 1), size=4):
    """每个烧次每挂具 size 个测点；hot 为超过 4.0 高挠度线的测点数。"""
    rows = []
    for index, batch in enumerate(batches):
        rows += [row(lane, batch, "旧挂具", 5.0, pocket=i) for i in range(old_hot[index])]
        rows += [row(lane, batch, "旧挂具", 1.0, pocket=size + i) for i in range(size - old_hot[index])]
        rows += [row(lane, batch, "新挂具", 5.0, pocket=i) for i in range(new_hot[index])]
        rows += [row(lane, batch, "新挂具", 1.0, pocket=size + i) for i in range(size - new_hot[index])]
    return rows


def test_paired_difference_is_old_minus_new_and_equal_weight():
    rows = paired_dataset(old_hot=(2, 4), new_hot=(1, 0))
    pairs, unpaired = paired_differences(rows, sag_line=4.0)
    assert unpaired == []
    assert [item["firing_batch"] for item in pairs] == ["B1", "B2"]
    assert pairs[0]["old_exceed_rate"] == 0.5
    assert pairs[0]["new_exceed_rate"] == 0.25
    assert pairs[0]["difference"] == pytest.approx(0.25)
    assert pairs[1]["difference"] == pytest.approx(1.0)


def test_lane_estimate_means_pair_differences_with_t_interval():
    rows = paired_dataset(old_hot=(2, 4), new_hot=(1, 0))
    result = compare_lane("L1", rows, sag_line=4.0)
    assert result["status"] == "结论可发布"
    assert result["paired_batches"] == 2
    assert result["probability_difference"] == pytest.approx(0.625)
    assert result["confidence_level"] == CONFIDENCE
    lower, upper = result["interval_lower"], result["interval_upper"]
    assert lower <= 0.625 <= upper
    assert -1.0 <= lower < upper <= 1.0


def test_single_pair_lane_is_insufficient_without_estimate():
    rows = paired_dataset(batches=("B1",))
    result = compare_lane("L9", rows, sag_line=4.0)
    assert result["status"] == INSUFFICIENT
    assert result["paired_batches"] == 1
    assert result["probability_difference"] is None
    assert result["interval_lower"] is None and result["interval_upper"] is None
    assert MIN_PAIRS in (result["diagnostic"],) or str(MIN_PAIRS) in result["diagnostic"]


def test_zero_pair_lane_is_insufficient():
    only_old = [row("L9", "B1", "旧挂具", 5.0), row("L9", "B2", "旧挂具", 5.0)]
    result = compare_lane("L9", only_old, sag_line=4.0)
    assert result["status"] == INSUFFICIENT
    assert result["paired_batches"] == 0
    assert set(result["unpaired_batches"]) == {"B1", "B2"}


def test_zero_variance_differences_give_point_interval():
    rows = paired_dataset(old_hot=(2, 2), new_hot=(0, 0))
    mean, lower, upper = paired_t_interval([0.5, 0.5])
    assert mean == lower == upper == 0.5


def test_interval_matches_scipy_t_quantile_and_clamps():
    from scipy.stats import t as student_t

    values = [0.4, -0.1, 0.25, 0.6]
    mean = sum(values) / len(values)
    sample_sd = math.sqrt(sum((v - mean) ** 2 for v in values) / (len(values) - 1))
    margin = student_t.ppf((1 + CONFIDENCE) / 2, df=len(values) - 1) * sample_sd / math.sqrt(len(values))
    got_mean, got_lower, got_upper = paired_t_interval(values)
    assert got_mean == pytest.approx(mean)
    assert got_lower == pytest.approx(mean - margin)
    assert got_upper == pytest.approx(mean + margin)


def test_fixture_change_that_removes_all_severe_sag_shows_full_reduction():
    rows = paired_dataset(old_hot=(4, 4), new_hot=(0, 0))
    result = compare_lane("L1", rows, sag_line=4.0)
    assert result["probability_difference"] == pytest.approx(1.0)
    assert result["interval_lower"] == result["interval_upper"] == 1.0


def test_compare_fixtures_keeps_lane_conclusions_separate():
    rows = paired_dataset(lane="L1")
    rows += paired_dataset(lane="L2", batches=("B1",))
    result = compare_fixtures(rows, sag_line=4.0)
    by_lane = {item["lane"]: item for item in result["lane_results"]}
    assert by_lane["L1"]["status"] == "结论可发布"
    assert by_lane["L2"]["status"] == INSUFFICIENT
    assert {metric["label"]: metric["value"] for metric in result["metrics"]} == {
        "参与比较窑道": 2, "结论可发布窑道": 1, "证据不足窑道": 1,
    }


def test_group_lanes_sorts_and_partitions_rows():
    rows = [row("B", "B1", "旧挂具", 1.0), row("A", "B1", "新挂具", 1.0)]
    lanes = group_lanes(rows)
    assert list(lanes) == ["A", "B"]


def test_compare_fixtures_rejects_empty_snapshot():
    with pytest.raises(ValueError):
        compare_fixtures([], sag_line=4.0)
