-- Read-only integrity manifest for the disposable recovery drill.
-- One line per base table in schema public: row count and an md5 over all
-- rows (each row rendered as text, sorted), plus fingerprints of every
-- constraint and index. Nothing is created, so running it
-- never changes the database it reads. Source and restored target must
-- produce identical output; any missing table, row, value or constraint
-- changes it.
SELECT 'table|' || c.relname
    || '|' || (xpath('/row/n/text()', query_to_xml(
           format('SELECT count(*) AS n FROM public.%I', c.relname),
           false, true, '')))[1]::text
    || '|' || (xpath('/row/h/text()', query_to_xml(
           format('SELECT md5(coalesce(string_agg(t::text, %L ORDER BY t::text), %L)) AS h FROM public.%I AS t',
                  E'\n', '', c.relname),
           false, true, '')))[1]::text
FROM pg_class AS c
JOIN pg_namespace AS n ON n.oid = c.relnamespace
WHERE n.nspname = 'public' AND c.relkind IN ('r', 'p')
ORDER BY c.relname;

-- Constraints are fingerprinted structurally (name, type, columns, referenced
-- table/columns, referential actions, deferrability). The text of
-- pg_get_constraintdef is NOT stable across dump/restore: PostgreSQL 16
-- re-deparses equivalent "varchar IN (...)" CHECK expressions differently.
-- The drill separately proves restored CHECK and FOREIGN KEY enforcement.
SELECT 'constraints|' || count(*) || '|' || md5(coalesce(string_agg(
           cl.relname || '.' || co.conname || '=' || co.contype::text
           || ':' || coalesce((SELECT string_agg(a.attname, ',' ORDER BY a.attnum)
                               FROM pg_attribute AS a
                               WHERE a.attrelid = co.conrelid AND a.attnum = ANY (co.conkey)), '')
           || '>' || coalesce((SELECT r.relname FROM pg_class AS r WHERE r.oid = co.confrelid), '')
           || ':' || coalesce((SELECT string_agg(a.attname, ',' ORDER BY a.attnum)
                               FROM pg_attribute AS a
                               WHERE a.attrelid = co.confrelid AND a.attnum = ANY (co.confkey)), '')
           || ':' || co.confupdtype::text || co.confdeltype::text || co.condeferrable::text || co.condeferred::text,
           E'\n' ORDER BY cl.relname, co.conname), ''))
FROM pg_constraint AS co
JOIN pg_class AS cl ON cl.oid = co.conrelid
JOIN pg_namespace AS n ON n.oid = cl.relnamespace
WHERE n.nspname = 'public';

SELECT 'indexes|' || count(*) || '|' || md5(coalesce(string_agg(
           tablename || '.' || indexname || '=' || indexdef,
           E'\n' ORDER BY tablename, indexname), ''))
FROM pg_indexes
WHERE schemaname = 'public';

SELECT 'unvalidated_constraints|' || count(*)
FROM pg_constraint AS co
JOIN pg_namespace AS n ON n.oid = co.connamespace
WHERE n.nspname = 'public' AND NOT co.convalidated;
