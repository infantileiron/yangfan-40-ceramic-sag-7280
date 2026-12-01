from enum import Enum


class Role(str, Enum):
    ANALYST = "analyst"
    REVIEWER = "reviewer"
    VIEWER = "viewer"


class Stage(str, Enum):
    QUEUED = "queued"
    RUNNING = "running"
    SUCCEEDED = "succeeded"
    FAILED = "failed"


class RunKind(str, Enum):
    TAIL_RISK = "tail_risk"
    FIXTURE_COMPARE = "fixture_compare"


class PublicationKind(str, Enum):
    FIXTURE_COMPARE = "fixture_compare"


class Decision(str, Enum):
    APPROVE = "approve"
    HOLD = "hold"
