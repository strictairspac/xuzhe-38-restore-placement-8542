from sqlalchemy import select

from src.constants import CLAIM_TTL_MS, Action, ClaimState, VolumeState
from src.database import engine
from src.domain.readback import readback_signature
from src.encoding import checksum, new_id, now_ms
from src.models import rebuilt_volumes, release_credentials, volume_claims
from src.repositories.audit import record
from src.repositories.seed import upsert_by_unique


class VolumeConflict(Exception):
    """分卷已放行入库，重复提交被拒绝。"""


class VolumeUnavailable(Exception):
    """分卷不可领取或续取：未放行、已回收或超过保留期。"""


class ReceiptInvalid(Exception):
    """回执不存在、不属于当前校准员或已失效。"""


def lock_supported(connection) -> bool:
    return connection.dialect.name != "sqlite"


def ingest_volume(body: dict, operator: str) -> dict:
    """分卷入库：读回库中内容回算整卷校验码，通过才放行并签发凭据。"""
    now = now_ms()
    volume_id = new_id()
    with engine.begin() as connection:
        existing = connection.execute(
            select(rebuilt_volumes).where(rebuilt_volumes.c.code == body["code"])
        ).mappings().first()
        if existing is not None and existing["status"] != VolumeState.BLOCKED:
            raise VolumeConflict(f"volume {body['code']} is already {existing['status']}")

        crc, sha, byte_length = readback_signature(connection, body["body_hex"])
        accepted = crc == body["crc32"] and sha == body["sha256"]
        row = {
            "id": volume_id,
            "code": body["code"],
            "source_run_id": str(body["source_run_id"]) if body["source_run_id"] else None,
            "body_hex": body["body_hex"],
            "expected_crc32": body["crc32"],
            "expected_sha256": body["sha256"],
            "readback_crc32": crc,
            "readback_sha256": sha,
            "byte_length": byte_length,
            "status": VolumeState.RELEASED if accepted else VolumeState.BLOCKED,
            "retain_until_ms": now + body["retain_minutes"] * 60_000,
            "recycled_at_ms": None,
            "operator": operator,
            "created_at_ms": now,
        }
        if existing is not None:
            volume_id = existing["id"]
            row["id"] = volume_id
            # blocked 卷重新提交：原地更新，保留同一 volume_id 与凭据关联位
            connection.execute(
                rebuilt_volumes.update().where(rebuilt_volumes.c.id == volume_id).values(**row)
            )
        else:
            connection.execute(rebuilt_volumes.insert().values(**row))

        if accepted:
            credential = {
                "id": new_id(),
                "volume_id": volume_id,
                "volume_code": row["code"],
                "checksum": checksum({
                    "volume": row["code"], "body_hex": body["body_hex"],
                    "crc32": crc, "sha256": sha, "byte_length": byte_length,
                }),
                "byte_length": byte_length,
                "crc32": crc,
                "sha256": sha,
                "issued_by": operator,
                "issued_at_ms": now,
                "recycled_at_ms": None,
            }
            # blocked 卷重新放行或同 code 重入库时复用同一凭据行，避免唯一键冲突
            upsert_by_unique(connection, release_credentials, credential, "volume_id")
            record(connection, operator, Action.VOLUME_INGEST, volume_id)
        else:
            credential = None
            record(connection, operator, Action.VOLUME_BLOCKED, volume_id)
        return {"volume": row, "credential": credential, "accepted": accepted}


def list_volumes(limit: int, offset: int) -> list[dict]:
    columns = [column for column in rebuilt_volumes.c if column.name != "body_hex"]
    query = select(*columns).order_by(rebuilt_volumes.c.created_at_ms.desc(), rebuilt_volumes.c.id.desc())
    with engine.connect() as connection:
        return [dict(row) for row in connection.execute(query.limit(limit).offset(offset)).mappings()]


