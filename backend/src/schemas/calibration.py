from typing import Annotated
from uuid import UUID

from pydantic import AfterValidator, BaseModel, ConfigDict, Field

from src.domain.digests import normalize_hex
from src.domain.inputs import Code, SHA256


IngestHex = Annotated[str, Field(min_length=2, max_length=512_000), AfterValidator(normalize_hex)]


class VolumeIngest(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    code: Code
    body_hex: IngestHex
    crc32: int = Field(ge=0, le=2**32 - 1)
    sha256: SHA256
    source_run_id: UUID | None = None
    retain_minutes: int = Field(default=24 * 60, ge=1, le=7 * 24 * 60)


class ClaimRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    volume_id: UUID
