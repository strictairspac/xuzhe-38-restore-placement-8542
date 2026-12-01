import hashlib
import zlib

import pytest

from src import constants
from src.encoding import now_ms
from src.repositories import volumes as volumes_repo


BODY = b"PING-014::A1\x00\x00\x00\x00"
BODY_HEX = BODY.hex()
CRC = zlib.crc32(BODY)
SHA = hashlib.sha256(BODY).hexdigest()


def ingest(client, headers, *, code="BASELINE-014", body_hex=BODY_HEX, crc32=CRC, sha256=SHA,
           retain_minutes=60):
    return client.post(
        "/api/calibration/volumes",
        headers=headers,
        json={
            "code": code, "body_hex": body_hex, "crc32": crc32, "sha256": sha256,
            "retain_minutes": retain_minutes,
        },
    )


def test_ingest_readback_checksum_then_releases_credential(client, auth_headers):
    test_client, _ = client
    response = ingest(test_client, auth_headers["operator"])
    assert response.status_code == 201, response.text
    outcome = response.json()
    assert outcome["accepted"] is True
    assert outcome["volume"]["status"] == "released"
    # 校验码来自数据库读回，而非直接采用请求值
    assert outcome["volume"]["readback_sha256"] == SHA
    assert outcome["credential"]["sha256"] == SHA

    volume_id = outcome["volume"]["id"]
    credential = test_client.get(
        f"/api/calibration/volumes/{volume_id}/credential", headers=auth_headers["viewer"],
    )
    assert credential.status_code == 200
    assert credential.json()["volume_code"] == "BASELINE-014"


def test_ingest_with_wrong_checksum_is_blocked_and_not_released(client, auth_headers):
    test_client, _ = client
    response = ingest(test_client, auth_headers["operator"], crc32=CRC ^ 0xFFFF)
    assert response.status_code == 422
    detail = response.json()["detail"]
    assert detail["readback"]["crc32"] == CRC
    assert detail["expected"]["crc32"] == CRC ^ 0xFFFF

    listing = test_client.get("/api/calibration/volumes", headers=auth_headers["viewer"]).json()
    blocked = listing["items"][0]
    assert blocked["status"] == "blocked"
    assert test_client.get(
        f"/api/calibration/volumes/{blocked['id']}/credential", headers=auth_headers["viewer"],
    ).status_code == 404

    # blocked 卷允许重新提交，通过后原地放行
    retry = ingest(test_client, auth_headers["operator"])
    assert retry.status_code == 201
    assert retry.json()["volume"]["id"] == blocked["id"]
    assert retry.json()["volume"]["status"] == "released"

    # 凭据行按 volume_id 复用，内容回收后仍可查
    credential = test_client.get(
        f"/api/calibration/volumes/{blocked['id']}/credential", headers=auth_headers["viewer"],
    )
    assert credential.status_code == 200
    assert credential.json()["volume_code"] == "BASELINE-014"
    assert credential.json()["sha256"] == SHA


def test_viewer_cannot_ingest_or_claim(client, auth_headers):
    test_client, _ = client
    denied = ingest(test_client, auth_headers["viewer"])
    assert denied.status_code == 403

    released = ingest(test_client, auth_headers["operator"]).json()
    refused = test_client.post(
        "/api/calibration/claims", headers=auth_headers["viewer"],
        json={"volume_id": released["volume"]["id"]},
    )
    assert refused.status_code == 403


def test_claim_retry_returns_same_receipt_within_window(client, auth_headers):
    test_client, _ = client
    volume_id = ingest(test_client, auth_headers["operator"]).json()["volume"]["id"]

    first = test_client.post(
        "/api/calibration/claims", headers=auth_headers["operator"],
        json={"volume_id": volume_id},
    )
    assert first.status_code == 201
    receipt = first.json()["receipt"]

    # 开领回执丢失后重试：返回原回执而不是新领取
    second = test_client.post(
        "/api/calibration/claims", headers=auth_headers["operator"],
        json={"volume_id": volume_id},
    )
    assert second.status_code == 201
    assert second.json()["receipt"] == receipt
    assert second.json()["id"] == first.json()["id"]


def test_receipt_allows_repeated_fetch_within_claim_window(client, auth_headers):
    test_client, _ = client
    volume_id = ingest(test_client, auth_headers["operator"]).json()["volume"]["id"]
    receipt = test_client.post(
        "/api/calibration/claims", headers=auth_headers["operator"],
        json={"volume_id": volume_id},
    ).json()["receipt"]

    for expected_count in (1, 2, 3):
        response = test_client.post(
            f"/api/calibration/claims/{receipt}/fetch", headers=auth_headers["operator"],
        )
        assert response.status_code == 200, response.text
        payload = response.json()
        assert payload["body_hex"] == BODY_HEX
        assert payload["sha256"] == SHA

    detail = test_client.get(
        f"/api/calibration/claims/{receipt}", headers=auth_headers["operator"],
    ).json()
    assert detail["fetch_count"] == 3
    assert detail["state"] == "active"


