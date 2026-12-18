-- Upgrades for existing databases. Safe to run many times; deletes nothing.

-- The same file may belong to two departments (or to a department and one officer's private folder).
ALTER TABLE documents DROP CONSTRAINT IF EXISTS documents_sha256_key;
CREATE UNIQUE INDEX IF NOT EXISTS documents_file_scope_idx
    ON documents (sha256, department_id, visibility, (coalesce(owner_id, 0)));

-- 1 = passages cut by the first version, 2 = whole table rows + document title on every passage
ALTER TABLE documents ADD COLUMN IF NOT EXISTS index_version integer NOT NULL DEFAULT 1;

-- Saved answers remember which departments the officer had, so they can be hidden after a transfer.
-- Older answers get the officer's departments of today.
UPDATE messages m SET stats = coalesce(m.stats, '{}'::jsonb) || jsonb_build_object('scope',
        (SELECT coalesce(jsonb_agg(a.department_id ORDER BY a.department_id), '[]'::jsonb)
         FROM user_department_access a WHERE a.user_id = m.user_id))
 WHERE m.role = 'assistant' AND NOT coalesce(m.stats, '{}'::jsonb) ? 'scope';
