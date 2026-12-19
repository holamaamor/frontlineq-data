#!/usr/bin/env python3
"""EVSYNC-v1: one event, one record — the same rules as the site's editor (index.html, flEvDedupe).

  • same _add + same main source → one event: the first copy stays; location, its source and photos, extra locations,
    an empty unit / sector / media and extra sources are filled in from the other copy;
  • same main source + title + date: one copy without a location, or the same location and unit → one event
    (different locations of the same post are separate points and both stay);
  • an AUTO record (_auto) whose main source and date match a hand-made record is dropped;
  • records listed in data.json "removed" ({t: title, d: date, s: source key}) are dropped.

Usage: python3 tools/ev_dedupe.py data.json [--remove removals.json] [--dry]
  removals.json: a list of {"t": title, "d": date, "s": source key} — added to data.json "removed" (every device then
  drops them too) and removed from the events.
"""
import argparse, json, re, sys

YT = re.compile(r'(?:youtube\.com/(?:watch\?(?:[^#]*&)?v=|shorts/|live/|embed/)|youtu\.be/)([\w-]{6,})', re.I)


def src_key(u):
    raw = str(u if u is not None else '').strip()
    if not raw:
        return ''
    m = YT.search(raw)
    if m:
        return 'yt:' + m.group(1)
    s = raw.lower()
    s = re.sub(r'^https?://', '', s)
    s = re.sub(r'^(?:www\.|mobile\.)', '', s)
    s = re.sub(r'^twitter\.com', 'x.com', s)
    s = s.split('#')[0]
    m = re.match(r't\.me/(?:s/)?([a-z0-9_]+)/(\d+)', s)
    if m:
        return 'tg:%s/%s' % m.groups()
    m = re.match(r'x\.com/[^/]+/status/(\d+)', s)
    if m:
        return 'x:' + m.group(1)
    return re.sub(r'/+$', '', s.split('?')[0])


def has_geo(r):
    g = r.get('geo')
    return isinstance(g, list) and len(g) >= 2 and g[0] is not None and g[1] is not None


def geo_str(r):
    return '%.5f,%.5f' % (float(r['geo'][0]), float(r['geo'][1])) if has_geo(r) else ''


def blank(v):
    if v is None or v == '' or (isinstance(v, list) and not v):
        return True
    return isinstance(v, str) and re.fullmatch(r'[\s—–-]*', v) is not None


def merge(keep, dup):
    if not has_geo(keep) and has_geo(dup):
        keep['geo'] = list(dup['geo'])
        if blank(keep.get('geoSrc')) and not blank(dup.get('geoSrc')):
            keep['geoSrc'] = dup['geoSrc']
        if blank(keep.get('geoMedia')) and not blank(dup.get('geoMedia')):
            keep['geoMedia'] = dup['geoMedia']
    for k in ('geoMore', 'unit', 'media'):
        if blank(keep.get(k)) and not blank(dup.get(k)):
            keep[k] = dup[k]
    if blank(keep.get('sector')) and not blank(dup.get('sector')) and (blank(keep.get('front')) or keep.get('front') == dup.get('front')):
        keep['sector'] = dup['sector']
        if not blank(dup.get('front')):
            keep['front'] = dup['front']
    ex = list(keep.get('extraSrc') or []) if isinstance(keep.get('extraSrc'), list) else []
    have = {src_key(keep.get('mainSrc')), src_key(keep.get('geoSrc'))} | {src_key(u) for u in ex}
    for u in dup.get('extraSrc') or [] if isinstance(dup.get('extraSrc'), list) else []:
        k = src_key(u)
        if k and k not in have:
            have.add(k)
            ex.append(u)
    if len(ex) != (len(keep['extraSrc']) if isinstance(keep.get('extraSrc'), list) else 0):
        keep['extraSrc'] = ex


def dedupe(events, gone):
    tomb = {(g.get('t'), g.get('d'), g.get('s')) for g in gone if isinstance(g, dict)}
    by_id, by_td, out, log = {}, {}, [], []
    for i, r in enumerate(events):
        if not isinstance(r, dict):
            out.append(r)
            continue
        src = src_key(r.get('mainSrc'))
        if tomb and (str(r.get('title') or ''), str(r.get('date') or ''), src) in tomb:
            log.append(('removed', i, r))
            continue
        if src:
            ik = '%s|%s' % (r['_add'], src) if r.get('_add') else ''
            k = by_id.get(ik) if ik else None
            if k is None:
                tk = '%s|%s|%s' % (src, str(r.get('title') or '').strip(), r.get('date') or '')
                c = by_td.get(tk)
                if c is not None and (has_geo(c) != has_geo(r) or (geo_str(c) == geo_str(r) and str(c.get('unit') or '') == str(r.get('unit') or ''))):
                    k = c
                elif c is None:
                    by_td[tk] = r
            if k is not None:
                merge(k, r)
                log.append(('merged', i, r))
                continue
            if ik:
                by_id[ik] = r
        out.append(r)
    hand = set()
    for r in out:
        if isinstance(r, dict) and not r.get('_auto'):
            s = src_key(r.get('mainSrc'))
            if s:
                hand.add('%s|%s' % (s, r.get('date')))
    fin = []
    for r in out:
        if isinstance(r, dict) and r.get('_auto'):
            s = src_key(r.get('mainSrc'))
            if s and '%s|%s' % (s, r.get('date')) in hand:
                log.append(('auto-copy', events.index(r), r))
                continue
        fin.append(r)
    return fin, log


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('data')
    ap.add_argument('--remove')
    ap.add_argument('--dry', action='store_true')
    a = ap.parse_args()
    raw = open(a.data, encoding='utf-8').read()
    d = json.loads(raw)
    gone = [g for g in (d.get('removed') or []) if isinstance(g, dict)]
    if a.remove:
        seen = {(g['t'], g['d'], g['s']) for g in gone}
        for g in json.load(open(a.remove, encoding='utf-8')):
            assert isinstance(g.get('t'), str) and isinstance(g.get('d'), str) and isinstance(g.get('s'), str)
            if (g['t'], g['d'], g['s']) not in seen:
                seen.add((g['t'], g['d'], g['s']))
                gone.append({'t': g['t'], 'd': g['d'], 's': g['s']})
    ev, log = dedupe(d.get('events') or [], gone)
    for what, i, r in log:
        print('%-9s #%d %s | %s' % (what, i, r.get('date'), str(r.get('title'))[:70]))
    print('events: %d -> %d (%d merged/removed)' % (len(d.get('events') or []), len(ev), len(log)))
    if a.dry:
        return 0
    out = {}
    for k, v in d.items():
        if k == 'events':
            if gone:
                out['removed'] = gone
            out['events'] = ev
        elif k != 'removed':
            out[k] = v
    if 'events' not in out:
        out['events'] = ev
    open(a.data, 'w', encoding='utf-8').write(json.dumps(out, ensure_ascii=False, separators=(',', ':')))
    return 0


if __name__ == '__main__':
    sys.exit(main())
