import hashlib
import re
import zlib


SHA_PATTERN = re.compile(r"[0-9a-f]{64}", re.IGNORECASE | re.ASCII)
HEX_PATTERN = re.compile(r"(?:[0-9a-fA-F]{2})+")


def normalize_sha256(value: str) -> str:
    if not SHA_PATTERN.fullmatch(value):
        raise ValueError("SHA-256 must contain 64 hexadecimal characters")
    return value.lower()


def normalize_hex(value: str) -> str:
    if not HEX_PATTERN.fullmatch(value):
        raise ValueError("shard body must be whole bytes represented as hexadecimal")
    return value.lower()


def signature(block: bytes) -> tuple[int, str]:
    return zlib.crc32(block), hashlib.sha256(block).hexdigest()
