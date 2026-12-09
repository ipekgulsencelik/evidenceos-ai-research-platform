"""Runs in GitHub Actions with a PostgreSQL service; skipped locally without a DSN."""

import os

import pytest
from sqlalchemy import text
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from evidenceos.application.use_cases.access import (
    AssignProjectRole,
    EnforceProjectAccess,
    ManageProjectMemberships,
)
from evidenceos.application.use_cases.library import (
    ListLibraryItems,
    UpdateCatalogCommand,
    UpdateLibraryMetadata,
)
from evidenceos.application.use_cases.projects import (
    CreateProject,
    CreateProjectCommand,
    GetProject,
)
from evidenceos.application.use_cases.quality import (
    GetQualityChecklist,
    ListQualityReviewHistory,
    SaveQualityReview,
    SaveQualityReviewCommand,
)
from evidenceos.application.use_cases.workspace import (
    GetLiteratureAnalysis,
    ListReviewRevisions,
    SaveLiteratureAnalysis,
    SaveReviewCommand,
    SaveReviewRevision,
)
from evidenceos.domain.entities.access import (
    Principal,
    ProjectAction,
    ProjectRole,
    stable_subject_key,
)
from evidenceos.domain.entities.library import ReadingStatus
from evidenceos.domain.entities.literature import LiteratureFacet
from evidenceos.domain.entities.project import ResearchDomain
from evidenceos.domain.entities.quality import (
    ConcernJudgment,
    QualityDimension,
    ReportingJudgment,
)
from evidenceos.infrastructure.db.uow import SqlAlchemyUnitOfWork
from tests.test_workspace import example_profile


@pytest.mark.integration
@pytest.mark.asyncio
async def test_postgres_write_read_in_real_database() -> None:
    dsn = os.getenv("EVIDENCEOS_TEST_DATABASE_URL")
    if not dsn:
        pytest.skip("requires an explicit disposable PostgreSQL test database")
    engine = create_async_engine(dsn)
    try:
        factory = async_sessionmaker(engine, expire_on_commit=False)

        def make_uow() -> SqlAlchemyUnitOfWork:
            return SqlAlchemyUnitOfWork(factory)

        async with engine.connect() as conn:
            assert (await conn.execute(text("SELECT 1"))).scalar_one() == 1
        item = await CreateProject(make_uow).execute(
            CreateProjectCommand("PostgreSQL real adapter", ResearchDomain.ACADEMIC)
        )
        loaded = await GetProject(make_uow).execute(item.id)
        assert loaded.id == item.id
        assert loaded.domain == ResearchDomain.ACADEMIC
    finally:
        await engine.dispose()


@pytest.mark.integration
@pytest.mark.asyncio
async def test_postgres_literature_snapshots_and_audit_history() -> None:
    """GitHub Actions applies the real Alembic migration before this test."""
    dsn = os.getenv("EVIDENCEOS_TEST_DATABASE_URL")
    if not dsn:
        pytest.skip("requires an explicit disposable PostgreSQL test database")
    engine = create_async_engine(dsn)
    try:
        factory = async_sessionmaker(engine, expire_on_commit=False)

        def make_uow() -> SqlAlchemyUnitOfWork:
            return SqlAlchemyUnitOfWork(factory)

        project = await CreateProject(make_uow).execute(
            CreateProjectCommand("Postgres literature persistence", ResearchDomain.ACADEMIC)
        )
        entry = await SaveLiteratureAnalysis(make_uow).execute(project.id, example_profile())
        reloaded = await GetLiteratureAnalysis(make_uow).execute(project.id, entry.id)
        assert reloaded.profile.sha256 == entry.profile.sha256
        assert reloaded.profile.findings == entry.profile.findings

        revision = await SaveReviewRevision(make_uow).execute(
            SaveReviewCommand(
                project.id,
                entry.id,
                LiteratureFacet.LIMITATIONS,
                "Verify the sample",
                "Original PDF should be checked",
                True,
            )
        )
        historical = await ListReviewRevisions(make_uow).execute(project.id, entry.id)
        assert historical[0].id == revision.id
        assert historical[0].corrected_value == "Verify the sample"
    finally:
        await engine.dispose()