def get_volume(volume_id: str) -> dict | None:
    query = select(
        rebuilt_volumes, release_credentials.c.id.label("credential_id"),
        release_credentials.c.checksum.label("credential_checksum"),
        release_credentials.c.issued_at_ms.label("credential_issued_at_ms"),
        release_credentials.c.recycled_at_ms.label("credential_recycled_at_ms"),
    ).select_from(
        rebuilt_volumes.outerjoin(release_credentials, rebuilt_volumes.c.id == release_credentials.c.volume_id)
    ).where(rebuilt_volumes.c.id == volume_id)
    with engine.connect() as connection:
        row = connection.execute(query).mappings().first()
        return dict(row) if row else None


def get_credential(volume_id: str) -> dict | None:
    with engine.connect() as connection:
        row = connection.execute(
            select(release_credentials).where(release_credentials.c.volume_id == volume_id)
        ).mappings().first()
        return dict(row) if row else None


def _locked_volume(connection, volume_id: str) -> dict | None:
    query = select(rebuilt_volumes).where(rebuilt_volumes.c.id == volume_id)
    if lock_supported(connection):
        query = query.with_for_update()
    row = connection.execute(query).mappings().first()
    return dict(row) if row else None


def _locked_claim(connection, *conditions):
    query = select(volume_claims).where(*conditions)
    if lock_supported(connection):
        query = query.with_for_update()
    return connection.execute(query).mappings().first()


def open_claim(volume_id: str, claimant: str) -> dict:
    """开领或重试。同一校准员的有效领取幂等返回原回执；到期分卷拒绝新领取。"""
    now = now_ms()
    with engine.begin() as connection:
        volume = _locked_volume(connection, volume_id)
        if volume is None:
            raise VolumeUnavailable("volume not found")

        existing = _locked_claim(
            connection,
            volume_claims.c.volume_id == volume_id,
            volume_claims.c.claimant == claimant,
        )
        if existing is not None:
            existing = dict(existing)
            # 回执丢失重试：领取期限内的原领取直接返回原回执。
            # 即使卷保留期刚过，已开领的分卷在领取期限内仍可续取，原回执照样返回。
            if existing["state"] == ClaimState.ACTIVE and existing["expires_at_ms"] > now:
                return existing

        # 走到这里意味着要开新领取：已回收或超过保留期的分卷拒绝新领取
        if volume["status"] == VolumeState.RECYCLED or now > volume["retain_until_ms"]:
            raise VolumeUnavailable("volume retention expired; new claims are refused")
        if volume["status"] != VolumeState.RELEASED:
            raise VolumeUnavailable("volume is not released for claiming")

        if existing is not None:
            # 旧领取已过领取期限：原地续开并换新回执，保留 (volume_id, claimant) 唯一行
            claim = {
                "receipt": new_id(),
                "state": ClaimState.ACTIVE,
                "claimed_at_ms": now,
                "expires_at_ms": now + CLAIM_TTL_MS,
                "last_fetch_at_ms": now,
                "fetch_count": 0,
                "closed_at_ms": None,
            }
            connection.execute(
                volume_claims.update().where(volume_claims.c.id == existing["id"]).values(**claim)
            )
            renewed = dict(existing)
            renewed.update(claim)
            record(connection, claimant, Action.VOLUME_CLAIM, volume_id)
            return renewed

        claim = {
            "id": new_id(),
            "receipt": new_id(),
            "volume_id": volume_id,
            "claimant": claimant,
            "state": ClaimState.ACTIVE,
            "claimed_at_ms": now,
            "expires_at_ms": now + CLAIM_TTL_MS,
            "last_fetch_at_ms": now,
            "fetch_count": 0,
            "closed_at_ms": None,
        }
        connection.execute(volume_claims.insert().values(**claim))
        record(connection, claimant, Action.VOLUME_CLAIM, volume_id)
        return claim


