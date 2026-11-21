-- E3: operational stress environment (SaaS job platform).
-- Used for lock contention, idle-in-transaction, long-running query and bloat scenarios.
SELECT setseed(0.1903);

CREATE TABLE tenants (
    tenant_id     int PRIMARY KEY,
    name          text NOT NULL,
    plan          text NOT NULL,
    created_at    timestamptz NOT NULL
);

CREATE TABLE jobs (
    job_id        bigint PRIMARY KEY,
    tenant_id     int NOT NULL REFERENCES tenants,
    kind          text NOT NULL,
    state         text NOT NULL,
    priority      int NOT NULL,
    attempts      int NOT NULL DEFAULT 0,
    scheduled_at  timestamptz NOT NULL,
    updated_at    timestamptz NOT NULL
) WITH (autovacuum_enabled = false);

CREATE TABLE job_events (
    event_id      bigint PRIMARY KEY,
    job_id        bigint NOT NULL,
    event_type    text NOT NULL,
    detail        text,
    created_at    timestamptz NOT NULL
);

CREATE TABLE user_sessions (
    session_id    uuid PRIMARY KEY,
    tenant_id     int NOT NULL,
    user_email    text NOT NULL,
    last_seen     timestamptz NOT NULL,
    data          jsonb NOT NULL
);

CREATE TABLE inventory_counters (
    counter_id    int PRIMARY KEY,
    name          text NOT NULL,
    value         bigint NOT NULL
);

CREATE TABLE feature_flags (
    flag          text PRIMARY KEY,
    enabled       boolean NOT NULL,
    updated_at    timestamptz NOT NULL
);

INSERT INTO tenants
SELECT g, 'tenant-' || g, (ARRAY['free','pro','enterprise'])[1 + (g % 3)], now() - g * interval '3 day'
FROM generate_series(1, 300) g;

INSERT INTO jobs
SELECT g, 1 + (g % 300), (ARRAY['email','report','export','billing','sync'])[1 + (g % 5)],
       (ARRAY['queued','running','done','failed'])[1 + (g % 4)], g % 10, g % 4,
       now() - (g % 5000) * interval '1 minute', now()
FROM generate_series(1, 300000) g;

INSERT INTO job_events
SELECT g, 1 + (g % 300000), (ARRAY['enqueued','started','retried','finished','error'])[1 + (g % 5)],
       'detail ' || md5(g::text), now() - (g % 20000) * interval '1 minute'
FROM generate_series(1, 900000) g;

INSERT INTO user_sessions
SELECT md5(g::text)::uuid, 1 + (g % 300), 'u' || g || '@tenant.io', now() - (g % 3000) * interval '1 minute',
       jsonb_build_object('theme', CASE WHEN g % 2 = 0 THEN 'dark' ELSE 'light' END, 'n', g)
FROM generate_series(1, 100000) g;

INSERT INTO inventory_counters SELECT g, 'counter-' || g, 1000 FROM generate_series(1, 20) g;
INSERT INTO feature_flags VALUES ('new_checkout', true, now()), ('beta_reports', false, now()), ('dark_mode', true, now());

CREATE INDEX idx_jobs_state ON jobs (state);
CREATE INDEX idx_jobs_tenant ON jobs (tenant_id);
CREATE INDEX idx_job_events_type ON job_events (event_type);   -- unused by workload
-- intentionally missing: job_events(job_id)

-- bloat on jobs (queue churn with autovacuum disabled)
UPDATE jobs SET attempts = attempts + 1, updated_at = now() WHERE state IN ('queued','running');
UPDATE jobs SET state = 'done', updated_at = now() WHERE state = 'running';
DELETE FROM jobs WHERE state = 'failed' AND job_id % 2 = 0;

ANALYZE tenants, job_events, user_sessions, inventory_counters, feature_flags;