@pytest.mark.integration
@pytest.mark.asyncio
async def test_postgres_catalog_metadata_survives_new_session() -> None:
    """Alembic revision 0003 must install the library metadata table."""
    dsn = os.getenv("EVIDENCEOS_TEST_DATABASE_URL")
    if not dsn:
        pytest.skip("requires an explicit disposable PostgreSQL database")
    engine = create_async_engine(dsn)
    try:
        factory = async_sessionmaker(engine, expire_on_commit=False)

        def make_uow() -> SqlAlchemyUnitOfWork:
            return SqlAlchemyUnitOfWork(factory)

        project = await CreateProject(make_uow).execute(
            CreateProjectCommand("Live catalog migration", ResearchDomain.ACADEMIC)
        )
        entry = await SaveLiteratureAnalysis(make_uow).execute(project.id, example_profile())
        await UpdateLibraryMetadata(make_uow).execute(
            UpdateCatalogCommand(
                project.id, entry.id, ReadingStatus.REVIEWED, ("Adolescents", "Methods")
            )
        )
        loaded = await ListLibraryItems(make_uow).execute(
            project.id, query="test paper", status=ReadingStatus.REVIEWED, tag="methods"
        )
        assert len(loaded) == 1
        assert loaded[0].metadata.tags == ("Adolescents", "Methods")
        assert loaded[0].entry.profile.findings == entry.profile.findings
    finally:
        await engine.dispose()


@pytest.mark.integration
@pytest.mark.asyncio
async def test_postgres_quality_revision_migration_and_latest_judgments() -> None:
    """Real migration 0004 must preserve the human quality-review history."""
    dsn = os.getenv("EVIDENCEOS_TEST_DATABASE_URL")
    if not dsn:
        pytest.skip("requires an explicit disposable PostgreSQL test database")
    engine = create_async_engine(dsn)
    try:
        factory = async_sessionmaker(engine, expire_on_commit=False)

        def make_uow() -> SqlAlchemyUnitOfWork:
            return SqlAlchemyUnitOfWork(factory)

        project = await CreateProject(make_uow).execute(
            CreateProjectCommand("Human quality review", ResearchDomain.ACADEMIC)
        )
        entry = await SaveLiteratureAnalysis(make_uow).execute(project.id, example_profile())
        first = await SaveQualityReview(make_uow).execute(
            SaveQualityReviewCommand(
                project.id,
                entry.id,
                QualityDimension.DESIGN,
                ReportingJudgment.NOT_ASSESSED,
                ConcernJudgment.NOT_ASSESSED,
                False,
                "Before full-text review",
            )
        )
        second = await SaveQualityReview(make_uow).execute(
            SaveQualityReviewCommand(
                project.id,
                entry.id,
                QualityDimension.DESIGN,
                ReportingJudgment.UNCLEAR_AFTER_REVIEW,
                ConcernJudgment.POTENTIAL_CONCERN,
                True,
                "Need verification",
            )
        )
        checklist = await GetQualityChecklist(make_uow).execute(project.id, entry.id)
        assert len(checklist.indicators) == 7
        assert checklist.latest_reviews[0].id == second.id
        assert checklist.latest_reviews[0].reporting is ReportingJudgment.UNCLEAR_AFTER_REVIEW
        revisions = await ListQualityReviewHistory(make_uow).execute(project.id, entry.id)
        assert revisions == [second, first]
    finally:
        await engine.dispose()


