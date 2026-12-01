from sqlalchemy import (
    JSON, BigInteger, Boolean, Column, ForeignKey, Index, Integer, MetaData, String, Table, Text,
    UniqueConstraint,
)


metadata = MetaData()
users = Table(
    "users", metadata,
    Column("email", String(160), primary_key=True),
    Column("role", String(16), nullable=False),
    Column("password_hash", String(256), nullable=False),
)
inputs = Table(
    "input_batches", metadata,
    Column("id", String(36), primary_key=True),
    Column("label", String(100), nullable=False),
    Column("owner", String(160), ForeignKey("users.email"), nullable=False),
    Column("checksum", String(64), nullable=False),
    Column("payload", JSON, nullable=False),
    Column("is_demo", Boolean, nullable=False),
    Column("created_at_ms", BigInteger, nullable=False),
)
runs = Table(
    "runs", metadata,
    Column("id", String(36), primary_key=True),
    Column("input_id", String(36), ForeignKey("input_batches.id"), nullable=False),
    Column("actor", String(160), ForeignKey("users.email"), nullable=False),
    Column("status", String(16), nullable=False),
    Column("created_at_ms", BigInteger, nullable=False),
    Column("finished_at_ms", BigInteger),
    Column("attempts", Integer, nullable=False),
    Column("claim", String(36)),
    Column("lease_at_ms", BigInteger),
    Column("error", Text),
    Index("runs_claim_order", "status", "created_at_ms"),
)
results = Table(
    "run_evidence", metadata,
    Column("run_id", String(36), ForeignKey("runs.id"), primary_key=True),
    Column("checksum", String(64), nullable=False),
    Column("evidence", JSON, nullable=False),
)
audits = Table(
    "audit_events", metadata,
    Column("id", String(36), primary_key=True),
    # 系统触发的动作（如 worker 到期清理）没有登录用户，允许为空
    Column("actor", String(160), ForeignKey("users.email"), nullable=True),
    Column("action", String(24), nullable=False),
    Column("subject", String(36), nullable=False),
    Column("created_at_ms", BigInteger, nullable=False),
    Index("audit_created", "created_at_ms"),
)
# 重建后按分卷入库的基准带。status: released（读回校验通过并放行）/ blocked（读回校验不符）/ recycled（内容已回收）
rebuilt_volumes = Table(
    "rebuilt_volumes", metadata,
    Column("id", String(36), primary_key=True),
    Column("code", String(40), nullable=False, unique=True),
    Column("source_run_id", String(36), ForeignKey("runs.id")),
    Column("body_hex", Text),
    Column("expected_crc32", BigInteger, nullable=False),
    Column("expected_sha256", String(64), nullable=False),
    Column("readback_crc32", BigInteger),
    Column("readback_sha256", String(64)),
    Column("byte_length", Integer),
    Column("status", String(16), nullable=False),
    Column("retain_until_ms", BigInteger, nullable=False),
    Column("recycled_at_ms", BigInteger),
    Column("operator", String(160), ForeignKey("users.email"), nullable=False),
    Column("created_at_ms", BigInteger, nullable=False),
    Index("rebuilt_volumes_status", "status", "retain_until_ms"),
)
# 放行凭据独立留存，卷内容回收后仍可查询
release_credentials = Table(
    "release_credentials", metadata,
    Column("id", String(36), primary_key=True),
    Column("volume_id", String(36), ForeignKey("rebuilt_volumes.id"), nullable=False, unique=True),
    Column("volume_code", String(40), nullable=False),
    Column("checksum", String(64), nullable=False),
    Column("byte_length", Integer, nullable=False),
    Column("crc32", BigInteger, nullable=False),
    Column("sha256", String(64), nullable=False),
    Column("issued_by", String(160), ForeignKey("users.email"), nullable=False),
    Column("issued_at_ms", BigInteger, nullable=False),
    Column("recycled_at_ms", BigInteger),
)
# 校准岗对分卷的领取记录。state: active（领取期内可续取）/ expired（领取期已过，可再领）/ closed（卷已回收）
volume_claims = Table(
    "volume_claims", metadata,
    Column("id", String(36), primary_key=True),
    Column("receipt", String(36), nullable=False, unique=True),
    Column("volume_id", String(36), ForeignKey("rebuilt_volumes.id"), nullable=False),
    Column("claimant", String(160), ForeignKey("users.email"), nullable=False),
    Column("state", String(16), nullable=False),
    Column("claimed_at_ms", BigInteger, nullable=False),
    Column("expires_at_ms", BigInteger, nullable=False),
    Column("last_fetch_at_ms", BigInteger, nullable=False),
    Column("fetch_count", Integer, nullable=False),
    Column("closed_at_ms", BigInteger),
    UniqueConstraint("volume_id", "claimant", name="uq_volume_claimant"),
    Index("volume_claims_state", "state", "expires_at_ms"),
)
