# Geolocations found (daily UA geolocation report → editor)

The scheduled task "Günlük UA Geolocation Raporu" (08:34 Istanbul) reads GeoConfirmed's Ukraine map
(geoconfirmed.org — plain HTTPS, no browser needed), keeps the Ukrainian-side geolocations, and, besides its
Turkish report, stores them here:

    python3 -I tools/gc_fetch.py /tmp/geo_new.json            # last 10 days of GeoConfirmed, new ones only
    python3 -I tools/geo_store.py /tmp/geo_new.json           # writes geo/found.json
    git add geo/found.json geo/gc_seen.json

`gc_fetch.py` asks `/api/placemark/Ukraine` for every placemark, skips those already looked at
(`geo/gc_seen.json`, 30 days), reads `/api/placemark/detail/<id>` for the rest and keeps the Ukrainian side
(a linked unit with a Ukrainian ORBAT structure, or faction "Ukraine" with no Russian unit). `--from/--to
YYYY-MM-DD` scan a given window. GeoConfirmed adds placemarks some hours after the geolocator's post, and its
date is the incident date, so a 10-day window catches late additions.
Entries from an X scan (a JSON list in the same format, without "gc") can still be stored the same way.

`geo/found.json` = `{ "updated": "…Z", "items": [ {id, url, date, time, unit, unit_tr, place, oblast, lat, lon,
coords_text, plus, geolocator, links[], side, added, fromPlus?, desc?, gc?} ] }`, newest first, 60 days kept.
`gc` = GeoConfirmed placemark id (its page: geoconfirmed.org/ukraine/<gc>, also in links); one post with several
placemarks gives several entries (id `g<gc>`); `desc` = GeoConfirmed's description of what the footage shows.
Only what a post says is stored; the one computation is a full Plus Code turned into coordinates.
The site's editor shows it as GEOLOCATIONS FOUND (FRONTLINES — EVENT tab) and matches each entry with the events
in the browser; ADD GEO / → NEW EVENT write into the editor only — PUBLISH sends them.
The task writes nothing else in this repository (geo/found.json, geo/gc_seen.json).

## geo/prep.json — prepared drafts for entries not in Frontlines

Written by Claude from each entry's footage post (Telegram embed text / X text) and GeoConfirmed's description.
`{updated, note, groups:[{k, c, t, y?, m?, v?, ids[]}]}` — one group per footage post (several placemarks of one
post share a group). `c`: `E` Frontlines event (`t` English title, `y` event type), `A` strike inside Russia for
Ambargo (`t` name, `y` Ambargo type; the point is where it was filmed from, not the target), `R` Russian-side
footage, `X` skip (`t` reason). `m`: the footage post (main source), `v`: it has video.
In the editor's GEO BOX an `E` card shows "READY"; → NEW EVENT (READY) fills the title, type, video flag, main
source (QUICK ADD reads its media), coordinates, geolocation source and photos, and puts the group's other
placemarks under MORE GEOLOCATIONS; saving marks every entry of the group as added.

## Telegram videos → GitHub releases (RELEASES-v1)

The editor no longer uploads public Telegram post videos into media/tg/. It writes
`https://github.com/holamaamor/frontlineq-data/releases/download/tgv-YYYY-MM/link-<channel>-<post>-<slot>.mp4`
into the record and starts `.github/workflows/tg-release.yml` (tools/tg_release.py), which downloads the video
from the post's public web view, re-encodes it (<= 720p) and uploads it to that monthly release with
Content-Type video/mp4. A sweep every 30 minutes fills any such address in data.json that is still missing.
Covers stay in media/tg (tg-thumbnail.yml). Inbox bot videos (tg-video.yml) still go to media/tg for now.

## Late details (LATEGEO-v1, 2026-12-20)
GeoConfirmed often adds a placemark's unit, side or source links hours or days after the point itself. gc_fetch.py
marks a placemark it had to leave out for that reason as `"<date>:wait"` in geo/gc_seen.json and looks at it again on
every run while its date is inside the window (10 days). Russian-side points and strikes on cities are not looked at
again. `--recheck` looks at every placemark of the window once more. geo/gc_dismissed.json lists placemarks removed
from the Geo Box on purpose (2026-12-19: 113 strikes inside Russia and 18 Russian-side posts); they never come back.
GEODISMISS-v1 (2026-12-28): the editor's DISMISS writes the entry's GeoConfirmed id into `ids` (an entry without one:
its id into `other`) and BACK TO NEW takes it out, so a dismissed entry is hidden on every device and the scan never
brings it back. Keep both lists when this file is edited by hand.

