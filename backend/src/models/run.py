from datetime import datetime

from sqlalchemy import JSON, ForeignKey, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from src.constants.workflow import RunKind, Stage
from src.models.base import Base, new_id, utcnow


class Run(Base):
    __tablename__ = "runs"
    __table_args__ = (
        UniqueConstraint("kind", "dataset_id", "sag_line", name="uniq_run_kind_dataset_line"),
    )
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    dataset_id: Mapped[str] = mapped_column(ForeignKey("datasets.id"), index=True)
    label: Mapped[str] = mapped_column(String(100))
    parameter: Mapped[float]
    actor: Mapped[str] = mapped_column(String(160))
    kind: Mapped[str] = mapped_column(String(32), default=RunKind.TAIL_RISK.value, index=True)
    sag_line: Mapped[float | None]
    checkpoint: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    status: Mapped[str] = mapped_column(String(20), default=Stage.QUEUED.value, index=True)
    result: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    artifact: Mapped[str | None] = mapped_column(String(100))
    error: Mapped[str | None] = mapped_column(Text)
    lease: Mapped[str | None] = mapped_column(String(36))
    attempts: Mapped[int] = mapped_column(default=0)
    started_at: Mapped[datetime | None]
    finished_at: Mapped[datetime | None]
    created_at: Mapped[datetime] = mapped_column(default=utcnow)
