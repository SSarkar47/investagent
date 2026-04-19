-- Bronze Layer Schema - raw_articles
-- Run this once against your Supabase project (SQL editor or migration tool).

-- Enum types for constrained fields
CREATE TYPE source_type_enum AS ENUM ('news', 'filing', 'social', 'report', 'patent', 'jobs', 'fundamentals', 'macro');
CREATE TYPE status_enum      AS ENUM ('raw', 'processed', 'error', 'duplicate');

CREATE TABLE IF NOT EXISTS raw_articles (
    -- Identity
    id                  UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    url                 TEXT NOT NULL,
    url_hash            CHAR(64) UNIQUE NOT NULL,       -- SHA-256(url) - identity dedup
    content_hash        CHAR(64),                       -- SHA-256(body_text) - change detection

    -- Source metadata
    source              TEXT NOT NULL,                  -- e.g. "reuters", "sec_edgar"
    source_type         source_type_enum NOT NULL,
    headline            TEXT,
    body_text           TEXT,
    author              TEXT,
    published_at        TIMESTAMPTZ,
    data_as_of          TIMESTAMPTZ,
    ticker              TEXT,
    sector_tags         TEXT[],
    country             TEXT DEFAULT 'IN',
    language            TEXT DEFAULT 'en',

    -- Ingestion provenance
    scraped_at          TIMESTAMPTZ DEFAULT now(),
    ingestion_run_id    UUID NOT NULL,
    parser_version      TEXT NOT NULL,
    http_status         SMALLINT,
    raw_html_location   TEXT,                           -- path in raw-html object storage bucket

    -- Status + diagnostics
    status              status_enum DEFAULT 'raw',
    error_reason        TEXT
);

-- Indexes for downstream query patterns
CREATE INDEX IF NOT EXISTS idx_raw_articles_status       ON raw_articles (status);
CREATE INDEX IF NOT EXISTS idx_raw_articles_source       ON raw_articles (source);
CREATE INDEX IF NOT EXISTS idx_raw_articles_published_at ON raw_articles (published_at DESC);
CREATE INDEX IF NOT EXISTS idx_raw_articles_run_id       ON raw_articles (ingestion_run_id);
CREATE INDEX IF NOT EXISTS idx_raw_articles_ticker       ON raw_articles (ticker);
CREATE INDEX IF NOT EXISTS idx_raw_articles_ticker_type  ON raw_articles (ticker, source_type, status);

-- Scoped writer role (run as superuser once)
-- CREATE ROLE scraper_writer WITH LOGIN PASSWORD 'replace_me';
-- GRANT INSERT, UPDATE ON raw_articles TO scraper_writer;