## geo/events.json — GeoConfirmed 2026 front-line geolocations as events (GEOEV-v1)

`{built, source, events:[…]}` — every Ukrainian-side GeoConfirmed placemark of 2026 on the active front that was not
yet on Frontlines, grouped by footage post (one event per post; its other placemarks in `geoMore`). Each event has the
usual fields (front, sector, title, unit, type, date, operation, geo, video, media, mainSrc, geoSrc, extraSrc,
geoMedia, geoMore) plus `gc` (GeoConfirmed page) and `_gx` (stable id `gx-<sha1(main source)[:12]>`).
Titles and types were written by Claude from each post's text and GeoConfirmed's description; Russian channels and
Russian-side footage were left out. Media come from the source post: Telegram videos are copied into the
`tgv-<event month>` releases by gx-media.yml (6 jobs side by side, GXSHARD-v1; three failed runs → given up,
state/gx_failed_<job>.json); their covers are archived in media/tg (full-size frames where the post's file could be
read). X videos are copied into the same releases (x-<post>-<n>.mp4, X does not let other sites play its files) with
X's own frame as poster; X photos stay on twimg; YouTube links stay YouTube. `front` follows the fixed front zones
of the site (FRONTZONE-v1).
The site loads the file beside data.json, shows the events (marked `_gxf`) but never stores or publishes them; an
edited one becomes an ordinary event, a deleted one goes into data.json `gxGone`.

## GXFIX-v1 (2026-12-21) — clean-up of the bulk GeoConfirmed records
`tools/gxfix/gxfix.py` (+ `unitmap.py`) rewrote `geo/events.json` once; it needs the import's working files (/tmp/gx, /tmp/fz) to run again.
- unit: the owner's spelling for the same unit (`UNIT_MAP`; a sub-unit is never folded into its parent); empty units filled from the main
  source's channel, then its text, then GeoConfirmed; 128 stay empty (aggregator / geolocator posts that name no unit).
- front: the zone holding most of a record's geolocations (the main point moves into it); open sea → crimea.
  With one front selected the site shows only an imported record's points inside that front (index.html GXFIX-v1).
- sector: nearest sector centre of that front (names the owner uses); Russian border areas → Belgorod/Bryansk/Kursk sectors,
  Crimea → "Crimea — <city>", sea → Black Sea / Sea of Azov sector, >45 km from any centre → "Occupied rear — deep strike".
- operation: named operations from the source text (Vivaldi, Inferno/-2/-3, Crimean Switch Off, PPOpad, MoLoCHKa, Abetka, Zastava,
  Akhmat Snow, Veles, Whale) or by unit + area + dates (Vivaldi: 3rd Corps units, Zapad, from 2026-09-15; Veles: Khartiia, ≤35 km of
  Kupiansk, 15 Oct–30 Nov; Whale: Air Assault units on the Oleksandrivka direction, 29 Jan–4 Dec 2026); otherwise the owner's generic
  categories by event type (Middle/Deep Strike, SEAD/DEAD, Counter-battery, Raid, Reconnaissance, Assault/Defensive operation).

## EDGEO-v2 (2026-12-23)
Saved records got the fixes the editor's GEO BOX / QUICK ADD form now makes:
- a geolocator's X repost as main source → the original it names (YouTube / Facebook / Instagram); the repost goes under
  Extra sources. A unit's own X account (OFFICIAL_X or a handle the site's unit list knows) stays the main source.
- YouTube media start where GeoConfirmed's clip starts (`&t=<s>s`; the site's player turns it into `start=`).
- empty unit (or "—") → GeoConfirmed's unit, in the site's own spelling when the unit list knows it.
- Facebook / Instagram videos: the release address waits in the record's `_origVideo` field; the tg-release sweep
  copies it, then it replaces the X copy in `media`.

## OWNCOVER-v1 (2026-12-24) — video covers
Covers stay each video's OWN cover (the picture its original post shows), only sharper:
- 237 archived Telegram covers had been blown up from Telegram's 320 px thumbnail: the same frame was found in the
  1080p video (correlation >= 0.90) and saved at <= 1280 px, same file name.
- 141 videos whose own Telegram cover is plain black got the clearest frame of the video instead (user's choice).
- 130 posts with a designed cover of their own (not a frame of the video): state/cover_queue.json; tg-release
  (tools/tg_release.py own_covers, started by a push of the queue and by every sweep) has the bot read the post's
  video_cover at full size and writes it over the archived 320 px copy. A post the bot cannot read is tried 3 times.
- YouTube thumbnails: maxresdefault (falls back to hqdefault in the site when a video has none).
