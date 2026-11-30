from dataclasses import dataclass

from .digests import signature
from .inputs import Stripe
from .parity import xor_all
from .shard_integrity import validate


@dataclass(frozen=True)
class StripeResult:
    evidence: dict
    data: bytes | None


def restore_stripe(stripe: Stripe, data_shards: int, width: int) -> StripeResult:
    pieces = sorted(stripe.shards, key=lambda shard: shard.index)
    present = {}
    evidence = []
    for shard in pieces:
        status, data = validate(shard, width)
        evidence.append({"index": shard.index, "cartridge": shard.cartridge, "integrity": status})
        if data is not None:
            present[shard.index] = data

    failures = [shard for shard in pieces if shard.index not in present]
    output = {"stripe": stripe.ordinal, "shards": evidence, "reconstructed_index": None}
    if len(failures) > 1:
        return StripeResult({**output, "status": "too_many_failed_shards"}, None)
    if failures:
        damaged = failures[0]
        rebuilt = xor_all(present.values(), width)
        if signature(rebuilt) != (damaged.crc32, damaged.sha256):
            return StripeResult({**output, "status": "parity_reconstruction_mismatch"}, None)
        present[damaged.index] = rebuilt
        output["reconstructed_index"] = damaged.index
    elif any(xor_all(present.values(), width)):
        return StripeResult({**output, "status": "parity_disagreement"}, None)

    ordered_data = b"".join(present[index] for index in range(data_shards))
    if any(ordered_data[stripe.data_bytes:]):
        return StripeResult({**output, "status": "nonzero_padding"}, None)
    return StripeResult(
        {**output, "status": "reconstructed" if failures else "intact"},
        ordered_data[:stripe.data_bytes],
    )
