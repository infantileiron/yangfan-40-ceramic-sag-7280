from datetime import timedelta

import pytest
from sqlalchemy import select

from src.constants.workflow import PublicationKind, RunKind, Stage
from src.models.dataset import Dataset
from src.models.publication import Publication
from src.models.run import Run
from src.services import executor
from src.services.publications import current_publication


def pointer_run_id(db):
    pointer = db.scalar(select(Publication).where(Publication.kind == PublicationKind.FIXTURE_COMPARE.value))
    return None if pointer is None else pointer.run_id


def fixture_dataset_rows():
    rows = []
    plan = [
        ("D-02", "F-B01", "旧挂具", 6), ("D-02", "F-B01", "新挂具", 2),
        ("D-02", "F-B02", "旧挂具", 5), ("D-02", "F-B02", "新挂具", 1),
        ("D-02", "F-B03", "旧挂具", 7), ("D-02", "F-B03", "新挂具", 2),
        ("D-05", "F-B11", "旧挂具", 4), ("D-05", "F-B11", "新挂具", 3),
    ]
    for lane, batch, fixture, exceed in plan:
        tray = f"{lane}-{fixture}-{batch}"
        for pocket in range(1, 21):
            sag = 5.0 if pocket <= exceed else 2.0
            rows.append({
                "sample_id": f"{tray}-{pocket:02}", "lane": lane, "tray": tray,
                "pocket": pocket, "stage": "待复验", "sag_mm": sag,
                "fixture": fixture, "firing_batch": batch,
            })
    return rows


def insert_run(db_session, rows, sag_line=4.0, status=Stage.QUEUED.value, attempts=0):
    with db_session.begin() as db:
        dataset = Dataset(name="挂具试烧.csv", checksum=f"sum-{sag_line}-{len(rows)}", rows=rows, author="analyst")
        db.add(dataset)
        db.flush()
        run = Run(
            dataset_id=dataset.id, label="挂具对比", parameter=0.0, actor="analyst",
            kind=RunKind.FIXTURE_COMPARE.value, sag_line=sag_line,
            status=status, attempts=attempts,
        )
        db.add(run)
        db.flush()
        return run.id


class _FakeRedis:
    def lpush(self, *args):
        return 1


@pytest.fixture()
def fake_redis(monkeypatch):
    monkeypatch.setattr(executor, "redis", _FakeRedis())
    # 让回队列的单据立即满足“租约过期”，可在测试中被再次认领（模拟中断后续跑）。
    monkeypatch.setattr(executor, "LEASE", timedelta(minutes=-10))


def test_worker_advances_one_lane_per_claim_and_skips_completed_on_resume(db_session, fake_redis):
    run_id = insert_run(db_session, fixture_dataset_rows())

    # 第一次认领：只完成一个窑道并回队列，已完成窑道进 checkpoint。
    job = executor.claim()
    assert job is not None and job[0] == run_id
    executor.execute(job)
    with db_session() as db:
        run = db.get(Run, run_id)
        assert run.status == Stage.QUEUED.value
        assert set(run.checkpoint["lanes"]) == {"D-02"}
        first_lane = run.checkpoint["lanes"]["D-02"]
        assert first_lane["status"] == "结论可发布"

    # 第二次认领：不重算 D-02，只补 D-05，随后整单成功并发布。
    job = executor.claim()
    executor.execute(job)
    with db_session() as db:
        run = db.get(Run, run_id)
        assert run.status == Stage.SUCCEEDED.value
        assert run.checkpoint["lanes"]["D-02"] == first_lane
        results = {item["lane"]: item for item in run.result["lane_results"]}
        assert results["D-02"]["status"] == "结论可发布"
        assert results["D-05"]["status"] == "证据不足"
        assert results["D-05"]["probability_difference"] is None
        assert pointer_run_id(db) == run_id


def test_resume_after_interruption_keeps_previous_lane_and_publishes_once(db_session, fake_redis):
    rows = fixture_dataset_rows()
    run_id = insert_run(db_session, rows)
    job = executor.claim()
    executor.execute(job)  # 中断点：D-02 已完成、单据回队列
    with db_session() as db:
        first = db.get(Run, run_id)
        assert first.status == Stage.QUEUED.value
        done_lane = dict(first.checkpoint["lanes"])

    # 模拟 worker 中断后重新认领（attempts 增加），续跑剩余窑道。
    job = executor.claim()
    assert job[5] == 4.0
    executor.execute(job)
    with db_session() as db:
        run = db.get(Run, run_id)
        assert run.status == Stage.SUCCEEDED.value
        assert run.checkpoint["lanes"] == done_lane | {"D-05": run.checkpoint["lanes"]["D-05"]}
        assert len(run.result["lane_results"]) == 2

    published = current_publication()
    assert published["id"] == run_id
    assert published["result"]["sag_line_mm"] == 4.0


