ALTER TABLE events
    ADD COLUMN IF NOT EXISTS derived_badges TEXT[];
