# poe2lake

A personal data lake for **Path of Exile 2**. It keeps two things from the first
day of a new player's first league:

1. **Your own play**: every zone, level-up, death and session, read from the
   game's `Client.txt` log.
2. **The market**: every hourly snapshot of the in-game Currency Exchange, from
   GGG's public CDN.

Both land in one DuckDB file, so you can ask questions of your play and the
economy with SQL.

The project starts on 2026-12-11, the PoE2 1.0 launch of the *Conquerors of
Wraeclast* league, and grows from the questions a new player actually asks
while playing (see [`QUESTIONS.md`](QUESTIONS.md)).

## Rules this project follows

GGG's [Terms of Use](https://www.pathofexile.com/legal/terms-of-use-and-privacy-policy)
ban any tool that interacts with the game client. This project:

- **only reads** `Client.txt`, a file the game has already written. It never reads
  game memory, inspects network traffic, or sends input to the game. On macOS
  it also reads launchd's exit records for the game from the system log
  (`log show`), to tell a crash from a normal quit.
- **only calls** the public Currency Exchange endpoint, once per hour of data,
  with a pause between requests. It does not scrape the trade site.
- never asks for or stores a `POESESSID` or any account credential.

This product isn't affiliated with or endorsed by Grinding Gear Games in any way.

## Architecture

```
 Client.txt (local)              web.poecdn.com/api/currency-exchange/poe2/<hour>
        |                                         |
        | poe2lake log                            | poe2lake exchange
        | (byte-offset cursor,                    | (one immutable snapshot per hour,
        |  complete lines only)                   |  raw JSON kept in data/raw/)
        v                                         v
  raw.client_log_line                      raw.exchange_market
        |                                         |
        +------------------+----------------------+
                           v
     core.client_event   core.play_session   core.exchange_rate
     (SQL views, rebuilt on every run: change a parsing rule, re-run, done)
```

- **raw** tables keep source records as received. Re-running any command is
  safe: the log loader resumes from a byte offset, and an exchange hour is
  replaced as a whole.
- **core** views hold every parsing rule, so improving one needs no re-ingest.
- **ops** tables record cursors and which hours were fetched.

## Quick start

Requires [uv](https://docs.astral.sh/uv/).

```bash
uv sync
uv run poe2lake exchange          # backfill market hours since league start
uv run poe2lake log               # load new lines from Client.txt, and game exits on macOS
uv run poe2lake status            # what the lake holds
```

`poe2lake log` looks for `Client.txt` in the usual places. If it can't find it,
pass `--path` or set `POE2_CLIENT_LOG`. The standalone macOS client writes it to
`~/Library/Application Support/Path of Exile 2/Cache/Logs/Client.txt`.

`core.play_session` has one row per game launch. `crashed` is true when the
process ended on a signal (`exit_signal`, for example `SIGSEGV`). macOS keeps
these exit records for a few days only, so run `poe2lake log` after you play.

Query the lake:

```bash
duckdb data/poe2.duckdb -c "
  SELECT snapshot_at, round(quote_per_base_traded, 1) AS exalted_per_divine
  FROM core.exchange_rate
  WHERE league = 'Conquerors of Wraeclast'
    AND base_short = 'CurrencyModValues' AND quote_short = 'CurrencyAddModToRare'
  ORDER BY snapshot_at"
```

## Public dataset

The market half of the lake is public. A GitHub Actions workflow
([`.github/workflows/exchange.yml`](.github/workflows/exchange.yml)) runs every
6 hours on a clean runner and publishes one Parquet file per UTC day to a
Hugging Face dataset. The dataset is the job's only state: each run downloads
the newest day, fetches the hours after it, and re-uploads the days it touched.

```bash
HF_TOKEN=... uv run poe2lake publish --repo your-name/poe2-currency-exchange
```

Your `Client.txt` data never leaves your machine.

## Tests

```bash
uv run pytest
```

The log tests use a synthetic `Client.txt` written in the documented format.
They check the parsed events, that chat lines can't fake an event, that
re-runs are idempotent, and that a half-written line waits for the next run.

## Known unknowns

- The Currency Exchange API doesn't say whether snapshot `<hour>` covers the hour
  that starts or ends at that timestamp. The raw table keeps the key as given.
- Item names are internal paths (for example `CurrencyModValues` is the Divine
  Orb). There's no readable-name table yet.
