import logging

from fastapi import HTTPException
from redis.exceptions import RedisError
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError

from src.business.profile import PROFILE
from src.config.settings import Session, redis
from src.constants.workflow import RunKind
from src.models.run import Run
from src.schemas.resources import run_view
from src.services import datasets
from src.services.audit import record
from src.services.fixture_jobs import validate_fixture_rows

WAKE_KEY = "workbench:wake"
logger = logging.getLogger(__name__)


def require(db, run_id):
    run = db.get(Run, run_id)
    if run is None:
        raise HTTPException(404, "计算单不存在。")
    return run


def list_runs():
    with Session() as db:
        return [run_view(run) for run in db.scalars(select(Run).order_by(Run.created_at.desc(), Run.id.desc()))]


def _validate_fixture_request(body, dataset):
    line_control = PROFILE["fixture_compare"]["sag_line"]
    sag_line = body.sag_line_mm
    if sag_line is None:
        raise HTTPException(422, "挂具对比必须提交高挠度线（sag_line_mm）。")
    if not line_control["min"] <= sag_line <= line_control["max"]:
        raise HTTPException(422, f"「{line_control['label']}」超出允许范围。")
    try:
        validate_fixture_rows(dataset.rows)
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc
    return sag_line


def submit(body, actor):
    kind = body.kind.value if isinstance(body.kind, RunKind) else body.kind
    if kind == RunKind.FIXTURE_COMPARE.value:
        # 尾概率线参数在挂具对比中不使用，固定为 0 以便落库与去重。
        parameter, sag_line = 0.0, None
    else:
        control = PROFILE["parameter"]
        if body.parameter is None:
            raise HTTPException(422, f"「{control['label']}」不能为空。")
        if not control["min"] <= body.parameter <= control["max"]:
            raise HTTPException(422, f"「{control['label']}」超出允许范围。")
        parameter, sag_line = body.parameter, None

    with Session.begin() as db:
        dataset = datasets.require(db, body.dataset_id)
        if kind == RunKind.FIXTURE_COMPARE.value:
            sag_line = _validate_fixture_request(body, dataset)
        run = Run(
            dataset_id=body.dataset_id, label=body.label, parameter=parameter, actor=actor,
            kind=kind, sag_line=sag_line,
        )
        db.add(run)
        try:
            db.flush()
        except IntegrityError as exc:
            raise HTTPException(409, "同数据版本与参数的计算单已存在，请直接查看原计算单。") from exc
        record(db, actor, "run_queued", run.id)
        response = run_view(run)
    try:
        with redis.pipeline() as commands:
            commands.lpush(WAKE_KEY, run.id)
            commands.ltrim(WAKE_KEY, 0, 99)
            commands.execute()
    except RedisError:
        logger.warning("Redis wake signal failed for %s. Worker will poll the database.", run.id)
    return response