def test_foreign_receipt_is_rejected(client, auth_headers):
    test_client, _ = client
    volume_id = ingest(test_client, auth_headers["operator"]).json()["volume"]["id"]
    receipt = test_client.post(
        "/api/calibration/claims", headers=auth_headers["operator"],
        json={"volume_id": volume_id},
    ).json()["receipt"]

    # admin 持别人的回执不能续取
    response = test_client.post(
        f"/api/calibration/claims/{receipt}/fetch", headers=auth_headers["admin"],
    )
    assert response.status_code == 404


def test_expired_claim_refuses_fetch_but_allows_new_claim(client, auth_headers, monkeypatch):
    test_client, _ = client
    start = now_ms()
    clock = {"value": start}
    monkeypatch.setattr(volumes_repo, "now_ms", lambda: clock["value"])

    volume_id = ingest(test_client, auth_headers["operator"]).json()["volume"]["id"]
    receipt = test_client.post(
        "/api/calibration/claims", headers=auth_headers["operator"],
        json={"volume_id": volume_id},
    ).json()["receipt"]

    # 越过领取期限：续取被拒
    clock["value"] = start + constants.CLAIM_TTL_MS + 1
    expired_fetch = test_client.post(
        f"/api/calibration/claims/{receipt}/fetch", headers=auth_headers["operator"],
    )
    assert expired_fetch.status_code == 410

    # 旧领取已到期，重新领取得到新回执
    renewed = test_client.post(
        "/api/calibration/claims", headers=auth_headers["operator"],
        json={"volume_id": volume_id},
    )
    assert renewed.status_code == 201
    assert renewed.json()["receipt"] != receipt
    new_receipt = renewed.json()["receipt"]
    assert test_client.post(
        f"/api/calibration/claims/{new_receipt}/fetch", headers=auth_headers["operator"],
    ).status_code == 200


def test_retained_volume_with_active_claim_is_protected_from_sweep(client, auth_headers, monkeypatch):
    test_client, _ = client
    start = now_ms()
    clock = {"value": start}
    monkeypatch.setattr(volumes_repo, "now_ms", lambda: clock["value"])

    volume_id = ingest(
        test_client, auth_headers["operator"], retain_minutes=1,
    ).json()["volume"]["id"]
    receipt = test_client.post(
        "/api/calibration/claims", headers=auth_headers["operator"],
        json={"volume_id": volume_id},
    ).json()["receipt"]

    # 超过卷保留期，但领取仍在领取期限内
    clock["value"] = start + 61_000
    sweep = test_client.post("/api/calibration/sweep", headers=auth_headers["admin"])
    assert sweep.status_code == 200
    assert sweep.json()["recycled"] == []
    assert sweep.json()["protected"] == ["BASELINE-014"]

    # 内容仍可凭回执续取
    assert test_client.post(
        f"/api/calibration/claims/{receipt}/fetch", headers=auth_headers["operator"],
    ).status_code == 200

    # 保留期已过但领取仍在窗口内：重试开领返回原回执（已开领的不按新领取拒绝）
    retry = test_client.post(
        "/api/calibration/claims", headers=auth_headers["operator"],
        json={"volume_id": volume_id},
    )
    assert retry.status_code == 201
    assert retry.json()["receipt"] == receipt

    # 其他校准员此时发起的是新领取，到期分卷必须拒绝
    other = test_client.post(
        "/api/calibration/claims", headers=auth_headers["admin"],
        json={"volume_id": volume_id},
    )
    assert other.status_code == 410


