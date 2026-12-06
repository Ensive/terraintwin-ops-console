"""One active recording per external stream, independent of mission or workspace."""

from alembic import op

revision = "0004"
down_revision = "0003"


def upgrade():
    op.execute("""CREATE UNIQUE INDEX one_external_capture ON run ((config->>'source_mode'))
        WHERE config->>'source_mode' IN ('ros2','gazebo') AND state NOT IN ('completed','aborted')""")


def downgrade():
    op.execute("DROP INDEX one_external_capture")
