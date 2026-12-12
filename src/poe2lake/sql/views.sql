-- Derived views. Rebuilt on every connect.

-- Game events parsed from Client.txt. Event lines start with ": ", which no
-- chat line can (chat lines start with a channel sigil such as # @ $ % &), so
-- a player typing "You have entered ..." in chat cannot fake an event.
CREATE OR REPLACE VIEW core.client_event AS
WITH typed AS (
    SELECT
        source_id, byte_offset, logged_at, pid, message,
        CASE
            WHEN regexp_matches(message, '^Generating level \d+ area "[^"]+" with seed \d+') THEN 'area_generated'
            WHEN regexp_matches(message, '^: You have entered .+\.$')                         THEN 'zone_entered'
            -- The 1.0 client logs zone changes this way instead. (null) and
            -- (unknown) are loading and login screens; "Act N" is the world map.
            WHEN regexp_matches(message, '^\[SCENE\] Set Source \[[^(\]][^\]]*\]$')
             AND NOT regexp_matches(message, '^\[SCENE\] Set Source \[Act \d+\]$')          THEN 'zone_entered'
            WHEN regexp_matches(message, '^: \S+ \([^)]+\) is now level \d+$')               THEN 'level_up'
            WHEN regexp_matches(message, '^: \S+ has been slain\.$')                          THEN 'death'
            WHEN regexp_matches(message, '^Connecting to instance server at ')                THEN 'instance_connect'
        END AS event_type
    FROM raw.client_log_line
    WHERE message IS NOT NULL
)
SELECT
    source_id, byte_offset, logged_at, pid, event_type,
    CASE event_type
        WHEN 'zone_entered' THEN coalesce(
            nullif(regexp_extract(message, '^: You have entered (.+)\.$', 1), ''),
            regexp_extract(message, '^\[SCENE\] Set Source \[(.+)\]$', 1))
    END AS zone_name,
    CASE event_type
        WHEN 'area_generated' THEN regexp_extract(message, 'area "([^"]+)"', 1)
    END AS area_code,
    CASE event_type
        WHEN 'area_generated' THEN TRY_CAST(regexp_extract(message, '^Generating level (\d+)', 1) AS INTEGER)
    END AS area_level,
    CASE event_type
        WHEN 'level_up' THEN regexp_extract(message, '^: (\S+) \(', 1)
        WHEN 'death'    THEN regexp_extract(message, '^: (\S+) has been slain', 1)
    END AS character_name,
    CASE event_type
        WHEN 'level_up' THEN regexp_extract(message, '\(([^)]+)\)', 1)
    END AS character_class,
    CASE event_type
        WHEN 'level_up' THEN TRY_CAST(regexp_extract(message, 'is now level (\d+)$', 1) AS INTEGER)
    END AS character_level,
    message
FROM typed
WHERE event_type IS NOT NULL;

-- One row per game launch (client process), with how it ended: the first
-- exit of that pid at or after the last log line. An exit more than 15
-- minutes later belongs to a later process that reused the pid. crashed is
-- NULL until the exit has been ingested.
CREATE OR REPLACE VIEW core.play_session AS
WITH session AS (
    SELECT
        source_id,
        pid,
        min(logged_at)                                          AS started_at,
        max(logged_at)                                          AS ended_at,
        round(date_diff('second', min(logged_at), max(logged_at)) / 60.0, 1) AS minutes,
        count(*)                                                AS log_lines
    FROM raw.client_log_line
    WHERE pid IS NOT NULL
    GROUP BY source_id, pid
), matched AS (
    SELECT s.*, e.exited_at, e.signal, e.exit_code
    FROM session s
    ASOF LEFT JOIN raw.game_exit e ON s.pid = e.pid AND e.exited_at >= s.ended_at
)
SELECT
    source_id, pid, started_at, ended_at, minutes, log_lines,
    CASE WHEN exited_at <= ended_at + INTERVAL 15 MINUTE THEN exited_at END  AS exited_at,
    CASE WHEN exited_at <= ended_at + INTERVAL 15 MINUTE THEN signal END     AS exit_signal,
    CASE WHEN exited_at <= ended_at + INTERVAL 15 MINUTE THEN exit_code END  AS exit_code,
    CASE WHEN exited_at <= ended_at + INTERVAL 15 MINUTE THEN signal IS NOT NULL END AS crashed
FROM matched;

-- Exchange markets with a readable short name and the exchange rate as
-- quote items per one base item: from the lowest and highest ratio the
-- snapshot reports, and from the hour's traded volumes.
CREATE OR REPLACE VIEW core.exchange_rate AS
SELECT
    change_id,
    to_timestamp(change_id)                                         AS snapshot_at,
    league,
    market_id,
    base_item,
    quote_item,
    regexp_extract(base_item,  '[^/]+$')                            AS base_short,
    regexp_extract(quote_item, '[^/]+$')                            AS quote_short,
    volume_base,
    volume_quote,
    lowest_ratio_quote  / nullif(lowest_ratio_base, 0)              AS quote_per_base_at_lowest,
    highest_ratio_quote / nullif(highest_ratio_base, 0)             AS quote_per_base_at_highest,
    -- The volume-weighted rate the hour's trades actually happened at.
    volume_quote::DOUBLE / nullif(volume_base, 0)                   AS quote_per_base_traded
FROM raw.exchange_market;
