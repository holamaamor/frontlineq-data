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
