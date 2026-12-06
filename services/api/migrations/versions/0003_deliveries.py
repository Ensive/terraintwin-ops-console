"""One unconfirmed delivery per run, serialized under the run row lock."""

from alembic import op

revision = "0003"
down_revision = "0002"


def upgrade():
    op.execute("""ALTER TABLE command ADD COLUMN delivery_version bigint;
        CREATE UNIQUE INDEX one_delivery ON command(run_id) WHERE status='accepted' AND delivery_version IS NOT NULL;""")


def downgrade():
    op.execute("DROP INDEX one_delivery; ALTER TABLE command DROP COLUMN delivery_version;")
