from .digests import signature
from .parity import xor_all


def _stripe(index: int, parts: list[bytes], valid_length: int, missing: int | None = None) -> dict:
    pieces = [*parts, xor_all(parts, 8)]
    rows = []
    for number, data in enumerate(pieces):
        crc, sha = signature(data)
        rows.append({
            "index": number, "cartridge": f"TAPE-{number + 31}",
            "crc32": crc, "sha256": sha, "body_hex": data.hex() if number != missing else None,
        })
    return {"ordinal": index, "data_bytes": valid_length, "shards": rows}


_HEAD = [b"CAL-2026", b"-11-29::"]
_TAIL = [b"PING-014", b":A1".ljust(8, bytes(1))]
SAMPLE = {
    "restore_ticket": "ACOUSTIC-1129", "data_shards": 2, "shard_bytes": 8,
    "volumes": [{
        "code": "BASELINE-014",
        "data_sha256": signature(b"".join(_HEAD + _TAIL)[:27])[1],
        "stripes": [_stripe(0, _HEAD, 16, missing=0), _stripe(1, _TAIL, 11)],
    }],
}
