"""读取当前对外生效的挂具对比完整结果（单发布指针，整体切换）。"""
from fastapi import HTTPException
from sqlalchemy import select

from src.config.settings import Session
from src.constants.workflow import PublicationKind, RunKind, Stage
from src.models.publication import Publication
from src.models.run import Run
from src.schemas.resources import run_view


def current_publication():
    """返回当前发布的挂具对比结果；重算未全部完成前沿用上一份完整结果。"""
    with Session() as db:
        pointer = db.scalar(
            select(Publication).where(Publication.kind == PublicationKind.FIXTURE_COMPARE.value)
        )
        if pointer is None:
            raise HTTPException(404, "尚无已发布的挂具对比完整结果。")
        run = db.get(Run, pointer.run_id)
        if run is None or run.status != Stage.SUCCEEDED.value or run.result is None:
            raise HTTPException(409, "发布指针指向的计算单不可用，请等待重算完成。")
        if run.kind != RunKind.FIXTURE_COMPARE.value:
            raise HTTPException(409, "发布指针类型与挂具对比不符。")
        view = run_view(run, include_result=True)
        view["published_at"] = pointer.published_at.isoformat()
        view["published_by"] = pointer.published_by
        return view