@pytest.mark.integration
@pytest.mark.asyncio
async def test_postgres_project_membership_rbac_and_access_history() -> None:
    """Alembic 0005 preserves scoped memberships and append-only access decisions."""
    dsn = os.getenv("EVIDENCEOS_TEST_DATABASE_URL")
    if not dsn:
        pytest.skip("requires an explicit disposable PostgreSQL test database")
    engine = create_async_engine(dsn)
    try:
        sessions = async_sessionmaker(engine, expire_on_commit=False)

        def factory() -> SqlAlchemyUnitOfWork:
            return SqlAlchemyUnitOfWork(sessions)

        alice = Principal(stable_subject_key("https://issuer.example", "alice"), "oidc_user")
        bob = Principal(stable_subject_key("https://issuer.example", "bob"), "oidc_user")
        project = await CreateProject(factory).execute(
            CreateProjectCommand("Rbac audit migration", ResearchDomain.ACADEMIC),
            actor=alice,
        )
        async with factory() as uow:
            assert await uow.memberships.role_for(project.id, alice.key) is ProjectRole.OWNER
            assert await uow.memberships.role_for(project.id, bob.key) is None
            assert [p.id for p in await uow.projects.list_for_principal(alice.key)] == [project.id]
            assert await uow.projects.list_for_principal(bob.key) == []

        await AssignProjectRole(factory).execute(
            alice, project.id, bob.key, ProjectRole.VIEWER, "test-request"
        )
        await EnforceProjectAccess(factory).execute(bob, project.id, ProjectAction.READ)
        from evidenceos.domain.errors import ProjectNotFound

        with pytest.raises(ProjectNotFound):
            await EnforceProjectAccess(factory).execute(
                bob, project.id, ProjectAction.WRITE, "denied-request"
            )
        async with factory() as uow:
            history = await uow.access_audit.latest(project.id)
            assert any(e.action == "project.create" and e.outcome == "allowed" for e in history)
            assert any(e.action == "membership.assign" for e in history)
            denied = [e for e in history if e.outcome == "denied"]
            assert len(denied) == 1
            assert denied[0].actor_key == bob.key
            assert denied[0].request_id == "denied-request"
    finally:
        await engine.dispose()


@pytest.mark.integration
@pytest.mark.asyncio
async def test_postgres_owner_membership_grant_listing_and_revocation() -> None:
    """Owner-only membership operations persist atomically in PostgreSQL."""
    dsn = os.getenv("EVIDENCEOS_TEST_DATABASE_URL")
    if not dsn:
        pytest.skip("requires an explicit disposable PostgreSQL test database")
    engine = create_async_engine(dsn)
    try:
        sessions = async_sessionmaker(engine, expire_on_commit=False)

        def factory() -> SqlAlchemyUnitOfWork:
            return SqlAlchemyUnitOfWork(sessions)

        from evidenceos.domain.errors import InvalidMembershipChange, ProjectNotFound

        alice = Principal(stable_subject_key("https://issuer.example", "team-owner"), "oidc_user")
        bob = Principal(stable_subject_key("https://issuer.example", "team-reviewer"), "oidc_user")
        outsider = Principal(stable_subject_key("https://issuer.example", "outsider"), "oidc_user")
        project = await CreateProject(factory).execute(
            CreateProjectCommand("Member persistence regression", ResearchDomain.ACADEMIC),
            actor=alice,
        )
        admin = ManageProjectMemberships(factory)
        rows = await admin.list_members(alice, project.id)
        assert [(m.principal_key, m.role) for m in rows] == [(alice.key, ProjectRole.OWNER)]
        with pytest.raises(ProjectNotFound):
            await admin.list_members(outsider, project.id)
        with pytest.raises(InvalidMembershipChange):
            await admin.assign(alice, project.id, bob.key, ProjectRole.OWNER)

        granted = await admin.assign(alice, project.id, bob.key, ProjectRole.REVIEWER)
        assert granted.role is ProjectRole.REVIEWER
        assigned_members = await admin.list_members(alice, project.id)
        listed_roles = {row.principal_key: row.role for row in assigned_members}
        assert listed_roles == {alice.key: ProjectRole.OWNER, bob.key: ProjectRole.REVIEWER}
        with pytest.raises(ProjectNotFound):
            await admin.assign(bob, project.id, outsider.key, ProjectRole.VIEWER)
        with pytest.raises(InvalidMembershipChange):
            await admin.revoke(alice, project.id, alice.key)
        await admin.revoke(alice, project.id, bob.key)
        async with factory() as uow:
            assert await uow.memberships.role_for(project.id, alice.key) is ProjectRole.OWNER
            assert await uow.memberships.role_for(project.id, bob.key) is None
            actions = await uow.access_audit.latest(project.id)
            assert any(event.action == "membership.revoke" for event in actions)
    finally:
        await engine.dispose()


