# Ambargo update from InformNapalm "Fire" (AMBFIRE-v1, 2026-12-27)

Source: InformNapalm's Fire database (informnapalm.org/db/russia-on-fire), whose data is a Google My Maps
layer (mid=1S31Zj7-yzaFlLEhXaw7-wLE4hXjqGu3P). The site itself blocks the sandbox, so the KML is fetched by a
short-lived branch job (fire-fetch.yml.txt: put it on a temporary branch, push, read fire/map.kml, delete the branch).

Steps used for Oct 1 - Dec 24 2026 (230 records):
1. Parse the KML placemarks; the date is in the name (dd.mm.yy); folders mix years. Keep the ones after the last
   Ambargo date and compare with data.json `ambargo` by date + place (the 5 October records matched exactly).
2. Region: the oblast named in the title, otherwise the Natural Earth admin-1 polygon (regmap.json maps its names
   to the site's own spellings: Moskova, Voronej, Bashkurdistan, Tataristan, Nijniy Novgorod, Hanti-Mansi ...).
3. Each item classified by hand into the Ambargo fields (type, method, unit, operation, weapon, loc, English name
   and note) — build.py writes the records. Unit conventions: partisans (Atesh, Black Spark, LSR) -> GUR, SABOTAGE,
   'Unnamed'; a strike claimed by the General Staff / SOF / SBU / USF post in the sources -> that unit; else NA.
4. tgscan.py reads each Telegram source post through the media Worker proxy (photos, video count, video thumbs).
5. media.py saves photos to amb/media/<ch>_<post>_<n>.jpg (into `media`) and queues videos in the hidden field
   `_wantMedia` as release links (tgv-<record month>/link-<ch>-<post>-<slot>.mp4#flvposter=<cover>), with the small
   Telegram thumb as cover in media/tg/. Posts used by 4+ records (daily summaries) and posts more than 2 days off
   the record date are skipped.
6. The tg-release sweep copies the queued videos (it reads every release link in data.json) and upgrades the small
   covers from the video (HIRESCOVER-v1). Once a copy exists, the link moves from `_wantMedia` to the front of `media`.
