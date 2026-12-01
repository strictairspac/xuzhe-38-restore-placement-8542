import hashlib
import zlib

from sqlalchemy import text


# 入库后从数据库读回内容，由数据库独立回算整卷校验码
READBACK_QUERY = text(
    "SELECT SHA2(UNHEX(:body_hex), 256) AS sha256,"
    " CRC32(UNHEX(:body_hex)) AS crc32,"
    " LENGTH(UNHEX(:body_hex)) AS byte_length"
)


def readback_signature(connection, body_hex: str) -> tuple[int, str, int]:
    """返回 (crc32, sha256, byte_length)。MySQL 走内置函数，其它方言用 Python 回算。"""
    if connection.dialect.name == "mysql":
        row = connection.execute(READBACK_QUERY, {"body_hex": body_hex}).mappings().one()
        return int(row["crc32"]), row["sha256"].lower(), int(row["byte_length"])
    body = bytes.fromhex(body_hex)
    return zlib.crc32(body), hashlib.sha256(body).hexdigest(), len(body)
