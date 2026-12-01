from enum import StrEnum


class Role(StrEnum):
    ADMIN = "admin"
    OPERATOR = "operator"
    VIEWER = "viewer"


class Status(StrEnum):
    QUEUED = "queued"
    RUNNING = "running"
    SUCCEEDED = "succeeded"
    FAILED = "failed"


class Action(StrEnum):
    NEW_INPUT = "input.created"
    QUEUE = "run.queued"
    COMPLETE = "run.finished"
    VOLUME_INGEST = "volume.ingested"
    VOLUME_BLOCKED = "volume.blocked"
    VOLUME_CLAIM = "volume.claimed"
    VOLUME_FETCH = "volume.fetched"
    VOLUME_RECYCLE = "volume.recycled"


class VolumeState(StrEnum):
    RELEASED = "released"
    BLOCKED = "blocked"
    RECYCLED = "recycled"


class ClaimState(StrEnum):
    ACTIVE = "active"
    EXPIRED = "expired"
    CLOSED = "closed"


WRITERS = frozenset({Role.ADMIN, Role.OPERATOR})
LEASE_MS = 60_000
MAX_ATTEMPTS = 3
# 一次领取的有效期限；期限内可凭回执续取，到期后拒绝续取、允许重新领取
CLAIM_TTL_MS = 15 * 60_000
# 分卷内容保留期限；超过保留期的分卷拒绝新领取，等待到期清理回收内容
VOLUME_RETENTION_MS = 24 * 60 * 60_000
# 后台到期清理的轮询间隔
SWEEP_INTERVAL_MS = 30_000
