import json

from sqlalchemy import Engine, text

from .volume_restore import VolumeResult


DIGEST_QUERY = text("""
    SELECT volume, SHA2(UNHEX(body_hex), 256) AS sha256,
           CRC32(UNHEX(body_hex)) AS crc32, LENGTH(UNHEX(body_hex)) AS bytes
    FROM JSON_TABLE(:volumes, '$[*]' COLUMNS(
        input_order FOR ORDINALITY,
        volume VARCHAR(40) PATH '$.volume',
        body_hex LONGTEXT PATH '$.body_hex'
    )) AS restore_slices
    ORDER BY input_order
""")


def cross_check(results: list[VolumeResult], db: Engine) -> dict:
    valid = [result for result in results if result.restored_bytes is not None]
    params = {"volumes": json.dumps([
        {"volume": result.evidence["volume"], "body_hex": result.restored_bytes.hex()} for result in valid
    ])}
    with db.connect() as connection:
        actual = [dict(row) for row in connection.execute(DIGEST_QUERY, params).mappings()]
    expected = [{key: result.evidence[key] for key in ("volume", "sha256", "crc32", "bytes")} for result in valid]
    if actual != expected:
        raise ValueError("verified database byte sequence disagrees with restore signatures")
    return {"method": "mysql_sha2_crc32", "verified_volume_count": len(actual), "matched": True}
