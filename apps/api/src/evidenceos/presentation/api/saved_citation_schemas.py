"""Saved citation contracts; clients cannot assert verification or author identities."""

from datetime import datetime
from uuid import UUID

from pydantic import AwareDatetime, BaseModel, ConfigDict, Field, field_validator

from evidenceos.domain.entities.saved_citation import SavedCitation
from evidenceos.presentation.api.academic_schemas import CitationAuthorResponse


class SaveCitationRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    doi: str = Field(min_length=7, max_length=300)
    expected_title: str = Field(min_length=1, max_length=500)


class RefreshCitationRequest(SaveCitationRequest):
    expected_revision: int = Field(ge=1, le=20, strict=True)
    expected_verified_at: AwareDatetime

    @field_validator("expected_verified_at", mode="before")
    @classmethod
    def require_timestamp_string(cls, value: object) -> object:
        if not isinstance(value, str) or len(value) > 40:
            raise ValueError("Expected a timezone-aware timestamp string")
        return value


class SavedCitationResponse(BaseModel):
    project_id: UUID
    doi: str
    title: str
    publication_year: int | None
    authors: list[CitationAuthorResponse]
    verified_at: datetime
    revision: int = Field(ge=1, le=20)
    publication_type: str | None = None
    journal: str | None = None
    volume: str | None = None
    issue: str | None = None
    pages: str | None = None
    article_number: str | None = None

    @classmethod
    def from_entity(cls, citation: SavedCitation) -> "SavedCitationResponse":
        return cls.model_validate(citation, from_attributes=True)
