#!/usr/bin/env python3
"""Keep geo/found.json — the geolocations the daily UA geolocation report found on X — for the editor's
GEOLOCATIONS FOUND box (the site reads it; the box matches each entry with the Frontlines events).

Usage (repo root):  python3 tools/geo_store.py /tmp/geo_new.json [--report-date YYYY-MM-DD]
Input: a JSON list, one object per geolocation:
  {"url": "https://x.com/<handle>/status/<id>", "date": "YYYY-MM-DD", "time": "", "unit": "", "unit_tr": "",
   "place": "", "oblast": "", "lat": 48.1 | null, "lon": 37.2 | null, "coords_text": "", "plus": "",
   "geolocator": "", "links": ["…"], "side": "ua" | "unclear"}
Only what a post says goes in: nothing is computed except a full Plus Code (e.g. 8GXJ9GQX+2Q) turned into
coordinates. An entry already stored (same post, or sharing a link) is merged; entries older than 21 days go.
Prints "geo/found.json: N new, M merged, K kept"; "refused: …" and exit 1 when the input is not usable.
"""
import json, os, re, sys
from datetime import date, datetime, timedelta, timezone

OUT = os.path.join('geo', 'found.json')
KEEP_DAYS = 21
X_POST = re.compile(r'^https?://(?:www\.|mobile\.)?(?:x|twitter)\.com/([A-Za-z0-9_]{1,15})/status/(\d{5,25})')
OLC = '23456789CFGHJMPQRVWX'


def s(v, n):
    v = '' if v is None else str(v)
    v = re.sub(r'[\x00-\x1f\x7f]+', ' ', v)
    return re.sub(r'\s+', ' ', v).strip()[:n]


def num(v):
    try:
        f = float(v)
        return f if f == f else None
    except (TypeError, ValueError):
        return None


def norm(u):
    u = (u or '').strip().lower()
    u = re.sub(r'^https?://', '', u).replace('www.', '').replace('mobile.', '').replace('twitter.com', 'x.com')
    m = re.match(r'x\.com/[^/]+/status/(\d+)', u)
    if m:
        return 'x:' + m.group(1)
    return u.split('?')[0].split('#')[0].rstrip('/')


def olc_decode(code):
    """Centre of a FULL Plus Code (8 digits, '+', 2+ digits); short codes need a town and are left alone."""
    c = (code or '').strip().upper().split(' ')[0]
    if '+' not in c or c.index('+') != 8:
        return None
    c = c.replace('+', '').rstrip('0')
    if len(c) < 10 or any(ch not in OLC for ch in c[:10]):
        return None
    lat, lon, res = -90.0, -180.0, [20.0, 1.0, 0.05, 0.0025, 0.000125]
    for i in range(5):
        lat += OLC.index(c[2 * i]) * res[i]
        lon += OLC.index(c[2 * i + 1]) * res[i]
    return round(lat + res[4] / 2, 6), round(lon + res[4] / 2, 6)


def in_theatre(lat, lon):
    return lat is not None and lon is not None and 40 <= lat <= 72 and 19 <= lon <= 75


def clean(e, rdate):
    if not isinstance(e, dict):
        return None
    m = X_POST.match(str(e.get('url') or '').strip())
    if not m:
        return None
    d = s(e.get('date'), 10)
    if not re.match(r'^\d{4}-\d{2}-\d{2}$', d):
        d = rdate
    lat, lon = num(e.get('lat')), num(e.get('lon'))
    plus = s(e.get('plus'), 40)
    from_plus = False
    if not in_theatre(lat, lon):
        lat = lon = None
        p = olc_decode(plus)
        if p and in_theatre(*p):
            lat, lon = p
            from_plus = True
    links = []
    for u in (e.get('links') or [])[:10]:
        u = s(u, 300)
        if re.match(r'^https?://\S+$', u) and norm(u) != 'x:' + m.group(2) and u not in links:
            links.append(u)
    side = s(e.get('side'), 10).lower()
    out = {
        'id': 'x' + m.group(2),
        'url': 'https://x.com/%s/status/%s' % (m.group(1), m.group(2)),
        'date': d, 'time': s(e.get('time'), 25),
        'unit': s(e.get('unit'), 120), 'unit_tr': s(e.get('unit_tr'), 120),
        'place': s(e.get('place'), 120), 'oblast': s(e.get('oblast'), 60),
        'lat': lat, 'lon': lon, 'coords_text': s(e.get('coords_text'), 60), 'plus': plus,
        'geolocator': s(e.get('geolocator'), 40).lstrip('@'), 'links': links,
        'side': side if side in ('ua', 'unclear') else 'ua', 'added': rdate,
    }
    if from_plus:
        out['fromPlus'] = True
    return out


def main():
    args = sys.argv[1:]
    if not args:
        print(__doc__)
        return 1
    rdate = datetime.now(timezone.utc).date().isoformat()
    if '--report-date' in args:
        rdate = args[args.index('--report-date') + 1]
    try:
        new = json.load(open(args[0], encoding='utf-8'))
    except Exception as ex:
        print('refused: input is not readable JSON (%s)' % ex)
        return 1
    if not isinstance(new, list):
        print('refused: input must be a JSON list')
        return 1
    try:
        old = json.load(open(OUT, encoding='utf-8')).get('items', [])
    except Exception:
        old = []
    items = [x for x in old if isinstance(x, dict) and x.get('id')]
    added = merged = bad = 0
    for e in new:
        c = clean(e, rdate)
        if not c:
            bad += 1
            continue
        keys = {norm(c['url'])} | {norm(u) for u in c['links']}
        hit = next((x for x in items if x['id'] == c['id']
                    or keys & ({norm(x['url'])} | {norm(u) for u in x.get('links', [])})), None)
        if hit:
            for u in [c['url']] + c['links']:
                if norm(u) != norm(hit['url']) and u not in hit.setdefault('links', []):
                    hit['links'].append(u)
            for k in ('unit', 'unit_tr', 'place', 'oblast', 'coords_text', 'plus', 'geolocator', 'time'):
                if not hit.get(k) and c.get(k):
                    hit[k] = c[k]
            if hit.get('lat') is None and c.get('lat') is not None:
                hit['lat'], hit['lon'] = c['lat'], c['lon']
            merged += 1
        else:
            items.append(c)
            added += 1
    cut = (date.fromisoformat(rdate) - timedelta(days=KEEP_DAYS)).isoformat()
    items = [x for x in items if (x.get('date') or '') >= cut]
    items.sort(key=lambda x: (x.get('date') or '', x.get('time') or '', x['id']), reverse=True)
    os.makedirs(os.path.dirname(OUT), exist_ok=True)
    with open(OUT, 'w', encoding='utf-8') as f:
        json.dump({'updated': datetime.now(timezone.utc).strftime('%Y-%m-%dT%H:%M:%SZ'), 'items': items},
                  f, ensure_ascii=False, indent=1)
    print('geo/found.json: %d new, %d merged, %d kept%s' % (added, merged, len(items),
          (' (%d entries skipped: no X post link)' % bad) if bad else ''))
    return 0


if __name__ == '__main__':
    sys.exit(main())
