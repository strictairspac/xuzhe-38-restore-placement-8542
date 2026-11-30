from sqlalchemy import Engine

from .inputs import Payload
from .mysql_digest import cross_check
from .volume_restore import restore_volume


def compute(payload: Payload, db: Engine) -> dict:
    volumes = [restore_volume(volume, payload.data_shards, payload.shard_bytes) for volume in payload.volumes]
    cross = cross_check(volumes, db)
    cleared = [volume.evidence["volume"] for volume in volumes if volume.restored_bytes is not None]
    blocked = [volume.evidence["volume"] for volume in volumes if volume.restored_bytes is None]
    return {
        "restore_ticket": payload.restore_ticket,
        "decision": "hold_unverified_volumes" if blocked else "release_verified_volumes",
        "cleared_volumes": cleared, "blocked_volumes": blocked,
        "volumes": [volume.evidence for volume in volumes], "cross_check": cross,
    }