@pytest.mark.integration
@pytest.mark.asyncio
async def test_postgres_saved_citations_project_isolation_and_roundtrip() -> None:
    """Migration 0006: same DOI in two projects; scoped deletion and idempotency."""
    from evidenceos.application.use_cases.saved_citations import SaveVerifiedCitation
    from evidenceos.domain.errors import InvalidResearchWorkspace
    from evidenceos.infrastructure.db.saved_citations import PostgresSavedCitationRepository
    from tests.test_saved_citations import METADATA, Provider

    dsn = os.getenv("EVIDENCEOS_TEST_DATABASE_URL")
    if not dsn:
        pytest.skip("requires an explicit disposable PostgreSQL database")
    engine = create_async_engine(dsn)
    try:
        sessions = async_sessionmaker(engine, expire_on_commit=False)

        def factory() -> SqlAlchemyUnitOfWork:
            return SqlAlchemyUnitOfWork(sessions)

        first = await CreateProject(factory).execute(
            CreateProjectCommand("Citation project A", ResearchDomain.ACADEMIC)
        )
        second = await CreateProject(factory).execute(
            CreateProjectCommand("Citation project B", ResearchDomain.ACADEMIC)
        )
        async with sessions.begin() as session:
            repo = PostgresSavedCitationRepository(session)
            service = SaveVerifiedCitation(Provider(), repo)
            saved = await service.execute(first.id, METADATA.doi, METADATA.title)
            assert await repo.get(second.id, saved.doi) is None
            assert not await repo.delete(second.id, saved.doi)
            assert await service.execute(first.id, saved.doi, saved.title) == saved
            await service.execute(second.id, saved.doi, saved.title)
        async with sessions.begin() as session:
            repo = PostgresSavedCitationRepository(session)
            assert await repo.list_for_project(first.id) == [saved]
            assert await repo.delete(first.id, saved.doi)
            assert await repo.get(first.id, saved.doi) is None
            assert len(await repo.list_for_project(second.id)) == 1
            with pytest.raises(InvalidResearchWorkspace):
                await repo.list_for_project(second.id, limit=101)
    finally:
        await engine.dispose()


@pytest.mark.integration
@pytest.mark.asyncio
async def test_postgres_citation_quota_and_unit_of_work() -> None:
    from dataclasses import replace

    from evidenceos.application.use_cases.saved_citations import ProjectCitationLibrary
    from evidenceos.domain.errors import InvalidResearchWorkspace
    from tests.test_saved_citations import METADATA, Provider

    dsn = os.getenv("EVIDENCEOS_TEST_DATABASE_URL")
    if not dsn:
        pytest.skip("requires an explicit disposable PostgreSQL database")
    engine = create_async_engine(dsn)
    try:
        sessions = async_sessionmaker(engine, expire_on_commit=False)

        def factory() -> SqlAlchemyUnitOfWork:
            return SqlAlchemyUnitOfWork(sessions)

        project = await CreateProject(factory).execute(
            CreateProjectCommand("Citation quota", ResearchDomain.ACADEMIC)
        )
        service = ProjectCitationLibrary(factory)
        saved = await service.save(Provider(), project.id, METADATA.doi, METADATA.title)
        async with factory() as uow:
            for index in range(99):
                assert await uow.saved_citations.add_if_absent(
                    replace(saved, doi=f"10.1234/quota-{index}")
                )
            await uow.commit()
        assert len(await service.list(project.id, limit=100)) == 100
        assert await service.save(Provider(), project.id, METADATA.doi, METADATA.title) == saved
        async with factory() as uow:
            with pytest.raises(InvalidResearchWorkspace, match="limit reached"):
                await uow.saved_citations.add_if_absent(replace(saved, doi="10.1234/overflow"))
        await service.delete(project.id, saved.doi)
        assert len(await service.list(project.id, limit=100)) == 99
        await service.save(Provider(), project.id, METADATA.doi, METADATA.title)
        assert len(await service.list(project.id, limit=100)) == 100
    finally:
        await engine.dispose()


