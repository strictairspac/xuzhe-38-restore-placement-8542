from collections.abc import Iterable


def xor_all(blocks: Iterable[bytes], width: int) -> bytes:
    result = bytearray(width)
    for block in blocks:
        if len(block) != width:
            raise ValueError("unequal XOR blocks")
        for index, byte in enumerate(block):
            result[index] ^= byte
    return bytes(result)
