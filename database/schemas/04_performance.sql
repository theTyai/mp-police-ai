-- Performance indexes for more users and more data. Safe to run many times (IF NOT EXISTS).
-- Every content query filters on department + visibility first (permission scope), so those columns lead.

-- case records: "newest cases in my departments" (list answers sort by date)
CREATE INDEX IF NOT EXISTS case_records_scope_date_idx ON case_records (department_id, case_date DESC);
CREATE INDEX IF NOT EXISTS case_records_owner_idx      ON case_records (owner_id) WHERE visibility = 'private';

-- chunks and documents: permission scope
CREATE INDEX IF NOT EXISTS chunks_scope_idx    ON chunks (department_id, visibility);
CREATE INDEX IF NOT EXISTS documents_scope_idx ON documents (department_id, visibility);

-- audit log: newest first (admin page)
CREATE INDEX IF NOT EXISTS audit_log_time_idx ON audit_log (ts DESC);

-- The optional approximate vector index (HNSW) is NOT created here because it needs storage space;
-- see: python -m tools.optimize_db --vector-index
ANALYZE case_records;
ANALYZE chunks;
ANALYZE documents;