@pytest.mark.integration
@pytest.mark.asyncio
async def test_postgres_concurrent_citation_quota_and_duplicate() -> None:
    import asyncio
    from dataclasses import replace

    from evidenceos.application.use_cases.saved_citations import ProjectCitationLibrary
    from evidenceos.domain.errors import InvalidResearchWorkspace
    from tests.test_saved_citations import METADATA, Provider

    dsn = os.getenv("EVIDENCEOS_TEST_DATABASE_URL")
    if not dsn:
        pytest.skip("requires an explicit disposable PostgreSQL database")
    engine = create_async_engine(dsn)
    try:
        sessions = async_sessionmaker(engine, expire_on_commit=False)

        def factory() -> SqlAlchemyUnitOfWork:
            return SqlAlchemyUnitOfWork(sessions)

        project = await CreateProject(factory).execute(
            CreateProjectCommand("Concurrent citation quota", ResearchDomain.ACADEMIC)
        )
        service = ProjectCitationLibrary(factory)
        saved = await service.save(Provider(), project.id, METADATA.doi, METADATA.title)
        async with factory() as uow:
            for index in range(98):
                assert await uow.saved_citations.add_if_absent(
                    replace(saved, doi=f"10.1234/concurrent-{index}")
                )
            await uow.commit()

        async def insert_one(doi: str) -> bool:
            try:
                async with factory() as uow:
                    inserted = await uow.saved_citations.add_if_absent(replace(saved, doi=doi))
                    await uow.commit()
                    return inserted
            except InvalidResearchWorkspace:
                return False

        results = await asyncio.wait_for(
            asyncio.gather(insert_one("10.1234/race-a"), insert_one("10.1234/race-b")),
            timeout=20,
        )
        assert sum(results) == 1
        assert len(await service.list(project.id, limit=100)) == 100
        duplicate = await asyncio.wait_for(
            asyncio.gather(insert_one(saved.doi), insert_one(saved.doi)), timeout=20
        )
        assert not any(duplicate)
        assert len(await service.list(project.id, limit=100)) == 100
    finally:
        await engine.dispose()


