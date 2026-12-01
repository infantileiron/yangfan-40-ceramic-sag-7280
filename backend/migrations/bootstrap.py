"""Schema bootstrap and lightweight additive migrations for existing volumes."""
from sqlalchemy import inspect, text

from src.models.account import Account
from src.models.audit import Event
from src.models.dataset import Dataset
from src.models.publication import Publication
from src.models.review import Review
from src.models.run import Run

SCHEMA = (Account, Dataset, Run, Review, Event, Publication)

# 旧卷里 runs 表可能缺少的列：列名 -> 补列 DDL（对历史行回填安全默认值）。
RUN_COLUMNS = {
    "kind": "ALTER TABLE runs ADD COLUMN kind VARCHAR(32) NOT NULL DEFAULT 'tail_risk'",
    "sag_line": "ALTER TABLE runs ADD COLUMN sag_line FLOAT NULL",
    "checkpoint": "ALTER TABLE runs ADD COLUMN checkpoint JSON NULL",
}
RUN_UNIQUE = "uniq_run_kind_dataset_line"
RUN_UNIQUE_CONSTRAINT = (
    f"ALTER TABLE runs ADD CONSTRAINT {RUN_UNIQUE} "
    "UNIQUE (kind, dataset_id, sag_line)"
)


def migrate(engine):
    tables = [model.__table__ for model in SCHEMA]
    Account.metadata.create_all(engine, tables=tables)
    _upgrade_runs(engine)


def _upgrade_runs(engine):
    inspector = inspect(engine)
    if "runs" not in inspector.get_table_names():
        return
    existing = {column["name"] for column in inspector.get_columns("runs")}
    constraints = {
        constraint["name"]
        for constraint in inspector.get_unique_constraints("runs")
        if constraint.get("name")
    }
    indexes = {index["name"] for index in inspector.get_indexes("runs")}
    statements = [ddl for name, ddl in RUN_COLUMNS.items() if name not in existing]
    if RUN_UNIQUE not in constraints and RUN_UNIQUE not in indexes:
        # MySQL 8 支持 ADD CONSTRAINT；SQLite 只支持建唯一索引，二者去重效果一致。
        if engine.dialect.name == "mysql":
            statements.append(RUN_UNIQUE_CONSTRAINT)
        else:
            statements.append(f"CREATE UNIQUE INDEX IF NOT EXISTS {RUN_UNIQUE} ON runs (kind, dataset_id, sag_line)")
    if not statements:
        return
    with engine.begin() as connection:
        for statement in statements:
            connection.execute(text(statement))
