"""Academic research public API contracts, separate from domain entities."""

from pydantic import BaseModel, ConfigDict, Field

from evidenceos.domain.entities.academic import AcademicWork, CitationCheck, CitationStatus


class AcademicAuthorResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    display_name: str
    source_id: str | None = None
    orcid: str | None = None


class AcademicWorkResponse(BaseModel):
    source_id: str
    title: str
    doi: str | None
    publication_year: int | None
    authors: list[str]
    source_url: str
    publication_type: str | None = None
    journal: str | None = None
    volume: str | None = None
    issue: str | None = None
    first_page: str | None = None
    last_page: str | None = None
    author_details: list[AcademicAuthorResponse] = Field(default_factory=list)

    @classmethod
    def from_entity(cls, entity: AcademicWork) -> "AcademicWorkResponse":
        return cls(
            source_id=entity.source_id,
            title=entity.title,
            doi=entity.doi,
            publication_year=entity.publication_year,
            authors=list(entity.authors),
            source_url=entity.source_url,
            publication_type=entity.publication_type,
            journal=entity.journal,
            volume=entity.volume,
            issue=entity.issue,
            first_page=entity.first_page,
            last_page=entity.last_page,
            author_details=[
                AcademicAuthorResponse.model_validate(a) for a in entity.author_details
            ],
        )


class VerifyCitationRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    doi: str = Field(min_length=7, max_length=300)
    expected_title: str | None = Field(default=None, max_length=500)


class CitationMetadataResponse(BaseModel):
    doi: str
    title: str
    publication_year: int | None
    source_url: str


class CitationAuthorResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    given_name: str | None = None
    family_name: str | None = None
    literal_name: str | None = None
    orcid: str | None = None


class CitationCheckResponse(BaseModel):
    doi: str
    status: CitationStatus
    metadata: CitationMetadataResponse | None
    crossref_authors: list[CitationAuthorResponse] = Field(default_factory=list)

    @classmethod
    def from_entity(cls, value: CitationCheck) -> "CitationCheckResponse":
        return cls.model_validate(
            {
                "doi": value.doi,
                "status": value.status,
                "metadata": value.metadata,
                "crossref_authors": value.crossref_authors,
            },
            from_attributes=True,
        )
