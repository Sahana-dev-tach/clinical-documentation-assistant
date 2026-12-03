"""Three-state clinical facts and consultation source text."""

from enum import StrEnum
from typing import Annotated
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, StringConstraints

MAX_SEGMENT_CHARACTERS = 20_000
RECORD_SOURCE_PREFIX = "record."


class InformationStatus(StrEnum):
    """An empty record never means CONFIRMED_ABSENT."""

    CONFIRMED_PRESENT = "confirmed_present"
    CONFIRMED_ABSENT = "confirmed_absent"
    UNKNOWN = "unknown"


class ClinicalItem(BaseModel):
    model_config = ConfigDict(frozen=True)

    label: str
    status: InformationStatus
    record_status: str
    attributes: dict[str, str | None] = Field(default_factory=dict)
    source_id: str


class ClinicalCategory(BaseModel):
    model_config = ConfigDict(frozen=True)

    status: InformationStatus
    items: tuple[ClinicalItem, ...] = ()

    @property
    def unknown_items(self) -> tuple[ClinicalItem, ...]:
        return tuple(i for i in self.items if i.status == InformationStatus.UNKNOWN)


class ClinicalFacts(BaseModel):
    model_config = ConfigDict(frozen=True)

    patient_id: UUID
    allergies: ClinicalCategory
    medications: ClinicalCategory
    conditions: ClinicalCategory


SegmentId = Annotated[str, StringConstraints(pattern=r"^[A-Za-z0-9_-]{1,64}$")]


class SourceSegment(BaseModel):
    """One piece of consultation text. IDs starting with ``record.`` are reserved."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    id: SegmentId
    text: Annotated[
        str,
        StringConstraints(strip_whitespace=True, min_length=1, max_length=MAX_SEGMENT_CHARACTERS),
    ]
