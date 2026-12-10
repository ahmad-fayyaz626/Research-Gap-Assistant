"""Parser-independent, immutable evidence and coverage from one PDF version."""

from hashlib import sha256
from math import isfinite
from typing import Literal, Self

from pydantic import Field, model_validator

from .contracts import Contract, SourceText, Text


class SourceLine(Contract):
    start: int = Field(ge=0)
    end: int = Field(gt=0)
    box: tuple[float, float, float, float]

    @model_validator(mode="after")
    def validate_geometry(self) -> Self:
        x0, y0, x1, y1 = self.box
        if self.start >= self.end or not all(map(isfinite, self.box)) or x0 >= x1 or y0 >= y1:
            raise ValueError("invalid source span or geometry")
        return self


class DocumentRegion(Contract):
    id: Text
    text: SourceText
    text_sha256: Text
    parser_revision: Text
    order_revision: Text
    role: Literal["native_text", "text", "caption", "section-header", "list-item"] = "native_text"
    lines: tuple[SourceLine, ...] = Field(min_length=1)

    @model_validator(mode="after")
    def verify_text(self) -> Self:
        if sha256(self.text.encode()).hexdigest() != self.text_sha256:
            raise ValueError("region text digest mismatch")
        previous_end = 0
        for line in self.lines:
            if line.start < previous_end or line.end > len(self.text) or self.text[previous_end:line.start].strip():
                raise ValueError("line source mapping is incomplete")
            previous_end = line.end
        if self.text[previous_end:].strip():
            raise ValueError("region contains unanchored text")
        return self


class RegionGap(Contract):
    reason: Text
    box: tuple[float, float, float, float] | None = None


class DocumentPage(Contract):
    number: int = Field(ge=1)
    width: float | None = None
    height: float | None = None
    rotation: int | None = None
    crop_box: tuple[float, float, float, float] | None = None
    status: Literal["complete", "partial", "unavailable", "verified_blank"]
    regions: tuple[DocumentRegion, ...] = ()
    gaps: tuple[RegionGap, ...] = ()

    @model_validator(mode="after")
    def verify_coverage(self) -> Self:
        if (self.status in {"partial", "unavailable"}) != bool(self.gaps):
            raise ValueError("page gap coverage is inconsistent")
        if (self.status in {"complete", "partial"}) != bool(self.regions):
            raise ValueError("page region coverage is inconsistent")
        if len({region.id for region in self.regions}) != len(self.regions):
            raise ValueError("duplicate region identity")
        boxes = [line.box for region in self.regions for line in region.lines]
        if len(set(boxes)) != len(boxes):
            raise ValueError("source line is active in more than one region")
        if self.regions and not (self.width and self.height and self.crop_box is not None and self.rotation is not None):
            raise ValueError("accepted regions require page geometry")
        return self


class DocumentRepresentation(Contract):
    id: Text
    source_id: Text
    pdf_sha256: Text
    policy_revision: Text
    pages: tuple[DocumentPage, ...]

    @model_validator(mode="after")
    def verify_inventory(self) -> Self:
        if tuple(page.number for page in self.pages) != tuple(range(1, len(self.pages) + 1)):
            raise ValueError("representation must preserve physical page inventory")
        return self

    @property
    def has_text(self) -> bool:
        return any(page.regions for page in self.pages)

    @property
    def complete(self) -> bool:
        return bool(self.pages) and all(page.status in {"complete", "verified_blank"} for page in self.pages)
