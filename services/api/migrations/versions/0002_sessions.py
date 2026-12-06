"""Server-side mode epochs isolate replay from queued controls."""

from alembic import op

revision = "0002"
down_revision = "0001"


def upgrade():
    op.execute("""CREATE TABLE browser_session (
        id text PRIMARY KEY,mode text NOT NULL DEFAULT 'live',epoch integer NOT NULL DEFAULT 0,
        expires_at timestamptz NOT NULL DEFAULT now()+interval '8 hours');
        ALTER TABLE command ADD COLUMN session_id text;
        ALTER TABLE command ADD COLUMN session_epoch integer;
        ALTER TABLE media ADD COLUMN trace_id text;
        UPDATE command SET status='expired',reason='Session migration invalidated pending control'
        WHERE status='accepted';
    """)


def downgrade():
    op.execute("""ALTER TABLE command DROP COLUMN session_id,DROP COLUMN session_epoch;
        ALTER TABLE media DROP COLUMN trace_id;
        DROP TABLE browser_session;""")
