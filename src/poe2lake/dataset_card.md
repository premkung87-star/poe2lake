---
pretty_name: Path of Exile 2 Currency Exchange (hourly)
license: other
tags:
  - path-of-exile-2
  - game-economy
  - time-series
configs:
  - config_name: default
    data_files: "exchange/*/data.parquet"
---

# Path of Exile 2 Currency Exchange, hourly

Every hourly snapshot of the in-game Currency Exchange for Path of Exile 2, for
every league, from the 1.0 launch (2026-12-11) onward. Collected by
poe2lake, an open-source personal data project, from
GGG's public endpoint `https://web.poecdn.com/api/currency-exchange/poe2/<hour>`.
Updated every few hours by a scheduled job.

## Files

One Parquet file per UTC day: `exchange/day=YYYY-MM-DD/data.parquet`.

## Columns

| Column | Meaning |
|--------|---------|
| `change_id` | The API's hour key, a Unix timestamp on the hour |
| `league` | League name, including private leagues |
| `market_id` | `base_item|quote_item` |
| `base_item`, `quote_item` | Internal item paths, for example `Metadata/Items/Currency/CurrencyModValues` (Divine Orb) |
| `volume_base`, `volume_quote` | Units of each side traded during the hour |
| `lowest_stock_*`, `highest_stock_*` | Lowest and highest stock listed for each side |
| `lowest_ratio_*`, `highest_ratio_*` | Lowest and highest listed ratio, as a pair of counts |

`volume_quote / volume_base` gives the volume-weighted rate the hour traded at.

## Example

```sql
SELECT to_timestamp(change_id) AS hour, volume_quote / volume_base AS exalted_per_divine
FROM 'hf://datasets/<this-repo>/exchange/*/data.parquet'
WHERE league = 'Conquerors of Wraeclast'
  AND base_item  = 'Metadata/Items/Currency/CurrencyModValues'
  AND quote_item = 'Metadata/Items/Currency/CurrencyAddModToRare'
  AND volume_base > 0
ORDER BY hour;
```

## Source and terms

The data comes from Grinding Gear Games' public Currency Exchange endpoint. This
dataset isn't affiliated with or endorsed by Grinding Gear Games in any way.
