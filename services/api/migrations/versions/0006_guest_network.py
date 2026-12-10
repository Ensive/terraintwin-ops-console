"""Retain an expiring pseudonymous network association with each public workspace."""

from alembic import op

revision = "0006"
down_revision = "0005"


def upgrade():
    # Existing workspaces remain valid and continue counting toward global capacity.
    op.execute("""ALTER TABLE guest_quota
        ADD COLUMN network_digest bytea,
        ADD COLUMN issued_at timestamptz NOT NULL DEFAULT now()""")


def downgrade():
    op.execute("ALTER TABLE guest_quota DROP COLUMN network_digest, DROP COLUMN issued_at")
