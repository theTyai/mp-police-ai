-- Chat history (conversations + messages). Safe to run many times: never drops data.
-- Run by database/setup.py (fresh install) and database/migrate.py (upgrade an existing database).
-- __APP_ROLE__ is replaced with the runtime role name.
-- Every row carries user_id; RLS lets a user see and change ONLY their own conversations.

CREATE TABLE IF NOT EXISTS conversations (
    conv_id    uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    user_id    integer NOT NULL REFERENCES users(user_id) ON DELETE CASCADE,
    title      text NOT NULL DEFAULT 'New chat',
    created_at timestamptz NOT NULL DEFAULT now(),
    updated_at timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS conversations_user_idx ON conversations (user_id, updated_at DESC);

CREATE TABLE IF NOT EXISTS messages (
    msg_id     bigserial PRIMARY KEY,
    conv_id    uuid NOT NULL REFERENCES conversations(conv_id) ON DELETE CASCADE,
    user_id    integer NOT NULL REFERENCES users(user_id) ON DELETE CASCADE,
    role       text NOT NULL CHECK (role IN ('user', 'assistant')),
    content    text NOT NULL,
    language   text,
    citations  jsonb,
    evidence   jsonb,
    warnings   jsonb,
    stats      jsonb,
    feedback   smallint CHECK (feedback IN (-1, 1)),
    created_at timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS messages_conv_idx ON messages (conv_id, msg_id);

ALTER TABLE conversations ENABLE ROW LEVEL SECURITY;
ALTER TABLE messages      ENABLE ROW LEVEL SECURITY;

DROP POLICY IF EXISTS conversations_owner ON conversations;
CREATE POLICY conversations_owner ON conversations FOR ALL TO __APP_ROLE__
    USING (user_id = app_current_user()) WITH CHECK (user_id = app_current_user());

DROP POLICY IF EXISTS messages_owner ON messages;
CREATE POLICY messages_owner ON messages FOR ALL TO __APP_ROLE__
    USING (user_id = app_current_user()) WITH CHECK (user_id = app_current_user());

GRANT SELECT, INSERT, UPDATE, DELETE ON conversations, messages TO __APP_ROLE__;
GRANT USAGE ON SEQUENCE messages_msg_id_seq TO __APP_ROLE__;
