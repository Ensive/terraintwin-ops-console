"""Append-only evidence decisions and last device report per run."""

from alembic import op

revision = "0008"
down_revision = "0007"


def upgrade():
    op.execute("""
        ALTER TABLE run ADD COLUMN last_report_at timestamptz;
        CREATE INDEX run_history ON run(mission_id, created_at DESC, id DESC);
        CREATE INDEX mission_library ON mission(workspace, created_at, id);
        CREATE TABLE inspection_decision (
            run_id text REFERENCES run ON DELETE CASCADE,
            finding_id text REFERENCES finding ON DELETE CASCADE,
            version integer NOT NULL,
            cursor bigint NOT NULL,
            sim_time_ms bigint NOT NULL,
            recorded_at timestamptz NOT NULL DEFAULT clock_timestamp(),
            expires_at timestamptz NOT NULL,
            state text NOT NULL,
            detail jsonb NOT NULL,
            PRIMARY KEY(run_id, finding_id, version)
        );
        CREATE INDEX decision_expiry ON inspection_decision(expires_at) WHERE state='open';
    """)


def downgrade():
    op.execute("""
        DROP TABLE inspection_decision;
        DROP INDEX mission_library, run_history;
        ALTER TABLE run DROP COLUMN last_report_at;
    """)
