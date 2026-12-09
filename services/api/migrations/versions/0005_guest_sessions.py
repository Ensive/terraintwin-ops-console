"""Bound the lifetime and write budget of a public visitor workspace."""

from alembic import op

revision = "0005"
down_revision = "0004"


def upgrade():
    op.execute("""CREATE TABLE guest_quota (session_id text PRIMARY KEY REFERENCES browser_session ON DELETE CASCADE,
        writes integer NOT NULL DEFAULT 0 CHECK(writes >= 0))""")


def downgrade():
    op.execute("DROP TABLE guest_quota")