def test_sweep_recycles_after_claim_window_and_keeps_credential(client, auth_headers, monkeypatch):
    test_client, _ = client
    start = now_ms()
    clock = {"value": start}
    monkeypatch.setattr(volumes_repo, "now_ms", lambda: clock["value"])

    outcome = ingest(test_client, auth_headers["operator"], retain_minutes=1).json()
    volume_id = outcome["volume"]["id"]
    receipt = test_client.post(
        "/api/calibration/claims", headers=auth_headers["operator"],
        json={"volume_id": volume_id},
    ).json()["receipt"]

    # 同时越过保留期和领取期限
    clock["value"] = start + constants.CLAIM_TTL_MS + 61_000
    first_sweep = test_client.post("/api/calibration/sweep", headers=auth_headers["admin"])
    assert first_sweep.status_code == 200
    assert first_sweep.json()["recycled"] == ["BASELINE-014"]

    volume = test_client.get(
        f"/api/calibration/volumes/{volume_id}", headers=auth_headers["operator"],
    ).json()
    assert volume["status"] == "recycled"
    assert volume["body_hex"] is None

    # 清理重试：已回收卷被跳过，不产生误删或重复动作
    second_sweep = test_client.post("/api/calibration/sweep", headers=auth_headers["admin"])
    assert second_sweep.json()["recycled"] == []

    # 旧领取已关闭，续取被拒；新领取同样被拒
    assert test_client.post(
        f"/api/calibration/claims/{receipt}/fetch", headers=auth_headers["operator"],
    ).status_code == 410
    new_claim = test_client.post(
        "/api/calibration/claims", headers=auth_headers["operator"],
        json={"volume_id": volume_id},
    )
    assert new_claim.status_code == 410

    # 卷内容回收后，放行凭据仍可查
    credential = test_client.get(
        f"/api/calibration/volumes/{volume_id}/credential", headers=auth_headers["viewer"],
    )
    assert credential.status_code == 200
    assert credential.json()["sha256"] == SHA
    assert credential.json()["recycled_at_ms"] is not None


def test_sweep_never_touch_unexpired_volume(client, auth_headers, monkeypatch):
    test_client, _ = client
    start = now_ms()
    clock = {"value": start}
    monkeypatch.setattr(volumes_repo, "now_ms", lambda: clock["value"])

    outcome = ingest(test_client, auth_headers["operator"], retain_minutes=60).json()
    volume_id = outcome["volume"]["id"]
    clock["value"] = start + 1_000
    result = test_client.post("/api/calibration/sweep", headers=auth_headers["admin"]).json()
    assert result["recycled"] == [] and result["protected"] == []

    volume = test_client.get(
        f"/api/calibration/volumes/{volume_id}", headers=auth_headers["operator"],
    ).json()
    assert volume["status"] == "released"
    assert volume["body_hex"] == BODY_HEX


def test_duplicate_released_volume_conflicts(client, auth_headers):
    test_client, _ = client
    assert ingest(test_client, auth_headers["operator"]).status_code == 201
    duplicate = ingest(test_client, auth_headers["admin"])
    assert duplicate.status_code == 409


def test_sweep_is_retry_safe_after_partial_failure(client, auth_headers, monkeypatch):
    test_client, engine = client
    start = now_ms()
    clock = {"value": start}
    monkeypatch.setattr(volumes_repo, "now_ms", lambda: clock["value"])

    first_id = ingest(test_client, auth_headers["operator"], code="BASELINE-014", retain_minutes=1)
    second = ingest(test_client, auth_headers["operator"], code="BASELINE-015", retain_minutes=1)
    assert first_id.status_code == 201 and second.status_code == 201

    clock["value"] = start + 61_000
    # 让第一卷回收成功后、第二卷处理时抛错
    original = volumes_repo._recycle_one
    calls = {"n": 0}

    def flaky(volume_id, actor, now):
        calls["n"] += 1
        if calls["n"] == 2:
            raise RuntimeError("simulated cleanup failure")
        return original(volume_id, actor, now)

    monkeypatch.setattr(volumes_repo, "_recycle_one", flaky)
    outcome = test_client.post("/api/calibration/sweep", headers=auth_headers["admin"]).json()
    assert len(outcome["recycled"]) == 1

    # 重试：第一卷跳过，第二卷正常回收，可续取语义未被破坏
    monkeypatch.setattr(volumes_repo, "_recycle_one", original)
    retry = test_client.post("/api/calibration/sweep", headers=auth_headers["admin"]).json()
    assert retry["recycled"] == ["BASELINE-015"]


def test_worker_sweep_without_actor_writes_null_audit_under_foreign_keys(client, auth_headers, monkeypatch):
    test_client, engine = client
    start = now_ms()
    clock = {"value": start}
    monkeypatch.setattr(volumes_repo, "now_ms", lambda: clock["value"])

    ingest(test_client, auth_headers["operator"], code="BASELINE-014", retain_minutes=1)
    clock["value"] = start + 61_000
    # worker 路径：无登录用户。外键强制开启时也必须成功落审计
    outcome = volumes_repo.sweep_expired(None)
    assert outcome["recycled"] == ["BASELINE-014"]

    from sqlalchemy import text
    with engine.connect() as connection:
        actor, action = connection.execute(text(
            "SELECT actor, action FROM audit_events WHERE action = 'volume.recycled'"
        )).one()
    assert actor is None and action == "volume.recycled"