def test_recompute_keeps_old_publication_until_new_run_is_fully_done(db_session, fake_redis):
    old_id = insert_run(db_session, fixture_dataset_rows())
    executor.execute(executor.claim())
    executor.execute(executor.claim())
    assert current_publication()["id"] == old_id

    # 新一轮重算：用同一快照另开单据（不同高挠度线以区分），只推进一个窑道时仍是旧结果对外。
    new_id = insert_run(db_session, fixture_dataset_rows(), sag_line=3.5)
    executor.execute(executor.claim())
    assert current_publication()["id"] == old_id
    with db_session() as db:
        assert db.get(Run, new_id).status == Stage.QUEUED.value

    # 全部窑道完成后才一次性切换到新结果。
    executor.execute(executor.claim())
    with db_session() as db:
        assert pointer_run_id(db) == new_id
    assert current_publication()["id"] == new_id
    assert current_publication()["result"]["sag_line_mm"] == 3.5


def test_failed_fixture_run_does_not_change_publication(db_session, fake_redis):
    good_id = insert_run(db_session, fixture_dataset_rows())
    executor.execute(executor.claim())
    executor.execute(executor.claim())

    bad_rows = [{**row, "fixture": None, "firing_batch": None} for row in fixture_dataset_rows()[:1]]
    bad_id = insert_run(db_session, bad_rows)
    executor.execute(executor.claim())
    with db_session() as db:
        bad = db.get(Run, bad_id)
        assert bad.status == Stage.FAILED.value
        assert "挂具类型与烧次编号" in bad.error
        assert pointer_run_id(db) == good_id
    assert current_publication()["id"] == good_id


def test_paired_probability_difference_is_old_minus_new_with_interval(db_session, fake_redis):
    run_id = insert_run(db_session, fixture_dataset_rows())
    executor.execute(executor.claim())
    executor.execute(executor.claim())
    result = current_publication()["result"]
    d02 = next(item for item in result["lane_results"] if item["lane"] == "D-02")
    # 三对差值分别为 (6-2)/20=0.2、(5-1)/20=0.2、(7-2)/20=0.25，等权均值 0.216667。
    assert d02["probability_difference"] == pytest.approx(0.216667)
    assert d02["interval_lower"] <= d02["probability_difference"] <= d02["interval_upper"]
    assert [pair["difference"] for pair in d02["pairs"]] == [0.2, 0.2, 0.25]


def test_requeue_resets_attempts_so_many_lane_runs_survive_max_attempts(db_session, fake_redis):
    # 构造 4 个窑道（超过 MAX_ATTEMPTS=3），每个 2 对，验证不会因认领次数被误判失败。
    rows = []
    for lane in ("L1", "L2", "L3", "L4"):
        for batch in ("B1", "B2"):
            for fixture, exceed in (("旧挂具", 4), ("新挂具", 1)):
                tray = f"{lane}-{fixture}-{batch}"
                for pocket in range(1, 11):
                    rows.append({
                        "sample_id": f"{tray}-{pocket:02}", "lane": lane, "tray": tray,
                        "pocket": pocket, "stage": "待复验",
                        "sag_mm": 5.0 if pocket <= exceed else 2.0,
                        "fixture": fixture, "firing_batch": batch,
                    })
    run_id = insert_run(db_session, rows)
    for expected_remaining in range(4, 0, -1):
        job = executor.claim()
        assert job is not None, "续跑单据不应被 MAX_ATTEMPTS 判死"
        executor.execute(job)
        with db_session() as db:
            run = db.get(Run, run_id)
            done = len(run.checkpoint["lanes"]) if run.checkpoint else 0
            if expected_remaining > 1:
                assert run.status == Stage.QUEUED.value
                assert run.attempts == 0  # 续跑回退 attempts
    with db_session() as db:
        run = db.get(Run, run_id)
        assert run.status == Stage.SUCCEEDED.value
        assert len(run.result["lane_results"]) == 4
        assert all(item["status"] == "结论可发布" for item in run.result["lane_results"])
