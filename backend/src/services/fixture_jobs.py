"""挂具对比计算单的断点续跑与整单发布。

一次认领只推进一批窑道：已完成窑道的结论保存在 runs.checkpoint 里，中断后
重算不重复已完成窑道；所有窑道都有结论后才一次性写入发布指针，期间读取方
继续沿用上一份完整结果。
"""
import logging

from sqlalchemy import select, update
from sqlalchemy.exc import IntegrityError

from src.business.fixture_compare import compare_lane, group_lanes
from src.config.settings import Session
from src.constants.workflow import PublicationKind, RunKind, Stage
from src.models.base import utcnow
from src.models.dataset import Dataset
from src.models.publication import Publication
from src.models.run import Run
from src.services.audit import record

log = logging.getLogger(__name__)


def validate_fixture_rows(rows):
    """挂具对比只接受带挂具类型与烧次编号的试烧记录。"""
    if not rows:
        raise ValueError("缺少新旧挂具试烧记录，无法配对。")
    for row in rows:
        fixture = row.get("fixture")
        batch = row.get("firing_batch")
        if not fixture or not batch:
            raise ValueError("挂具对比数据必须填写挂具类型与烧次编号。")
    return rows


def _load_run(db, run_id):
    run = db.get(Run, run_id)
    if run is None or run.kind != RunKind.FIXTURE_COMPARE.value:
        raise ValueError(f"挂具对比计算单 {run_id} 不存在或类型不符。")
    return run


def advance(run_id, lease):
    """推进一个窑道并落 checkpoint；全部完成时汇总并一次性发布。

    返回 True 表示计算单已进入终态（成功/失败），False 表示仍需后续认领。
    """
    with Session.begin() as db:
        run = _load_run(db, run_id)
        if run.lease != lease or run.status != Stage.RUNNING.value:
            return True
        dataset = db.get(Dataset, run.dataset_id)
        rows = validate_fixture_rows(dataset.rows)
        checkpoint = run.checkpoint or {"lanes": {}, "order": []}
        lanes = group_lanes(rows)
        order = checkpoint.get("order") or list(lanes)
        done = checkpoint.get("lanes", {})

        pending = [lane for lane in order if lane not in done]
        if not pending:
            # checkpoint 已覆盖全部窑道（常见于发布步骤本身被中断后重试）。
            pass
        else:
            lane_id = pending[0]
            done[lane_id] = compare_lane(lane_id, lanes[lane_id], run.sag_line)
            checkpoint = {"lanes": done, "order": order}

        all_done = len(done) == len(order) and set(done) == set(order)
        if not all_done:
            db.execute(
                update(Run)
                .where(Run.id == run_id, Run.lease == lease, Run.status == Stage.RUNNING.value)
                .values(checkpoint=checkpoint)
            )
            record(db, "worker", "fixture_lane_checkpoint", run_id)
            return False

        result = _assemble(run, done, order)
        _publish(db, run_id, run.actor)
        change = db.execute(
            update(Run)
            .where(Run.id == run_id, Run.lease == lease, Run.status == Stage.RUNNING.value)
            .values(
                status=Stage.SUCCEEDED.value, result=result, checkpoint=checkpoint,
                error=None, finished_at=utcnow(),
            )
        )
        if change.rowcount:
            record(db, "worker", f"run_{Stage.SUCCEEDED.value}", run_id)
            record(db, "worker", "fixture_result_published", run_id)
        return True


def _publish(db, run_id, actor):
    """在同一事务内把单例发布指针指向新单据；并发插入冲突时回退为更新。"""
    pointer = db.scalar(
        select(Publication).where(Publication.kind == PublicationKind.FIXTURE_COMPARE.value)
    )
    if pointer is not None:
        pointer.run_id = run_id
        pointer.published_by = actor
        return
    try:
        # 保存点让唯一约束冲突可回退，而不是把整个计算单判为失败。
        with db.begin_nested():
            db.add(Publication(
                kind=PublicationKind.FIXTURE_COMPARE.value, run_id=run_id, published_by=actor,
            ))
    except IntegrityError:
        existing = db.scalar(
            select(Publication)
            .where(Publication.kind == PublicationKind.FIXTURE_COMPARE.value)
            .with_for_update()
        )
        existing.run_id = run_id
        existing.published_by = actor


def _assemble(run, done, order):
    lane_results = [done[lane] for lane in order]
    concluded = [item for item in lane_results if item["status"] == "结论可发布"]
    insufficient = [item for item in lane_results if item["status"] == "证据不足"]
    return {
        "summary": (
            f"{len(concluded)} 个窑道给出新旧挂具超线概率差，"
            f"{len(insufficient)} 个窑道配对不足、证据不足。"
        ),
        "sag_line_mm": run.sag_line,
        "confidence_level": 0.9,
        "min_pairs": 2,
        "lane_results": lane_results,
        "metrics": [
            {"label": "参与比较窑道", "value": len(lane_results)},
            {"label": "结论可发布窑道", "value": len(concluded)},
            {"label": "证据不足窑道", "value": len(insufficient)},
        ],
        "notes": [
            "概率差为旧挂具超线率减新挂具超线率，正值表示换新挂具后严重下垂减少。",
            "配对单位是同窑道、同烧次的新旧挂具试烧托盘，每个成对烧次权重相同。",
            "区间为成对烧次差值的 90% t 区间；配对少于 2 对的窑道只标记证据不足，不做外推。",
            "结果以提交计算时的数据快照为准；重算未全部完成前继续沿用上一份完整结果。",
        ],
    }


def fail_run(run_id, lease, message):
    """计算口径不成立时把单据置为失败，但不动当前发布指针。"""
    with Session.begin() as db:
        change = db.execute(
            update(Run)
            .where(Run.id == run_id, Run.lease == lease, Run.status == Stage.RUNNING.value)
            .values(status=Stage.FAILED.value, error=message, finished_at=utcnow())
        )
        if change.rowcount:
            record(db, "worker", f"run_{Stage.FAILED.value}", run_id)
    log.warning("Fixture run %s failed: %s", run_id, message)
