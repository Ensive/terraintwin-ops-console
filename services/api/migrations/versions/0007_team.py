"""Named accounts, workspace assignments and immediately revocable browser sessions."""

from alembic import op

revision = "0007"
down_revision = "0006"


def upgrade():
    op.execute("""
        CREATE TABLE team_actor (
            id text PRIMARY KEY, name text NOT NULL UNIQUE,
            credential_digest bytea NOT NULL UNIQUE,
            created_at timestamptz NOT NULL DEFAULT now());
        CREATE TABLE team_membership (
            actor text REFERENCES team_actor(id) ON DELETE CASCADE,
            workspace text NOT NULL CHECK (workspace ~ '^team-[a-z0-9][a-z0-9-]{0,47}$'),
            role text NOT NULL CHECK (role IN ('operator','reviewer','viewer')),
            PRIMARY KEY (actor,workspace),
            UNIQUE (actor,workspace,role));
        ALTER TABLE browser_session ADD COLUMN actor text, ADD COLUMN workspace text, ADD COLUMN role text,
            ADD FOREIGN KEY (actor,workspace,role)
              REFERENCES team_membership(actor,workspace,role) MATCH FULL ON DELETE CASCADE;
        CREATE INDEX team_sessions ON browser_session(actor,workspace) WHERE actor IS NOT NULL;
    """)


def downgrade():
    op.execute("""
        DELETE FROM browser_session WHERE actor IS NOT NULL;
        ALTER TABLE browser_session DROP COLUMN actor, DROP COLUMN workspace, DROP COLUMN role;
        DROP TABLE team_membership,team_actor;
    """)
