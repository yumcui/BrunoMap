ALTER TABLE events
    ADD COLUMN IF NOT EXISTS source_occurrence_key TEXT,
    ADD COLUMN IF NOT EXISTS source_event_id BIGINT,
    ADD COLUMN IF NOT EXISTS source_parent_id BIGINT,
    ADD COLUMN IF NOT EXISTS is_canceled BOOLEAN DEFAULT FALSE NOT NULL,
    ADD COLUMN IF NOT EXISTS is_online BOOLEAN DEFAULT FALSE NOT NULL,
    ADD COLUMN IF NOT EXISTS is_all_day BOOLEAN DEFAULT FALSE NOT NULL,
    ADD COLUMN IF NOT EXISTS image_url TEXT,
    ADD COLUMN IF NOT EXISTS cost TEXT,
    ADD COLUMN IF NOT EXISTS audience TEXT[],
    ADD COLUMN IF NOT EXISTS last_modified_source BIGINT,
    ADD COLUMN IF NOT EXISTS scraped_at TIMESTAMPTZ DEFAULT NOW();

ALTER TABLE events
    ALTER COLUMN timezone TYPE VARCHAR(64);

ALTER TABLE events
    ALTER COLUMN event_type TYPE TEXT;

CREATE UNIQUE INDEX IF NOT EXISTS idx_events_source_occurrence_key
    ON events (source_occurrence_key);

CREATE INDEX IF NOT EXISTS idx_events_source_event_id
    ON events (source_event_id);

CREATE INDEX IF NOT EXISTS idx_events_is_canceled
    ON events (is_canceled) WHERE is_canceled = FALSE;

CREATE TABLE IF NOT EXISTS scrape_runs (
    run_id BIGSERIAL PRIMARY KEY,
    started_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    finished_at TIMESTAMPTZ,
    json_count INT,
    ical_count INT,
    inserted INT DEFAULT 0,
    updated INT DEFAULT 0,
    canceled INT DEFAULT 0,
    skipped INT DEFAULT 0,
    errors INT DEFAULT 0,
    error_summary TEXT,
    feed_window_start DATE,
    feed_window_end DATE
);

CREATE INDEX IF NOT EXISTS idx_scrape_runs_started_at
    ON scrape_runs (started_at DESC);
