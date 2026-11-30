from dataclasses import dataclass

from .digests import signature
from .inputs import Volume
from .stripe_restore import restore_stripe


@dataclass(frozen=True)
class VolumeResult:
    evidence: dict
    restored_bytes: bytes | None


def restore_volume(volume: Volume, data_shards: int, width: int) -> VolumeResult:
    stripes = [restore_stripe(stripe, data_shards, width) for stripe in volume.stripes]
    report = {"volume": volume.code, "stripes": [stripe.evidence for stripe in stripes]}
    unavailable = [item.evidence["stripe"] for item in stripes if item.data is None]
    if unavailable:
        return VolumeResult({**report, "status": "incomplete_stripes", "unavailable_stripes": unavailable}, None)

    restored = b"".join(item.data for item in stripes)
    crc, sha = signature(restored)
    report.update({"bytes": len(restored), "crc32": crc, "sha256": sha, "unavailable_stripes": []})
    if sha != volume.data_sha256:
        return VolumeResult({**report, "status": "volume_digest_mismatch"}, None)
    return VolumeResult({**report, "status": "restorable"}, restored)
