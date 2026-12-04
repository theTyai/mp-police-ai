-- Structured case records: one row per case from approved databases and from Excel/CSV registers.
-- Used for exact list / filter / count questions (the LLM never counts). Safe to run many times.
-- __APP_ROLE__ is replaced with the runtime role name.

CREATE TABLE IF NOT EXISTS case_records (
    record_id      bigserial PRIMARY KEY,
    source         text NOT NULL CHECK (source IN ('database', 'document')),
    doc_id         integer REFERENCES documents(doc_id) ON DELETE CASCADE,   -- NULL for database rows
    row_ref        text,                         -- e.g. "sheet 'Register' row 14"
    department_id  text NOT NULL,
    visibility     text NOT NULL DEFAULT 'department' CHECK (visibility IN ('department', 'private')),
    owner_id       integer,
    fir_no         text,
    case_date      date,
    district       text,
    police_station text,
    offence        text,
    person         text,
    father         text,
    status         text,
    vehicle        text,
    amount         numeric,
    extra          jsonb
);
CREATE INDEX IF NOT EXISTS case_records_dept_idx     ON case_records (department_id);
CREATE INDEX IF NOT EXISTS case_records_district_idx ON case_records (lower(district));
CREATE INDEX IF NOT EXISTS case_records_offence_idx  ON case_records (lower(offence));
CREATE INDEX IF NOT EXISTS case_records_date_idx     ON case_records (case_date);
CREATE INDEX IF NOT EXISTS case_records_fir_idx      ON case_records (fir_no);
CREATE INDEX IF NOT EXISTS case_records_doc_idx      ON case_records (doc_id);

ALTER TABLE case_records ENABLE ROW LEVEL SECURITY;
DROP POLICY IF EXISTS case_records_read ON case_records;
CREATE POLICY case_records_read ON case_records FOR SELECT TO __APP_ROLE__
    USING (app_can_see(department_id, visibility, owner_id));
GRANT SELECT ON case_records TO __APP_ROLE__;
