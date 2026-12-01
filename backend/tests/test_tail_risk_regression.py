from pathlib import Path

from src.business.demo import demo_rows
from src.constants.workflow import RunKind, Stage
from src.models.dataset import Dataset
from src.models.run import Run
from src.services import executor


def test_tail_risk_run_still_executes_through_refactored_worker(db_session, tmp_path, monkeypatch):
    monkeypatch.setattr(executor, "ARTIFACTS", tmp_path)
    with db_session.begin() as db:
        dataset = Dataset(name="demo.csv", checksum="demo-checksum", rows=demo_rows(), author="analyst")
        db.add(dataset)
        db.flush()
        run = Run(
            dataset_id=dataset.id, label="尾部复验", parameter=0.035, actor="analyst",
            kind=RunKind.TAIL_RISK.value, sag_line=None,
        )
        db.add(run)
        db.flush()
        run_id = run.id

    job = executor.claim()
    assert job[4] == RunKind.TAIL_RISK.value
    executor.execute(job)

    with db_session() as db:
        finished = db.get(Run, run_id)
        assert finished.status == Stage.SUCCEEDED.value
        # 带挂具标记的试烧记录不进入尾部派单，候选仍是原始 7 件。
        assert len(finished.result["rows"]) == 7
        assert finished.artifact is not None
        sw201 = next(row for row in finished.result["rows"] if row["sample_id"] == "SW-201-01")
        assert sw201["decision"] == "隔离整托"

    written = list(Path(tmp_path).glob("*.csv"))
    assert len(written) == 1 and written[0].read_text(encoding="utf-8-sig").startswith("sample_id")
