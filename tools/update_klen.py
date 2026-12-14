"""Klen front-line map for the site's Frontlines map (klen/zones.json).

Source: KLEN public map "@Delibertate" (https://klen.website/map/delibertate), read through its public
read-only API (/api/public/slug/delibertate). Only the control-zone layer ("Зони контролю") is kept:
occupied / liberated / uncertain areas and RDK raid zones, as GeoJSON with the map's own colours.
Writes klen/zones.json only when the map changed; prints a one-line result.
"""
import json, os, sys, urllib.request

SLUG = 'delibertate'
URL = 'https://klen.website/api/public/slug/' + SLUG
OUT = 'klen/zones.json'
ZONE_LAYER = 'Зони контролю'
STATUS = {'Окуповано': 'occupied', 'Звільнено': 'liberated', 'Невизначено': 'uncertain',
          'Максимальна зона проникнення рейдів РДК': 'raid'}
LABEL = {'occupied': 'Occupied', 'liberated': 'Liberated', 'uncertain': 'Uncertain', 'raid': 'RDK raid zone (maximum reach)'}


def rnd(c):
    if isinstance(c[0], (int, float)):
        return [round(c[0], 5), round(c[1], 5)]
    return [rnd(x) for x in c]


def main():
    req = urllib.request.Request(URL, headers={'User-Agent': 'frontlineq-data (Frontlines OSINT site)', 'Accept': 'application/json'})
    with urllib.request.urlopen(req, timeout=60) as r:
        data = json.load(r)
    m = data.get('map') or {}
    md = m.get('map_data') or {}
    layers = {l.get('id'): l.get('name') for l in md.get('layers') or []}
    feats = []
    for o in md.get('objects') or []:
        if layers.get(o.get('layerId')) != ZONE_LAYER:
            continue
        g = o.get('geometry') or {}
        if g.get('type') not in ('Polygon', 'MultiPolygon') or not g.get('coordinates'):
            continue
        st = STATUS.get((o.get('name') or '').strip(), 'other')
        sty = o.get('style') or {}
        feats.append({'type': 'Feature',
                      'properties': {'s': st, 'label': LABEL.get(st, o.get('name') or ''),
                                     'fill': sty.get('fillColor') or '#888', 'op': round(float(sty.get('fillOpacity') or 0.3), 2),
                                     'line': sty.get('lineColor') or sty.get('fillColor') or '#888'},
                      'geometry': {'type': g['type'], 'coordinates': rnd(g['coordinates'])}})
    if not feats:
        print('error: no control zones in the KLEN map - nothing written')
        sys.exit(1)
    out = {'type': 'FeatureCollection', 'source': 'KLEN — @Delibertate', 'url': 'https://klen.website/map/' + SLUG,
           'updated': m.get('updated_at'), 'features': feats}
    old = None
    if os.path.exists(OUT):
        try:
            old = json.load(open(OUT, encoding='utf-8'))
        except Exception:
            old = None
    if old and old.get('features') == feats:
        print('unchanged (map updated %s, %d zones)' % (m.get('updated_at'), len(feats)))
        return
    os.makedirs(os.path.dirname(OUT), exist_ok=True)
    with open(OUT, 'w', encoding='utf-8') as f:
        json.dump(out, f, ensure_ascii=False, separators=(',', ':'))
    print('updated: %d zones, map updated %s, %.0f KB' % (len(feats), m.get('updated_at'), os.path.getsize(OUT) / 1024))


main()
