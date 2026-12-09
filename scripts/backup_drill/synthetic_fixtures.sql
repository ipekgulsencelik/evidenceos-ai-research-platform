-- Synthetic recovery-drill fixtures: fixed, invented values only, never
-- sampled from user data. Every application table created by the Alembic
-- migrations receives at least one row (scripts/test_backup_drill_contract.py
-- enforces this), so a restore that silently drops a table, row, JSON value,
-- NULL or non-ASCII character changes the integrity manifest.
-- Timestamps are fixed so the manifest is deterministic across runs.
BEGIN;

INSERT INTO research_projects (id, title, domain, created_at) VALUES
 ('00000000-0000-4000-8000-000000000101', 'Synthetic recovery A', 'academic', '2026-01-02 03:04:05.123456+00'),
 ('00000000-0000-4000-8000-000000000102', 'Sentetik kurtarma B — ğüşıöç “quoted”', 'legal', '2026-01-02 03:04:06+00');

INSERT INTO project_memberships (project_id, principal_key, role, created_at) VALUES
 ('00000000-0000-4000-8000-000000000101', repeat('a', 64), 'owner', '2026-01-02 03:04:05+00'),
 ('00000000-0000-4000-8000-000000000101', repeat('b', 64), 'viewer', '2026-01-02 03:04:07+00'),
 ('00000000-0000-4000-8000-000000000102', repeat('c', 64), 'reviewer', '2026-01-02 03:04:08+00');

-- project_id is deliberately not a foreign key: one event refers to a
-- project that no longer exists, as audit history may after a deletion.
INSERT INTO access_decision_events (id, actor_key, project_id, action, outcome, request_id, created_at) VALUES
 ('00000000-0000-4000-8000-000000000201', repeat('a', 64), '00000000-0000-4000-8000-000000000101', 'project.create', 'allowed', 'synthetic-drill-1', '2026-01-02 03:04:05+00'),
 ('00000000-0000-4000-8000-000000000202', repeat('b', 64), '00000000-0000-4000-8000-000000000101', 'project.read', 'denied', 'synthetic-drill-2', '2026-01-02 03:04:09+00'),
 ('00000000-0000-4000-8000-000000000203', repeat('d', 64), '00000000-0000-4000-8000-0000000001ff', 'project.read', 'denied', 'synthetic-drill-3', '2026-01-02 03:04:10+00'),
 ('00000000-0000-4000-8000-000000000204', repeat('d', 64), NULL, 'project.list', 'allowed', 'synthetic-drill-4', '2026-01-02 03:04:11+00');

INSERT INTO literature_entries (id, project_id, title, sha256, page_count, text_page_count, model_id, findings, caveat, created_at) VALUES
 ('00000000-0000-4000-8000-000000000301', '00000000-0000-4000-8000-000000000101', 'Synthetic paper one', repeat('0', 64), 12, 11, 'synthetic-model',
  '{"aim": ["Synthetic aim"], "method": [], "nested": {"score": 0.5, "flag": true, "none": null}}', 'Synthetic caveat.', '2026-01-02 03:05:00+00'),
 ('00000000-0000-4000-8000-000000000302', '00000000-0000-4000-8000-000000000102', 'Sentetik makale “iki”', repeat('f', 64), 1, 0, 'synthetic-model',
  '[]', E'Line one\nLine two\ttabbed', '2026-01-02 03:05:01+00');

INSERT INTO literature_review_revisions (id, entry_id, facet, corrected_value, note, reviewed, created_at) VALUES
 ('00000000-0000-4000-8000-000000000401', '00000000-0000-4000-8000-000000000301', 'aim', 'Corrected synthetic aim', '', true, '2026-01-02 03:06:00+00'),
 ('00000000-0000-4000-8000-000000000402', '00000000-0000-4000-8000-000000000301', 'limitations', '', 'Synthetic note', false, '2026-01-02 03:06:01+00');

INSERT INTO literature_library_metadata (entry_id, status, tags, updated_at) VALUES
 ('00000000-0000-4000-8000-000000000301', 'reading', '["synthetic", "drill"]', '2026-01-02 03:07:00+00'),
 ('00000000-0000-4000-8000-000000000302', 'reviewed', '[]', '2026-01-02 03:07:01+00');

INSERT INTO quality_review_revisions (id, entry_id, dimension, reporting, concern, checked_original, note, created_at) VALUES
 ('00000000-0000-4000-8000-000000000501', '00000000-0000-4000-8000-000000000301', 'sampling', 'reported_in_full_text', 'potential_concern', true, 'Synthetic', '2026-01-02 03:08:00+00'),
 ('00000000-0000-4000-8000-000000000502', '00000000-0000-4000-8000-000000000301', 'design', 'not_assessed', 'not_assessed', false, '', '2026-01-02 03:08:01+00');

INSERT INTO saved_citations (project_id, doi, title, publication_year, authors, verified_at, publication_type, journal, volume, issue, pages, article_number, revision) VALUES
 ('00000000-0000-4000-8000-000000000101', '10.5555/synthetic.drill.1', 'Synthetic citation', 2024,
  '[{"family_name": "Örnek", "given_name": "Ada", "literal_name": null}]', '2026-01-02 03:09:00+00',
  'journal-article', 'Journal of Synthetic Drills', '7', '2', '10-15', NULL, 2),
 ('00000000-0000-4000-8000-000000000101', '10.5555/synthetic.drill.2', 'Synthetic citation without metadata', NULL,
  '[]', '2026-01-02 03:09:01+00', NULL, NULL, NULL, NULL, NULL, NULL, 1);

INSERT INTO saved_citation_revisions (project_id, doi, revision, title, publication_year, authors, verified_at, publication_type, journal, volume, issue, pages, article_number) VALUES
 ('00000000-0000-4000-8000-000000000101', '10.5555/synthetic.drill.1', 1, 'Synthetic citation (first verification)', 2023,
  '[{"family_name": "Ornek", "given_name": "A.", "literal_name": null}]', '2026-01-01 00:00:00+00',
  'journal-article', 'Journal of Synthetic Drills', '7', NULL, NULL, 'e1');

COMMIT;
