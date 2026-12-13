# Murr

A moving picture of the world made from small, free, public signals: earthquakes, volcanoes, wildfires, storms, rocket launches, Taiwan's power grid, geocoded news events (GDELT) and what people in each country are reading on Wikipedia.

One shared feed, read by Undercurrent (industry map) and Castor (social game).

## Feed

- Latest: `https://raw.githubusercontent.com/hsuhaocheng/murr/data/latest.json`
- Daily history: `https://raw.githubusercontent.com/hsuhaocheng/murr/data/days/YYYY-MM-DD.json`
- Updated hourly by `.github/workflows/collect.yml` (`collector/collect.py`, Python standard library only).

## Schema `murr/signal@0`

| field | meaning |
|---|---|
| `id` | `source:source-id`, stable |
| `t` / `seen` | event time / time we fetched it (UTC ISO 8601) |
| `lat`, `lon`, `place`, `country` | where (country is ISO 3166-1 alpha-2 when known) |
| `topic` | earth, weather, fire, space, energy, transport, economy, people, nature, tech, gov |
| `kind` | earthquake, volcano, wildfire, tropical_cyclone, flood, launch, grid_load, geomagnetic, news_event, attention, ... |
| `title` | our own short line (Traditional Chinese) |
| `weight` | 0–1, for size and ranking |
| `say_zh` | a casual line a game character could say (null for sensitive events) |
| `industries` | industries Undercurrent can link to |
| `data` | source numbers (magnitude, alert level, load, ...) |
| `source`, `link` | key into the feed's `sources` block, and the original item |

The feed's `sources` block carries each source's license and the exact credit line. Anything that shows the data must show the credit lines. `errors` lists sources that failed on the last run.

## Sources and credits

USGS (public domain) · 気象庁 (公共データ利用規約 1.0, edited) · GDACS (EC JRC / UN OCHA) · NASA EONET · Global Volcanism Program, Smithsonian Institution · The Space Devs Launch Library 2 · NOAA SWPC · 台灣電力公司 (政府資料開放授權條款 1.0) · The GDELT Project · Wikimedia pageviews (CC0). Base map: Natural Earth via world-atlas.

No personal data is stored. News items keep only a link, counts and our own short label, not headlines.
