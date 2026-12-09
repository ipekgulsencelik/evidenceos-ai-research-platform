"""Slow writes re-authorize after external I/O, not only at the HTTP boundary.

Saving a citation (Crossref lookup) and analysing a PDF (parse + AI model)
can take many seconds. A member whose role is revoked or downgraded during
that time must not be able to persist the result.
"""

from collections.abc import Callable
from uuid import UUID

from fastapi.testclient import TestClient

from evidenceos.domain.entities.academic import CitationMetadata
from evidenceos.domain.entities.access import Principal, ProjectRole, stable_subject_key
from evidenceos.domain.entities.literature import LiteratureSnippet, ProposedFinding
from evidenceos.domain.entities.project import ResearchDomain, ResearchProject
from evidenceos.infrastructure.config import Settings
from evidenceos.presentation.api.academic_dependencies import get_citation_provider
from evidenceos.presentation.api.app import create_app
from evidenceos.presentation.api.dependencies import get_uow_factory
from evidenceos.presentation.api.routes.literature import (
    get_literature_analyst,
    get_pdf_extractor,
)
from evidenceos.presentation.api.security import validate_service_credential
from tests.fakes import (
    FakeAccessAuditRepository,
    FakeLiteratureRepository,
    FakeMembershipRepository,
    FakeSavedCitationRepository,
    FakeUnitOfWork,
)
from tests.test_saved_citations import METADATA
from tests.test_workspace import FakeAnalyst, FakePdfExtractor

EDITOR = Principal(stable_subject_key("https://idp.example", "editor"), "oidc_user")
PDF = {"file": ("paper.pdf", b"%PDF-1.4", "application/pdf")}


def _audit(audit: FakeAccessAuditRepository, action: str) -> list[tuple[str, str]]:
    return [(e.outcome, e.request_id) for e in audit.events if e.action == action]


def _app(
    project: ResearchProject,
    members: FakeMembershipRepository,
    audit: FakeAccessAuditRepository,
    *,
    citations: FakeSavedCitationRepository | None = None,
    literature: FakeLiteratureRepository | None = None,
    provider: Callable[[], object] | None = None,
    analyst: Callable[[], object] | None = None,
) -> TestClient:
    app = create_app(
        Settings(app_env="test", database_url="postgresql+asyncpg://u:p@localhost:5432/test")
    )
    store = {project.id: project}
    app.dependency_overrides[get_uow_factory] = lambda: (
        lambda: FakeUnitOfWork(
            store,
            literature=literature,
            memberships=members,
            access_audit=audit,
            saved_citations=citations,
        )
    )
    app.dependency_overrides[validate_service_credential] = lambda: EDITOR
    if provider is not None:
        app.dependency_overrides[get_citation_provider] = provider
    app.dependency_overrides[get_pdf_extractor] = FakePdfExtractor
    if analyst is not None:
        app.dependency_overrides[get_literature_analyst] = analyst
    return TestClient(app)


def test_citation_save_is_denied_when_role_is_downgraded_during_lookup() -> None:
    project = ResearchProject.create("Citation recheck", ResearchDomain.ACADEMIC)
    members = FakeMembershipRepository({(project.id, EDITOR.key): ProjectRole.EDITOR})
    audit = FakeAccessAuditRepository()
    citations = FakeSavedCitationRepository()

    class DowngradingProvider:
        downgrade = False

        async def lookup(self, doi: str) -> CitationMetadata | None:
            if self.downgrade:
                members.rows[(project.id, EDITOR.key)] = ProjectRole.VIEWER
            return METADATA if doi == METADATA.doi else None

    provider = DowngradingProvider()
    url = f"/api/v1/projects/{project.id}/citations"
    payload = {"doi": METADATA.doi, "expected_title": METADATA.title}
    with _app(project, members, audit, citations=citations, provider=lambda: provider) as client:
        provider.downgrade = True
        denied = client.post(url, json=payload)
        assert denied.status_code == 404
        assert not citations.items
        assert _audit(audit, "citation.save") == [("denied", denied.headers["x-request-id"])]

        members.rows[(project.id, EDITOR.key)] = ProjectRole.EDITOR
        provider.downgrade = False
        assert client.post(url, json=payload).status_code == 200
        assert len(citations.items) == 1
        assert [outcome for outcome, _ in _audit(audit, "citation.save")] == [
            "denied",
            "allowed",
        ]


def test_pdf_analysis_is_not_saved_when_membership_is_revoked_during_analysis() -> None:
    project = ResearchProject.create("Analysis recheck", ResearchDomain.ACADEMIC)
    members = FakeMembershipRepository({(project.id, EDITOR.key): ProjectRole.EDITOR})
    audit = FakeAccessAuditRepository()
    literature = FakeLiteratureRepository()
    revoke = {"now": True}

    class RevokingAnalyst(FakeAnalyst):
        async def extract(
            self, snippets: tuple[LiteratureSnippet, ...]
        ) -> tuple[ProposedFinding, ...]:
            if revoke["now"]:
                members.rows.pop((project.id, EDITOR.key), None)
            return await super().extract(snippets)

    url = f"/api/v1/projects/{project.id}/literature"
    with _app(project, members, audit, literature=literature, analyst=RevokingAnalyst) as client:
        denied = client.post(
            url + "/analyze-pdf",
            files=PDF,
            data={"share_excerpts_with_ai": "true"},
        )
        assert denied.status_code == 404
        assert _entries(literature, project.id) == []
        assert _audit(audit, "literature.analyze") == [("denied", denied.headers["x-request-id"])]

        members.rows[(project.id, EDITOR.key)] = ProjectRole.EDITOR
        revoke["now"] = False
        saved = client.post(
            url + "/analyze-pdf", files=PDF, data={"share_excerpts_with_ai": "true"}
        )
        assert saved.status_code == 201, saved.text
        assert len(_entries(literature, project.id)) == 1
        assert [outcome for outcome, _ in _audit(audit, "literature.analyze")] == [
            "denied",
            "allowed",
        ]


def _entries(literature: FakeLiteratureRepository, project_id: UUID) -> list[object]:
    return [entry for entry in literature.entries.values() if entry.project_id == project_id]
