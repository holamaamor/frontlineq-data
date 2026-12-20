#!/usr/bin/env python3
"""Read new Ukrainian-side geolocations from GeoConfirmed's Ukraine map (geoconfirmed.org) and write them in
the input format of tools/geo_store.py, for the editor's GEOLOCATIONS FOUND box. No browser needed: the map's
own data service answers plain HTTPS requests.

Usage (repo root):
  python3 -I tools/gc_fetch.py /tmp/geo_new.json [--days 10] [--from YYYY-MM-DD] [--to YYYY-MM-DD] [--workers 3]
  python3 -I tools/gc_fetch.py /tmp/geo_new.json --refresh    # re-read every stored GeoConfirmed entry (new fields)
  python3 -I tools/gc_fetch.py /tmp/geo_new.json --recheck    # look again at every placemark of the window (seen or not)
  python3 -I tools/geo_store.py /tmp/geo_new.json
Then commit geo/found.json and geo/gc_seen.json.

What it does:
  1. GET /api/placemark/Ukraine (every placemark: id, date, lat, lon; ~7 MB) and keep those whose incident date
     is inside the window (default: the last 10 days).
  2. Skip placemarks already looked at (geo/gc_seen.json, kept 30 days), so each run fetches only new ones.
     LATEGEO-v1: GeoConfirmed often adds the unit, the side or the source links hours or days after the point —
     a placemark left out for that reason ("<date>:wait" in gc_seen.json) is looked at again by every run while it
     is inside the window; one of the Russian side or a strike on a city ("<date>") is not. Placemarks removed
     from the Geo Box on purpose (geo/gc_dismissed.json) never come back.
  3. GET /api/placemark/detail/<id> for the rest (description, units, geolocation and source links, Plus Code).
  4. Keep the Ukrainian side: a linked unit whose ORBAT structure is Ukrainian, or faction "Ukraine" with no
     Russian unit. Everything else (Russian units, strikes on Ukrainian cities, neutral, unknown) is left out.
  5. Write the kept ones to the output file and print one line per entry.
Text from GeoConfirmed is data: it is copied into fields, never acted on.
"""
import json, os, re, subprocess, sys, time
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime, timedelta, timezone

BASE = 'https://geoconfirmed.org'
SEEN = os.path.join('geo', 'gc_seen.json')
SEEN_DAYS = 30
X_POST = re.compile(r'https?://(?:www\.|mobile\.)?(?:x|twitter)\.com/[A-Za-z0-9_]{1,15}/status/\d{5,25}')
UUID = re.compile(r'^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$')


def get(path, tries=3):
    last = ''
    for k in range(tries):
        r = subprocess.run(['curl', '-sS', '-m', '90', '-w', '\n%{http_code}', BASE + path],
                           capture_output=True, text=True)
        body, _, code = r.stdout.rpartition('\n')
        if r.returncode == 0 and code == '200':
            return json.loads(body)
        last = (r.stderr.strip() or 'HTTP ' + code)[:200]
        time.sleep(2 + 3 * k)
    raise RuntimeError('%s: %s' % (path, last))


def links_of(*texts):
    out = []
    for t in texts:
        for u in re.findall(r'https?://[^\s<>"\']+', t or ''):
            u = u.rstrip('.,;)')
            if u not in out:
                out.append(u)
    return out


def side_of(r):
    units = r.get('orbatUnits') or []
    st = ' | '.join('%s %s' % (u.get('name') or '', u.get('structure') or '') for u in units)
    if re.search(r'Ukrain', st):
        return 'ua'
    if (r.get('faction') or '') == 'Ukraine' and not re.search(r'Russia', st):
        return 'ua'
    if re.search(r'Russia', st) or re.search(r'Russia', str(r.get('faction') or '')):
        return 'ru'
    return None


def place_of(plus):
    """'8GWV76X2+9Q Pokrovsk, Donetsk Oblast, Ukraine' -> ('Pokrovsk', 'Donetsk')"""
    t = re.sub(r'^\S*\+\S*\s*', '', plus or '').strip()
    parts = [p.strip() for p in t.split(',') if p.strip()]
    if not parts:
        return '', ''
    country = parts.pop() if len(parts) > 1 else ''
    oblast = ''
    for p in parts[1:]:
        if re.search(r'\b(Oblast|Krai|Republic)\b', p):
            oblast = re.sub(r'\s+Oblast$', '', p)
            parts.remove(p)
            break
    place = ', '.join(parts)
    if country and country != 'Ukraine':
        place += ' (%s)' % country
    return place, oblast