@pytest.mark.integration
@pytest.mark.asyncio
async def test_postgres_citation_refresh_preserves_history_and_rejects_stale_write() -> None:
    from dataclasses import replace

    from evidenceos.application.use_cases.saved_citations import ProjectCitationLibrary
    from evidenceos.domain.errors import InvalidResearchWorkspace
    from tests.test_saved_citations import METADATA, Provider

    dsn = os.getenv("EVIDENCEOS_TEST_DATABASE_URL")
    if not dsn:
        pytest.skip("requires an explicit disposable PostgreSQL database")
    engine = create_async_engine(dsn)
    try:
        sessions = async_sessionmaker(engine, expire_on_commit=False)

        def factory() -> SqlAlchemyUnitOfWork:
            return SqlAlchemyUnitOfWork(sessions)

        project = await CreateProject(factory).execute(
            CreateProjectCommand("Citation refresh", ResearchDomain.ACADEMIC)
        )
        other = await CreateProject(factory).execute(
            CreateProjectCommand("Other citation refresh", ResearchDomain.ACADEMIC)
        )
        service = ProjectCitationLibrary(factory)
        first = await service.save(Provider(), project.id, METADATA.doi, METADATA.title)
        untouched = await service.save(Provider(), other.id, METADATA.doi, METADATA.title)
        assert await service.refresh(Provider(), first, first.title) == first
        provider = Provider(replace(METADATA, volume="13", journal="Updated Journal"))
        second = await service.refresh(provider, first, first.title)
        assert second.revision == 2
        assert second.journal == "Updated Journal"
        assert await service.history(project.id, first.doi) == [first]
        assert await service.list(project.id) == [second]
        assert await service.list(other.id) == [untouched]
        assert not await service.history(other.id, first.doi)
        with pytest.raises(InvalidResearchWorkspace, match="concurrently"):
            await service.refresh(provider, first, first.title)
        assert await service.save(Provider(), project.id, first.doi, first.title) == second
        await service.delete(project.id, first.doi)
        async with factory() as uow:
            assert not await uow.saved_citations.history(project.id, first.doi)
        readded = await service.save(Provider(), project.id, first.doi, first.title)
        assert readded.revision == 1
        assert not await service.history(project.id, first.doi)
    finally:
        await engine.dispose()


@pytest.mark.integration
@pytest.mark.asyncio
async def test_postgres_concurrent_citation_refresh_keeps_exactly_one_revision() -> None:
    import asyncio
    from dataclasses import replace

    from evidenceos.application.use_cases.saved_citations import ProjectCitationLibrary
    from evidenceos.domain.entities.academic import CitationMetadata
    from evidenceos.domain.entities.saved_citation import SavedCitation
    from evidenceos.domain.errors import InvalidResearchWorkspace
    from tests.test_saved_citations import METADATA, Provider

    dsn = os.getenv("EVIDENCEOS_TEST_DATABASE_URL")
    if not dsn:
        pytest.skip("requires an explicit disposable PostgreSQL database")
    engine = create_async_engine(dsn)
    try:
        sessions = async_sessionmaker(engine, expire_on_commit=False)

        def factory() -> SqlAlchemyUnitOfWork:
            return SqlAlchemyUnitOfWork(sessions)

        project = await CreateProject(factory).execute(
            CreateProjectCommand("Concurrent citation refresh", ResearchDomain.ACADEMIC)
        )
        service = ProjectCitationLibrary(factory)
        first = await service.save(Provider(), project.id, METADATA.doi, METADATA.title)

        # Both refreshes pass the initial snapshot check before either writes, so
        # only the row lock and re-comparison in the repository can stop the second.
        both_checked = asyncio.Barrier(2)

        class GatedProvider(Provider):
            async def lookup(self, doi: str) -> CitationMetadata | None:
                await both_checked.wait()
                return await super().lookup(doi)

        async def attempt(volume: str) -> SavedCitation | InvalidResearchWorkspace:
            provider = GatedProvider(replace(METADATA, volume=volume))
            try:
                return await service.refresh(provider, first, first.title)
            except InvalidResearchWorkspace as error:
                return error

        results = await asyncio.wait_for(asyncio.gather(attempt("13"), attempt("14")), timeout=20)
        winners = [r for r in results if isinstance(r, SavedCitation)]
        losers = [r for r in results if isinstance(r, InvalidResearchWorkspace)]
        assert len(winners) == 1
        assert len(losers) == 1
        assert "concurrently" in str(losers[0])
        winner = winners[0]
        assert winner.revision == 2
        assert winner.volume in {"13", "14"}
        assert await service.list(project.id) == [winner]
        assert await service.history(project.id, first.doi) == [first]
    finally:
        await engine.dispose()


