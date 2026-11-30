from typing import Annotated

from pydantic import AfterValidator, BaseModel, ConfigDict, Field, model_validator

from .digests import normalize_hex, normalize_sha256


Code = Annotated[str, Field(min_length=1, max_length=40, pattern=r"^[A-Z0-9][A-Z0-9_-]*$")]
SHA256 = Annotated[str, AfterValidator(normalize_sha256)]
HexBody = Annotated[str, Field(min_length=2, max_length=4096), AfterValidator(normalize_hex)]


class StrictRecord(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)


class Shard(StrictRecord):
    index: int = Field(ge=0, le=8)
    cartridge: Code
    crc32: int = Field(ge=0, le=2**32 - 1)
    sha256: SHA256
    body_hex: HexBody | None


class Stripe(StrictRecord):
    ordinal: int = Field(ge=0, le=39)
    data_bytes: int = Field(ge=1, le=16_384)
    shards: list[Shard] = Field(min_length=3, max_length=9)


class Volume(StrictRecord):
    code: Code
    data_sha256: SHA256
    stripes: list[Stripe] = Field(min_length=1, max_length=40)

    @model_validator(mode="after")
    def ordered_stripes(self):
        if [stripe.ordinal for stripe in self.stripes] != list(range(len(self.stripes))):
            raise ValueError("supply a contiguous stripe manifest ordered from zero")
        return self


class Payload(StrictRecord):
    restore_ticket: Code
    data_shards: int = Field(ge=2, le=8)
    shard_bytes: int = Field(ge=1, le=2048)
    volumes: list[Volume] = Field(min_length=1, max_length=8)

    @model_validator(mode="after")
    def validate_geometry(self):
        if len(set(volume.code for volume in self.volumes)) != len(self.volumes):
            raise ValueError("volume labels must be distinct")
        if sum(len(volume.stripes) for volume in self.volumes) > 40:
            raise ValueError("request exceeds the 40-stripe restore limit")
        for volume in self.volumes:
            for stripe in volume.stripes:
                if sorted(shard.index for shard in stripe.shards) != list(range(self.data_shards + 1)):
                    raise ValueError("each stripe needs a manifest entry for every data shard and its parity shard")
                if len({shard.cartridge for shard in stripe.shards}) != len(stripe.shards):
                    raise ValueError("a stripe cannot trust two shards stored on the same cartridge")
                if stripe.data_bytes > self.shard_bytes * self.data_shards:
                    raise ValueError("stripe data exceeds declared chunk geometry")
        return self
