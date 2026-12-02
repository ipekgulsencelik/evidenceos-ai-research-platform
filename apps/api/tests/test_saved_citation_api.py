"""Project authorization and server-verified citation REST contract."""

from fastapi.testclient import TestClient

from evidenceos.domain.entities.academic import CitationMetadata
from evidenceos.domain.entities.access import Principal, ProjectRole, stable_subject_key
from evidenceos.domain.entities.project import ResearchDomain, ResearchProject
from evidenceos.infrastructure.config import Settings
from evidenceos.presentation.api.academic_dependencies import get_citation_provider
from evidenceos.presentation.api.app import create_app
from evidenceos.presentation.api.dependencies import get_uow_factory
from evidenceos.presentation.api.security import validate_service_credential
from tests.fakes import FakeMembershipRepository, FakeSavedCitationRepository, FakeUnitOfWork
from tests.test_saved_citations import METADATA


class CountingProvider:
    def __init__(self) -> None:
        self.calls = 0

    async def lookup(self, doi: str) -> CitationMetadata | None:
        self.calls += 1
        return METADATA if doi == METADATA.doi else None


def test_citation_routes_enforce_project_permissions_and_server_verification() -> None:
    first = ResearchProject.create("First project", ResearchDomain.ACADEMIC)
    second = ResearchProject.create("Second project", ResearchDomain.ACADEMIC)
    store = {first.id: first, second.id: second}
    editor = Principal(stable_subject_key("https://idp.example", "editor"), "oidc_user")
    viewer = Principal(stable_subject_key("https://idp.example", "viewer"), "oidc_user")
    outsider = Principal(stable_subject_key("https://idp.example", "outsider"), "oidc_user")
    actor = {"current": editor}
    members = FakeMembershipRepository(
        {(first.id, editor.key): ProjectRole.EDITOR, (first.id, viewer.key): ProjectRole.VIEWER}
    )
    repo = FakeSavedCitationRepository()
    provider = CountingProvider()
    app = create_app(
        Settings(app_env="test", database_url="postgresql+asyncpg://u:p@localhost:5432/test")
    )
    app.dependency_overrides[get_uow_factory] = lambda: (
        lambda: FakeUnitOfWork(store, memberships=members, saved_citations=repo)
    )
    app.dependency_overrides[validate_service_credential] = lambda: actor["current"]
    app.dependency_overrides[get_citation_provider] = lambda: provider
    url = f"/api/v1/projects/{first.id}/citations"
    other = f"/api/v1/projects/{second.id}/citations"
    payload = {"doi": METADATA.doi, "expected_title": METADATA.title}

    with TestClient(app) as client:
        assert client.get(url).json() == []
        assert client.post(other, json=payload).status_code == 404
        assert provider.calls == 0
        assert client.post(url, json={**payload, "verified": True}).status_code == 422
        assert provider.calls == 0
        wrong_title = {**payload, "expected_title": "Wrong title"}
        assert client.post(url, json=wrong_title).status_code == 422
        assert not repo.items
        saved = client.post(url, json=payload)
        assert saved.status_code == 200
        assert saved.headers["cache-control"] == "no-store"
        assert saved.json()["authors"][0]["family_name"] == "Example"
        assert saved.json()["journal"] == METADATA.journal
        assert saved.json()["pages"] == METADATA.pages
        assert saved.json()["article_number"] == METADATA.article_number
        assert client.post(url, json=payload).json() == saved.json()
        assert client.get(url).json() == [saved.json()]
        assert client.get(url, params={"limit": 101}).status_code == 422

        actor["current"] = viewer
        calls = provider.calls
        assert client.get(url).status_code == 200
        assert client.post(url, json=payload).status_code == 404
        assert client.delete(url, params={"doi": METADATA.doi}).status_code == 404
        assert provider.calls == calls

        actor["current"] = outsider
        assert client.get(url).status_code == 404
        actor["current"] = editor
        assert client.delete(other, params={"doi": METADATA.doi}).status_code == 404
        assert client.delete(url, params={"doi": "10.1234/missing"}).status_code == 404
        deleted = client.delete(url, params={"doi": "https://doi.org/10.1234/TEST"})
        assert deleted.status_code == 204
        assert client.get(url).json() == []
