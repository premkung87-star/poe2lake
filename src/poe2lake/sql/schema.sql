-- Tables are created idempotently: running this file again changes nothing.
-- raw.*  holds source data as received, one row per source record.
-- ops.*  holds ingestion bookkeeping (cursors, fetched hours).
-- core.* holds views derived from raw.* (see views.sql). Views are rebuilt on
--        every connect, so parsing rules can change without re-ingesting.
CREATE SCHEMA IF NOT EXISTS raw;
CREATE SCHEMA IF NOT EXISTS ops;
CREATE SCHEMA IF NOT EXISTS core;

-- One row per market (currency pair) per league per hourly snapshot from
-- https://web.poecdn.com/api/currency-exchange/poe2/<change_id>.
-- change_id is the API's own hour key (a Unix timestamp on the hour). Whether
-- the snapshot covers the hour that starts or ends at change_id is not
-- documented, so the raw table keeps the key as given.
CREATE TABLE IF NOT EXISTS raw.exchange_market (
    change_id            BIGINT  NOT NULL,
    league               VARCHAR NOT NULL,
    market_id            VARCHAR NOT NULL,
    base_item            VARCHAR NOT NULL,  -- market_pair[0]
    quote_item           VARCHAR NOT NULL,  -- market_pair[1]
    volume_base          BIGINT,
    volume_quote         BIGINT,
    lowest_stock_base    BIGINT,
    lowest_stock_quote   BIGINT,
    highest_stock_base   BIGINT,
    highest_stock_quote  BIGINT,
    lowest_ratio_base    DOUBLE,
    lowest_ratio_quote   DOUBLE,
    highest_ratio_base   DOUBLE,
    highest_ratio_quote  DOUBLE,
    PRIMARY KEY (change_id, league, market_id)
);

CREATE TABLE IF NOT EXISTS ops.exchange_hour (
    change_id     BIGINT PRIMARY KEY,
    market_count  INTEGER     NOT NULL,
    raw_path      VARCHAR     NOT NULL,
    fetched_at    TIMESTAMPTZ NOT NULL
);

-- One row per line of the game's Client.txt log.
-- source_id identifies one physical log file (a hash of its first bytes), so a
-- truncated or replaced log starts a new source instead of corrupting offsets.
CREATE TABLE IF NOT EXISTS raw.client_log_line (
    source_id    VARCHAR NOT NULL,
    byte_offset  BIGINT  NOT NULL,
    logged_at    TIMESTAMP,          -- local wall clock, as the game wrote it
    tick_ms      BIGINT,
    level        VARCHAR,
    pid          INTEGER,            -- client process id: one per game launch
    message      VARCHAR,            -- text after "] "; NULL if the prefix did not parse
    raw_line     VARCHAR NOT NULL,
    PRIMARY KEY (source_id, byte_offset)
);

CREATE TABLE IF NOT EXISTS ops.log_cursor (
    source_id   VARCHAR PRIMARY KEY,
    path        VARCHAR     NOT NULL,
    bytes_read  BIGINT      NOT NULL,
    updated_at  TIMESTAMPTZ NOT NULL
);

-- How each game process ended, from launchd in the macOS unified log.
-- signal is NULL for a normal exit; exit_code is NULL for a signal.
CREATE TABLE IF NOT EXISTS raw.game_exit (
    pid         INTEGER   NOT NULL,
    exited_at   TIMESTAMP NOT NULL,  -- local wall clock, like raw.client_log_line
    signal      VARCHAR,             -- SIGSEGV, SIGABRT, ...
    exit_code   INTEGER,
    sent_by     VARCHAR,
    ran_for_ms  BIGINT,
    PRIMARY KEY (pid, exited_at)
);
