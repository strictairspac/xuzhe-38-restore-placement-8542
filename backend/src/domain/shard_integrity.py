from .digests import signature
from .inputs import Shard


def validate(shard: Shard, width: int) -> tuple[str, bytes | None]:
    if shard.body_hex is None:
        return "missing", None
    data = bytes.fromhex(shard.body_hex)
    if len(data) != width:
        return "short_or_oversized", None
    crc, sha = signature(data)
    if crc != shard.crc32 or sha != shard.sha256:
        return "checksum_mismatch", None
    return "valid", data
