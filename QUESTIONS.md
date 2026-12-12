# Questions log

The roadmap for this project. Every time playing raises a question that data
could answer, it goes here with the date. A question becomes a feature when it
keeps coming back.

Status: `open`, `answerable` (the lake has the data, no view yet), `answered`.

| Date | Question | Source | Data needed | Status |
|------|----------|--------|-------------|--------|
| 2026-12-12 | How long does each act take me, and where do I slow down? | simulated new player | `core.client_event` zone_entered + level_up | answerable |
| 2026-12-12 | Where do I die most, and at what level? | simulated new player | death + preceding zone_entered | answerable |
| 2026-12-12 | Am I over- or under-levelled for the zone I'm in? | simulated new player | area_generated level vs character level | answerable |
| 2026-12-12 | How many hours have I played this week? | simulated new player | `core.play_session` | answered |
| 2026-12-12 | What is a Divine Orb worth in Exalted Orbs right now, and is it rising? | simulated new player | `core.exchange_rate` | answered |
| 2026-12-12 | Which currency should I sell now and which should I hold? | simulated new player | exchange time series + a forecast | open |
| 2026-12-12 | As a brand-new player, which build should I play this league? | real player | build or ladder popularity by class/ascendancy/skill from a legal public source (none in the lake yet; poe.ninja builds returned 403) | open |

Rows marked *simulated new player* were written by Claude imagining a first
league. Rows from real play replace them over time.
