-- MP Police Private AI - minimal prototype schema
-- Run by database/setup.py as the OWNER role. __APP_ROLE__ is replaced with the runtime role name.
-- Security model:
--   * The API connects as __APP_ROLE__, which is NOT the table owner and has no BYPASSRLS,
--     so Row-Level Security applies to every query it makes.
--   * The API sets the user identity per transaction:  SELECT set_config('app.user_id', '<id>', true)
--   * With no identity set, the runtime role sees zero content rows.

DROP TABLE IF EXISTS case_records, messages, conversations, audit_log, chunks, documents, case_register, sessions,
                     user_department_access, users, departments CASCADE;
DROP FUNCTION IF EXISTS app_current_user() CASCADE;
DROP FUNCTION IF EXISTS app_can_see(text, text, integer) CASCADE;
DROP FUNCTION IF EXISTS app_is_auditor() CASCADE;

CREATE TABLE departments (
    department_id text PRIMARY KEY,
    name          text NOT NULL
);

CREATE TABLE users (
    user_id       serial PRIMARY KEY,
    username      text UNIQUE NOT NULL,
    full_name     text NOT NULL,
    role          text NOT NULL CHECK (role IN ('department_user', 'principal', 'admin')),
    password_hash text NOT NULL,
    active        boolean NOT NULL DEFAULT true
);

CREATE TABLE user_department_access (
    user_id       integer REFERENCES users(user_id) ON DELETE CASCADE,
    department_id text REFERENCES departments(department_id) ON DELETE CASCADE,
    PRIMARY KEY (user_id, department_id)
);

CREATE TABLE sessions (
    token_hash text PRIMARY KEY,
    user_id    integer NOT NULL REFERENCES users(user_id) ON DELETE CASCADE,
    created_at timestamptz NOT NULL DEFAULT now(),
    expires_at timestamptz NOT NULL
);

CREATE TABLE documents (
    doc_id        serial PRIMARY KEY,
    filename      text NOT NULL,
    title         text,
    department_id text NOT NULL REFERENCES departments(department_id),
    visibility    text NOT NULL CHECK (visibility IN ('department', 'private')),
    owner_id      integer REFERENCES users(user_id),
    file_type     text NOT NULL,
    sha256        text UNIQUE NOT NULL,
    storage_path  text NOT NULL,
    page_count    integer,
    chunk_count   integer,
    status        text NOT NULL DEFAULT 'indexed',
    ingested_at   timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE chunks (
    chunk_id      bigserial PRIMARY KEY,
    doc_id        integer NOT NULL REFERENCES documents(doc_id) ON DELETE CASCADE,
    -- access fields copied from the document so every search can filter on them
    department_id text NOT NULL,
    visibility    text NOT NULL,
    owner_id      integer,
    chunk_index   integer NOT NULL,
    page_no       integer,
    location      text NOT NULL,          -- e.g. "page 3", "slide 2", "sheet Cases rows 2-21"
    content       text NOT NULL,
    tsv           tsvector GENERATED ALWAYS AS (to_tsvector('simple', content)) STORED,
    embedding     vector(__EMBED_DIM__)
);
CREATE INDEX chunks_tsv_idx  ON chunks USING gin (tsv);
CREATE INDEX chunks_doc_idx  ON chunks (doc_id);
-- For a 20-document prototype an exact vector scan is fast and exact.
-- At scale add:  CREATE INDEX ON chunks USING hnsw (embedding vector_cosine_ops);

-- Structured "database" records (the approved-database part of the demo)
CREATE TABLE case_register (
    case_id        serial PRIMARY KEY,
    fir_no         text NOT NULL,
    department_id  text NOT NULL REFERENCES departments(department_id),
    district       text NOT NULL,
    police_station text NOT NULL,
    category       text NOT NULL,
    reported_on    date NOT NULL,
    status         text NOT NULL
);

CREATE TABLE audit_log (
    audit_id bigserial PRIMARY KEY,
    ts       timestamptz NOT NULL DEFAULT now(),
    user_id  integer,
    username text,
    action   text NOT NULL,
    detail   jsonb
);

-- ---------- identity + permission functions ----------
CREATE FUNCTION app_current_user() RETURNS integer
LANGUAGE sql STABLE AS $$
    SELECT NULLIF(current_setting('app.user_id', true), '')::integer
$$;

-- One rule for every content table:
--   private rows  -> owner only
--   department rows -> users with access to that department
CREATE FUNCTION app_can_see(p_department text, p_visibility text, p_owner integer) RETURNS boolean
LANGUAGE sql STABLE SECURITY DEFINER SET search_path = public AS $$
    SELECT CASE
        WHEN app_current_user() IS NULL THEN false
        WHEN p_visibility = 'private' THEN p_owner IS NOT NULL AND p_owner = app_current_user()
        ELSE EXISTS (
            SELECT 1
            FROM user_department_access a
            JOIN users u ON u.user_id = a.user_id
            WHERE a.user_id = app_current_user()
              AND a.department_id = p_department
              AND u.active
        )
    END
$$;

CREATE FUNCTION app_is_auditor() RETURNS boolean
LANGUAGE sql STABLE SECURITY DEFINER SET search_path = public AS $$
    SELECT EXISTS (SELECT 1 FROM users
                   WHERE user_id = app_current_user() AND active
                     AND role IN ('admin', 'principal'))
$$;

-- ---------- Row-Level Security ----------
ALTER TABLE documents     ENABLE ROW LEVEL SECURITY;
ALTER TABLE chunks        ENABLE ROW LEVEL SECURITY;
ALTER TABLE case_register ENABLE ROW LEVEL SECURITY;
ALTER TABLE audit_log     ENABLE ROW LEVEL SECURITY;

CREATE POLICY documents_read ON documents FOR SELECT TO __APP_ROLE__
    USING (app_can_see(department_id, visibility, owner_id));
CREATE POLICY chunks_read ON chunks FOR SELECT TO __APP_ROLE__
    USING (app_can_see(department_id, visibility, owner_id));
CREATE POLICY case_register_read ON case_register FOR SELECT TO __APP_ROLE__
    USING (app_can_see(department_id, 'department', NULL));
CREATE POLICY audit_insert ON audit_log FOR INSERT TO __APP_ROLE__ WITH CHECK (true);
CREATE POLICY audit_read ON audit_log FOR SELECT TO __APP_ROLE__ USING (app_is_auditor());

-- ---------- grants for the runtime role (read-only on content) ----------
-- (USAGE on schema public is granted to the runtime role by setup_db.py as the schema owner)
GRANT SELECT ON departments, users, user_department_access TO __APP_ROLE__;
GRANT SELECT, INSERT, DELETE ON sessions TO __APP_ROLE__;
GRANT SELECT ON documents, chunks, case_register TO __APP_ROLE__;
GRANT SELECT, INSERT ON audit_log TO __APP_ROLE__;
GRANT USAGE ON SEQUENCE audit_log_audit_id_seq TO __APP_ROLE__;
GRANT EXECUTE ON FUNCTION app_current_user(), app_can_see(text, text, integer), app_is_auditor() TO __APP_ROLE__;