def fetch_claim(receipt: str, claimant: str) -> dict:
    """凭回执续取。领取期限内可重复续取，到期或卷已回收则拒绝。"""
    now = now_ms()
    with engine.begin() as connection:
        claim = _locked_claim(
            connection,
            volume_claims.c.receipt == receipt,
            volume_claims.c.claimant == claimant,
        )
        if claim is None:
            raise ReceiptInvalid("receipt not found or owned by another claimant")
        claim = dict(claim)
        if claim["state"] != ClaimState.ACTIVE or claim["expires_at_ms"] <= now:
            if claim["state"] == ClaimState.ACTIVE:
                connection.execute(
                    volume_claims.update().where(volume_claims.c.id == claim["id"]).values(
                        state=ClaimState.EXPIRED,
                    )
                )
            raise VolumeUnavailable("claim window expired; open a new claim")

        volume = _locked_volume(connection, claim["volume_id"])
        if volume is None or volume["status"] != VolumeState.RELEASED:
            raise VolumeUnavailable("volume content is no longer available")

        connection.execute(
            volume_claims.update().where(volume_claims.c.id == claim["id"]).values(
                last_fetch_at_ms=now, fetch_count=volume_claims.c.fetch_count + 1,
            )
        )
        record(connection, claimant, Action.VOLUME_FETCH, claim["volume_id"])
        claim["fetch_count"] += 1
        claim["last_fetch_at_ms"] = now
        return {"claim": claim, "volume": volume}


def get_claim(receipt: str) -> dict | None:
    with engine.connect() as connection:
        row = connection.execute(
            select(volume_claims).where(volume_claims.c.receipt == receipt)
        ).mappings().first()
        return dict(row) if row else None


def sweep_expired(actor: str) -> dict:
    """到期清理：只回收超过保留期且不存在有效领取的分卷。逐卷独立事务，可安全重试。"""
    now = now_ms()
    with engine.connect() as connection:
        candidates = [dict(row) for row in connection.execute(
            select(rebuilt_volumes).where(
                rebuilt_volumes.c.status != VolumeState.RECYCLED,
                rebuilt_volumes.c.retain_until_ms <= now,
            )
        ).mappings()]

    recycled, protected = [], []
    for candidate in candidates:
        try:
            outcome = _recycle_one(candidate["id"], actor, now)
        except Exception:
            # 单卷失败不影响其它卷；下次重试时已回收的卷不会再出现在候选中
            continue
        if outcome is None:
            protected.append(candidate["code"])
        else:
            recycled.append(outcome)
    return {"recycled": recycled, "protected": protected, "checked_at_ms": now}


def _recycle_one(volume_id: str, actor: str, now: int) -> str | None:
    with engine.begin() as connection:
        volume = _locked_volume(connection, volume_id)
        if volume is None or volume["status"] == VolumeState.RECYCLED:
            return None
        # 守卫：仍在领取期限内的有效领取保护内容不被误删
        active = connection.execute(
            select(volume_claims.c.id).where(
                volume_claims.c.volume_id == volume_id,
                volume_claims.c.state == ClaimState.ACTIVE,
                volume_claims.c.expires_at_ms > now,
            )
        ).first()
        if active is not None:
            return None

        connection.execute(
            rebuilt_volumes.update().where(rebuilt_volumes.c.id == volume_id).values(
                status=VolumeState.RECYCLED, body_hex=None, recycled_at_ms=now,
            )
        )
        connection.execute(
            volume_claims.update().where(
                volume_claims.c.volume_id == volume_id,
                volume_claims.c.state != ClaimState.CLOSED,
            ).values(state=ClaimState.CLOSED, closed_at_ms=now)
        )
        # 放行凭据保留，仅记录回收时间，保证内容回收后仍可查
        connection.execute(
            release_credentials.update().where(release_credentials.c.volume_id == volume_id).values(
                recycled_at_ms=now,
            )
        )
        record(connection, actor, Action.VOLUME_RECYCLE, volume_id)
        return volume["code"]