@pytest.mark.integration
@pytest.mark.asyncio
async def test_postgres_refresh_rechecks_revoked_editor_and_audits_denial() -> None:
    from dataclasses import replace

    from evidenceos.application.use_cases.saved_citations import ProjectCitationLibrary
    from evidenceos.domain.entities.academic import CitationMetadata
    from evidenceos.domain.errors import ProjectNotFound
    from tests.test_saved_citations import METADATA, Provider

    dsn = os.getenv("EVIDENCEOS_TEST_DATABASE_URL")
    if not dsn:
        pytest.skip("requires an explicit disposable PostgreSQL test database")
    engine = create_async_engine(dsn)
    try:
        sessions = async_sessionmaker(engine, expire_on_commit=False)

        def factory() -> SqlAlchemyUnitOfWork:
            return SqlAlchemyUnitOfWork(sessions)

        owner = Principal(stable_subject_key("https://issuer.example", "owner"), "oidc_user")
        editor = Principal(stable_subject_key("https://issuer.example", "editor"), "oidc_user")
        project = await CreateProject(factory).execute(
            CreateProjectCommand("Authorized refresh", ResearchDomain.ACADEMIC), actor=owner
        )
        admin = ManageProjectMemberships(factory)
        await admin.assign(owner, project.id, editor.key, ProjectRole.EDITOR)
        service = ProjectCitationLibrary(factory)
        first = await service.save(Provider(), project.id, METADATA.doi, METADATA.title)

        class RevokingProvider(Provider):
            async def lookup(self, doi: str) -> CitationMetadata | None:
                await admin.revoke(owner, project.id, editor.key)
                return await super().lookup(doi)

        with pytest.raises(ProjectNotFound):
            await service.refresh_revision(
                RevokingProvider(replace(METADATA, volume="13")),
                project.id,
                first.doi,
                first.title,
                first.revision,
                first.verified_at,
                editor,
                "revocation-test",
            )
        assert await service.list(project.id) == [first]
        assert not await service.history(project.id, first.doi)
        async with factory() as uow:
            events = await uow.access_audit.latest(project.id)
            assert any(
                event.action == "citation.refresh"
                and event.outcome == "denied"
                and event.actor_key == editor.key
                and event.request_id == "revocation-test"
                for event in events
            )
    finally:
        await engine.dispose()


@pytest.mark.integration
@pytest.mark.asyncio
async def test_postgres_slow_writes_recheck_revoked_membership_and_audit() -> None:
    """Citation save and PDF analysis re-authorize after slow external I/O."""
    from evidenceos.application.use_cases.saved_citations import ProjectCitationLibrary
    from evidenceos.domain.entities.academic import CitationMetadata
    from evidenceos.domain.errors import ProjectNotFound
    from tests.test_saved_citations import METADATA, Provider

    dsn = os.getenv("EVIDENCEOS_TEST_DATABASE_URL")
    if not dsn:
        pytest.skip("requires an explicit disposable PostgreSQL test database")
    engine = create_async_engine(dsn)
    try:
        sessions = async_sessionmaker(engine, expire_on_commit=False)

        def factory() -> SqlAlchemyUnitOfWork:
            return SqlAlchemyUnitOfWork(sessions)

        owner = Principal(stable_subject_key("https://issuer.example", "owner"), "oidc_user")
        editor = Principal(stable_subject_key("https://issuer.example", "editor"), "oidc_user")
        project = await CreateProject(factory).execute(
            CreateProjectCommand("Slow write recheck", ResearchDomain.ACADEMIC), actor=owner
        )
        admin = ManageProjectMemberships(factory)
        await admin.assign(owner, project.id, editor.key, ProjectRole.EDITOR)

        class RevokingProvider(Provider):
            async def lookup(self, doi: str) -> CitationMetadata | None:
                await admin.revoke(owner, project.id, editor.key)
                return await super().lookup(doi)

        library = ProjectCitationLibrary(factory)
        with pytest.raises(ProjectNotFound):
            await library.save(
                RevokingProvider(),
                project.id,
                METADATA.doi,
                METADATA.title,
                actor=editor,
                request_id="save-revoked",
            )
        assert await library.list(project.id) == []
        # Revoked before the (here instantaneous) analysis finishes.
        with pytest.raises(ProjectNotFound):
            await SaveLiteratureAnalysis(factory).execute(
                project.id, example_profile(), actor=editor, request_id="analysis-revoked"
            )
        async with factory() as uow:
            assert await uow.literature.list_for_project(project.id) == []
            events = await uow.access_audit.latest(project.id)
        denied = {
            (event.action, event.request_id)
            for event in events
            if event.outcome == "denied" and event.actor_key == editor.key
        }
        assert ("citation.save", "save-revoked") in denied
        assert ("literature.analyze", "analysis-revoked") in denied

        # A current editor still succeeds, and the allowed decision is journalled.
        await admin.assign(owner, project.id, editor.key, ProjectRole.EDITOR)
        saved = await library.save(
            Provider(), project.id, METADATA.doi, METADATA.title, actor=editor, request_id="ok"
        )
        assert await library.list(project.id) == [saved]
        entry = await SaveLiteratureAnalysis(factory).execute(
            project.id, example_profile(), actor=editor, request_id="ok"
        )
        assert (await GetLiteratureAnalysis(factory).execute(project.id, entry.id)).id == entry.id
    finally:
        await engine.dispose()


