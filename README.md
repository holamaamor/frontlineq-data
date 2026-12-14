# frontlineq-data

Data files for the **Frontlines** site. They live here, outside the site repo, so that updating
them never triggers a Netlify production deploy (each one costs 15 of the 300 monthly free credits).

| file | written by | content |
|---|---|---|
| `data.json` | the site's editor → **PUBLISH** button | events, desk posts, ambargo records, loss counters |
| `auto.json` | the daily scheduled task (`tools/`) | DeepState zones, Ukrainian unit positions, loss counters (Blood Loss of Russia), Mediazona figures (`cargo200`) |
| `cargo200/*.json` | one-off builds (`tools/` + the iStories scrape) | CARGO200 map data: where the dead lived, places of death, the modelled remainder of the estimate |
| `cargo200/front/` | `python3 tools/build_front.py` (`--update` adds the days up to today) | front-line history for the CARGO200 map: `index.json` (all frame dates), `pre.json` (schematic frames 2022-02-24 – 2024-07-01, redrawn from ISW assessments, about 5–10 km accurate), `YYYY-MM.json` (DeepState daily frames from 2024-07-08, simplified to ~200 m) |
| `state/` | the daily scheduled task | Militaryland unit ids already reviewed (`ml_seen.json`) and new ones waiting to be added to the site (`ml_pending.json`) |
| `reports/YYYY-MM-DD.md` | the daily scheduled task | short Turkish report of what each daily run updated |

The site reads both files from `https://raw.githubusercontent.com/holamaamor/frontlineq-data/main/`
(GitHub caches raw files for ~5 minutes) and falls back to the copies shipped with the site.

Sources: DeepStateMap.live (via cyterat/deepstate-map-data, GPL-3.0), schematic 2022–2024 front frames (longlinecode/russo-ukrainian-front-daily), Ukraine Control Map (owlmaps/map-data),
Ukrainian General Staff daily briefing (loss counters), Mediazona / BBC Russian named list (CARGO200), Militaryland.net (new unit pages). See `tools/DAILY.md` for the daily procedure.

## Public Telegram link previews

With **keep a permanent copy of images** enabled and a GitHub token configured in PUBLISH,
the editor can dispatch `tg-thumbnail.yml` for a public post. The token needs **Actions → Read and write**.
The job receives a public post URL, a kind (`image` or `cover`) and one-based slot numbers.
For an album, the editor sends a comma-separated list such as `1,2,4` in one job.

The job saves `media/tg/link-<channel>-<post>-<kind>-<slot>.jpg`. Photos reference
the JPEG directly. A Telegram card stores its encoded cover URL after `#flposter=`,
and a playable video uses `#flvposter=`. The hourly scan retries missing files
referenced by published records. It leaves the records and existing images alone.

## media/tg — Telegram inbox media

Photos and videos the site editor takes from its Telegram inbox. A browser cannot download Telegram files (no CORS on
api.telegram.org/file), so the editor starts `.github/workflows/tg-video.yml` with the PUBLISH token. The job logs the bot in
over MTProto (`tools/tg_video.py`, Telethon; any size up to 2 GB), downloads each forwarded message's media, re-encodes videos
to at most 720p and photos to at most 1600 px, and commits them here.
Needs three repository secrets: `TG_API_ID`, `TG_API_HASH` (my.telegram.org → API development tools) and `TG_BOT_TOKEN` (the inbox bot),
and the PUBLISH token needs "Actions: Read and write". Do not delete or rename these files: events link to them by raw URL.

## klen — KLEN front-line map

`klen/zones.json`: control zones (occupied / liberated / uncertain / RDK raid zones) of the KLEN public map
@Delibertate (https://klen.website/map/delibertate), read from its public read-only API by `tools/update_klen.py`.
Refreshed every 3 hours by `.github/workflows/klen.yml` (written only when the map changed). The site's MAP panel
switches the Frontlines map between DEEPSTATE (default) and KLEN.
