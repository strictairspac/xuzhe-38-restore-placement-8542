from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query, Response

from src.repositories.volumes import (
    ReceiptInvalid,
    VolumeConflict,
    VolumeUnavailable,
    fetch_claim,
    get_claim,
    get_credential,
    get_volume,
    ingest_volume,
    list_volumes,
    open_claim,
    sweep_expired,
)
from src.schemas.calibration import ClaimRequest, VolumeIngest
from src.security.access import Actor, actor, can_write
from src.services.evidence import volume_export


router = APIRouter(prefix="/api/calibration", tags=["calibration"])


@router.get("/volumes", dependencies=[Depends(actor)])
def volumes(limit: int = Query(20, ge=1, le=100), offset: int = Query(0, ge=0)):
    return {"items": list_volumes(limit, offset), "limit": limit, "offset": offset}


@router.get("/volumes/{volume_id}", dependencies=[Depends(actor)])
def volume_detail(volume_id: UUID):
    row = get_volume(str(volume_id))
    if row is None:
        raise HTTPException(404, "Volume not found")
    return row


@router.post("/volumes", status_code=201)
def ingest(body: VolumeIngest, current: Actor = Depends(can_write)):
    try:
        outcome = ingest_volume(body.model_dump(mode="json"), current.email)
    except VolumeConflict as error:
        raise HTTPException(409, str(error)) from error
    if not outcome["accepted"]:
        raise HTTPException(
            422,
            {
                "detail": "Readback checksum mismatch; volume held as blocked and not released",
                "expected": {
                    "crc32": outcome["volume"]["expected_crc32"],
                    "sha256": outcome["volume"]["expected_sha256"],
                },
                "readback": {
                    "crc32": outcome["volume"]["readback_crc32"],
                    "sha256": outcome["volume"]["readback_sha256"],
                },
            },
        )
    return outcome


@router.post("/claims", status_code=201)
def claim(body: ClaimRequest, current: Actor = Depends(can_write)):
    try:
        return open_claim(str(body.volume_id), current.email)
    except VolumeUnavailable as error:
        raise HTTPException(410, str(error)) from error


@router.get("/claims/{receipt}", dependencies=[Depends(actor)])
def claim_detail(receipt: UUID):
    row = get_claim(str(receipt))
    if row is None:
        raise HTTPException(404, "Receipt not found")
    return row


@router.post("/claims/{receipt}/fetch")
def fetch(receipt: UUID, current: Actor = Depends(can_write)):
    try:
        outcome = fetch_claim(str(receipt), current.email)
    except ReceiptInvalid as error:
        raise HTTPException(404, str(error)) from error
    except VolumeUnavailable as error:
        raise HTTPException(410, str(error)) from error
    volume = outcome["volume"]
    claim = outcome["claim"]
    return Response(
        volume_export(volume, claim),
        media_type="application/json",
        headers={"Cache-Control": "no-store"},
    )


@router.get("/volumes/{volume_id}/credential", dependencies=[Depends(actor)])
def credential(volume_id: UUID):
    # 卷内容回收后凭据仍可查：独立表，不随 body_hex 清除
    row = get_credential(str(volume_id))
    if row is None:
        raise HTTPException(404, "Release credential not found")
    return row


@router.post("/sweep")
def sweep(current: Actor = Depends(can_write)):
    return sweep_expired(current.email)