@pytest.mark.integration
@pytest.mark.asyncio
async def test_postgres_concurrent_first_upserts_do_not_conflict() -> None:
    """Library metadata and membership grants are single atomic upserts."""
    import asyncio

    dsn = os.getenv("EVIDENCEOS_TEST_DATABASE_URL")
    if not dsn:
        pytest.skip("requires an explicit disposable PostgreSQL test database")
    engine = create_async_engine(dsn, pool_size=10)
    try:
        sessions = async_sessionmaker(engine, expire_on_commit=False)

        def factory() -> SqlAlchemyUnitOfWork:
            return SqlAlchemyUnitOfWork(sessions)

        owner = Principal(stable_subject_key("https://issuer.example", "owner"), "oidc_user")
        member = stable_subject_key("https://issuer.example", "concurrent-member")
        project = await CreateProject(factory).execute(
            CreateProjectCommand("Concurrent upserts", ResearchDomain.ACADEMIC), actor=owner
        )
        statuses = (ReadingStatus.READING, ReadingStatus.REVIEWED)
        for _ in range(5):
            # A fresh entry each round: both requests race to create its metadata row.
            entry = await SaveLiteratureAnalysis(factory).execute(project.id, example_profile())
            await asyncio.gather(
                *(
                    UpdateLibraryMetadata(factory).execute(
                        UpdateCatalogCommand(project.id, entry.id, status, (status.value,))
                    )
                    for status in statuses
                )
            )
        items = await ListLibraryItems(factory).execute(project.id)
        assert len(items) == 5
        for item in items:
            assert item.metadata.status in statuses
            assert item.metadata.tags == (item.metadata.status.value,)

        admin = ManageProjectMemberships(factory)
        await asyncio.gather(
            admin.assign(owner, project.id, member, ProjectRole.VIEWER),
            admin.assign(owner, project.id, member, ProjectRole.EDITOR),
        )
        members = {m.principal_key: m.role for m in await admin.list_members(owner, project.id)}
        assert members[owner.key] is ProjectRole.OWNER
        assert members[member] in (ProjectRole.VIEWER, ProjectRole.EDITOR)
        await admin.assign(owner, project.id, member, ProjectRole.REVIEWER)
        members = {m.principal_key: m.role for m in await admin.list_members(owner, project.id)}
        assert members[member] is ProjectRole.REVIEWER
    finally:
        await engine.dispose()