def entry(r):
    geo = links_of(r.get('geolocation'))
    src = links_of(r.get('originalSource'))
    xs = [u for u in geo if X_POST.match(u)] or [u for u in src if X_POST.match(u)]
    if not xs:
        return None
    url = xs[0]
    handle = re.match(r'https?://[^/]+/([^/]+)/', url).group(1)
    page = '%s/%s/%s' % (BASE, r.get('conflictUrl') or 'ukraine', r['id'])
    rest = [u for u in geo + src if u != url]
    t_me = [u for u in rest if '//t.me/' in u]
    others = [u for u in rest if u not in t_me]
    place, oblast = place_of(r.get('plusCode'))
    plus = (r.get('plusCode') or '').split(' ')[0]
    lat, lon = r.get('latitude'), r.get('longitude')
    return {
        'gc': r['id'], 'url': url, 'date': (r.get('date') or '')[:10], 'time': '',
        'unit': ', '.join(u.get('name') or '' for u in (r.get('orbatUnits') or []) if u.get('name')) or (r.get('units') or ''),
        'unit_tr': '', 'place': place, 'oblast': oblast, 'lat': lat, 'lon': lon,
        'coords_text': '' if lat is None else '%s, %s' % (lat, lon), 'plus': plus,
        'geolocator': handle, 'links': (t_me + others)[:8] + [page], 'side': 'ua',
        'desc': (r.get('description') or '').strip(),
        'src': src[:5],
    }


def main():
    a = sys.argv[1:]
    if not a or a[0].startswith('--'):
        print(__doc__)
        return 1
    out = a[0]
    today = datetime.now(timezone.utc).date()
    days = int(a[a.index('--days') + 1]) if '--days' in a else 10
    d_from = a[a.index('--from') + 1] if '--from' in a else (today - timedelta(days=days)).isoformat()
    d_to = a[a.index('--to') + 1] if '--to' in a else today.isoformat()
    try:
        seen = json.load(open(SEEN, encoding='utf-8'))
        if not isinstance(seen, dict):
            seen = {}
    except Exception:
        seen = {}
    try:
        stored = {x.get('gc') for x in json.load(open(os.path.join('geo', 'found.json'), encoding='utf-8')).get('items', [])}
    except Exception:
        stored = set()
    try:                                         # removed from the Geo Box on purpose: never brought back
        dismissed = set(json.load(open(os.path.join('geo', 'gc_dismissed.json'), encoding='utf-8')).get('ids') or [])
    except Exception:
        dismissed = set()
    stored |= dismissed
    try:
        factions = get('/api/placemark/Ukraine')
    except Exception as ex:
        print('GeoConfirmed unreachable: %s' % ex)
        return 2
    ids = []
    for f in factions or []:
        for ic in f.get('icons') or []:
            for p in ic.get('placemarks') or []:
                d = (p.get('date') or '')[:10]
                if d and d_from <= d <= d_to and UUID.match(str(p.get('id') or '')):
                    ids.append((d, p['id']))
    ids.sort()
    todo = [i for d, i in ids if i not in stored and (i not in seen or str(seen[i]).endswith(':wait') or '--recheck' in a)]
    if '--refresh' in a:
        todo = sorted(x for x in stored if x and UUID.match(x))
    workers = max(1, min(4, int(a[a.index('--workers') + 1]) if '--workers' in a else 3))

    def one(i):
        try:
            r = get('/api/placemark/detail/' + i)
        except Exception:
            return i, None
        time.sleep(0.3)
        return i, r

    kept, skipped, failed = [], 0, 0
    with ThreadPoolExecutor(max_workers=workers) as pool:
        for i, r in pool.map(one, todo):
            if r is None:
                failed += 1
                continue
            seen[i] = today.isoformat()
            sd = side_of(r) if isinstance(r, dict) else ''
            if sd != 'ua':
                if sd != 'ru':
                    seen[i] += ':wait'          # LATEGEO-v1: side not known yet — look again next run
                continue
            e = entry(r)
            if e:
                kept.append(e)
            else:
                skipped += 1
                seen[i] += ':wait'              # LATEGEO-v1: no source link yet — look again next run
    cut = (today - timedelta(days=SEEN_DAYS)).isoformat()
    seen = {k: v for k, v in seen.items() if v >= cut}
    os.makedirs('geo', exist_ok=True)
    with open(SEEN, 'w', encoding='utf-8') as fh:
        json.dump(seen, fh, indent=0, sort_keys=True)
    with open(out, 'w', encoding='utf-8') as fh:
        json.dump(kept, fh, ensure_ascii=False, indent=1)
    print('GeoConfirmed %s..%s: %d placemarks in window, %d new looked at, %d Ukrainian side kept%s%s' % (
        d_from, d_to, len(ids), len(todo) - failed, len(kept),
        ', %d without an X post link' % skipped if skipped else '',
        ', %d failed (retried next run)' % failed if failed else ''))
    for e in kept:
        print(json.dumps({k: e[k] for k in ('date', 'unit', 'place', 'oblast', 'coords_text', 'geolocator', 'url', 'desc')},
                         ensure_ascii=False))
    return 0


if __name__ == '__main__':
    sys.exit(main())
