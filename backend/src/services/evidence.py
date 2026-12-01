from src.encoding import canonical


def make_export(profile: dict, run: dict) -> str:
    return canonical({
        "project": profile["project"], "direction": profile["direction"],
        "run_id": run["id"], "input_id": run["input_id"], "checksum": run["checksum"],
        "evidence": run["evidence"],
    })


def volume_export(volume: dict, claim: dict) -> str:
    return canonical({
        "volume_id": volume["id"],
        "volume_code": volume["code"],
        "receipt": claim["receipt"],
        "body_hex": volume["body_hex"],
        "crc32": volume["readback_crc32"],
        "sha256": volume["readback_sha256"],
        "byte_length": volume["byte_length"],
        "fetched_at_ms": claim["last_fetch_at_ms"],
    })
