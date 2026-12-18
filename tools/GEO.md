# Geolocations found (daily UA geolocation report → editor)

The scheduled task "Günlük UA Geolocation Raporu" (08:34 Istanbul) reads the X geolocators, keeps the
Ukrainian-side geolocations of the last 24 hours, and, besides its Turkish report, stores them here:

    python3 tools/geo_store.py /tmp/geo_new.json --report-date YYYY-MM-DD   # writes geo/found.json

`geo/found.json` = `{ "updated": "…Z", "items": [ {id, url, date, time, unit, unit_tr, place, oblast, lat, lon,
coords_text, plus, geolocator, links[], side, added, fromPlus?} ] }`, newest first, 21 days kept.
Only what a post says is stored; the one computation is a full Plus Code turned into coordinates.
The site's editor shows it as GEOLOCATIONS FOUND (FRONTLINES — EVENT tab) and matches each entry with the events
in the browser; ADD GEO / → NEW EVENT write into the editor only — PUBLISH sends them.
The task writes nothing else in this repository.
