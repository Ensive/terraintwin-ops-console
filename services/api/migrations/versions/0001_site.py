"""Initial, forward-only local inspection schema."""

from alembic import op

revision = "0001"
down_revision = None


def upgrade():
    op.execute("""
    CREATE EXTENSION IF NOT EXISTS postgis;
    CREATE TABLE mission (
        id text PRIMARY KEY, workspace text NOT NULL, name text NOT NULL,
        revision integer NOT NULL DEFAULT 1, boundary geometry(Polygon,4326) NOT NULL,
        created_at timestamptz NOT NULL DEFAULT now());
    CREATE TABLE plan (
        mission_id text REFERENCES mission, revision integer NOT NULL, scenario text NOT NULL,
        route geometry(LineString,4326) NOT NULL, terrain_version text NOT NULL,
        warnings jsonb NOT NULL, PRIMARY KEY(mission_id,revision));
    CREATE TABLE run (
        id text PRIMARY KEY, mission_id text REFERENCES mission, config jsonb NOT NULL,
        state text NOT NULL DEFAULT 'ready', control_version integer NOT NULL DEFAULT 0,
        sim_time_ms bigint NOT NULL DEFAULT 0, cursor bigint NOT NULL DEFAULT 0,
        scenario_flags jsonb NOT NULL DEFAULT '{"gnss_degraded": false,"link_down": false}',
        duplicates bigint NOT NULL DEFAULT 0, created_at timestamptz NOT NULL DEFAULT now());
    CREATE TABLE event (
        run_id text REFERENCES run, cursor bigint NOT NULL, event_id text NOT NULL UNIQUE,
        source_id text NOT NULL, source_epoch text NOT NULL, source_sequence bigint NOT NULL,
        sim_time_ms bigint NOT NULL, type text NOT NULL, asset_id text, body jsonb NOT NULL,
        backfilled boolean NOT NULL, received_at timestamptz NOT NULL DEFAULT clock_timestamp(), PRIMARY KEY(run_id,cursor),
        UNIQUE(run_id,source_id,source_epoch,source_sequence));
    CREATE INDEX event_pose ON event(run_id,type,asset_id,sim_time_ms DESC,cursor DESC);
    CREATE INDEX event_timeline ON event(run_id,cursor DESC) WHERE type <> 'pose';
    CREATE TABLE command (
        id text PRIMARY KEY, run_id text REFERENCES run, actor text NOT NULL, action text NOT NULL,
        idempotency_key text NOT NULL, request jsonb NOT NULL, expected_version int NOT NULL,
        expires_at timestamptz NOT NULL, created_at timestamptz NOT NULL DEFAULT now(),
        status text NOT NULL, reason text NOT NULL, correlation_id text NOT NULL,
        UNIQUE(run_id,actor,idempotency_key));
    CREATE TABLE finding (
        id text PRIMARY KEY REFERENCES event(event_id), run_id text REFERENCES run,
        title text NOT NULL, description text NOT NULL, asset_id text NOT NULL, sim_time_ms bigint NOT NULL,
        location geometry(Point,4326) NOT NULL, status text NOT NULL DEFAULT 'open');
    CREATE TABLE media (
        id text PRIMARY KEY, finding_id text REFERENCES finding, input_key text NOT NULL, fixture text,
        digest text, idem text NOT NULL, status text NOT NULL DEFAULT 'pending',
        content_type text, width int, height int, attempts int NOT NULL DEFAULT 0, error text,
        next_try timestamptz NOT NULL DEFAULT now(), UNIQUE(finding_id,idem));
    CREATE TABLE audit (id bigserial PRIMARY KEY, at timestamptz DEFAULT now(),actor text NOT NULL,
        target text NOT NULL, action text NOT NULL, result text NOT NULL, correlation_id text NOT NULL);
    """)


def downgrade():
    raise RuntimeError("Restore a matched backup to reverse the initial schema.")
