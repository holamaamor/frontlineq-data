import json, re, os, urllib.parse, subprocess, collections, datetime
from concurrent.futures import ThreadPoolExecutor
DR = '/home/claude/frontlineq-data/'
RAW = 'https://raw.githubusercontent.com/holamaamor/frontlineq-data/main/'
REL = 'https://github.com/holamaamor/frontlineq-data/releases/download/'
P = 'https://frontlines-media.hayuriag.workers.dev/p?u='
S = {(r['ch'], r['id']): r for r in json.load(open('/tmp/fire/tgscan.json'))}
R = json.load(open('/tmp/fire/new_records.json'))
use = collections.Counter()
TG = re.compile(r'https?://(?:www\.)?t\.me/(?:s/)?([A-Za-z0-9_]+)/(\d+)')
for r in R:
    for u in r['sources']:
        m = TG.match(u)
        if m: use[(m.group(1), m.group(2))] += 1
def near(a, b):
    try: return abs((datetime.date.fromisoformat(a[:10]) - datetime.date.fromisoformat(b[:10])).days) <= 2
    except Exception: return True
jobs = []   # (url, dest)
for r in R:
    vids, photos = [], []
    for u in r['sources']:
        m = TG.match(u)
        if not m: continue
        k = (m.group(1), m.group(2)); s = S.get(k)
        if not s or use[k] >= 4 or not near(s['date'], r['date']): continue
        ch = k[0].lower()
        for slot in range(1, s['nvid'] + 1):
            if len(vids) >= 2: break
            cover = 'media/tg/link-%s-%s-cover-%d.jpg' % (ch, k[1], slot)
            if slot <= len(s['vthumbs']) and not os.path.exists(DR + cover): jobs.append((s['vthumbs'][slot - 1], DR + cover))
            vids.append(REL + 'tgv-%s/link-%s-%s-%d.mp4' % (r['date'][:7], ch, k[1], slot)
                        + ('#flvposter=' + urllib.parse.quote(RAW + cover, safe='') if slot <= len(s['vthumbs']) else ''))
        for n, ph in enumerate(s['photos'], 1):
            if len(photos) >= 3: break
            f = 'amb/media/%s_%s_%d.jpg' % (k[0], k[1], n)
            if not os.path.exists(DR + f): jobs.append((ph, DR + f))
            photos.append(RAW + f)
    r['media'] = photos
    if vids: r['_wantMedia'] = vids
def dl(j):
    url, dest = j
    subprocess.run(['curl', '-s', '-m', '60', '-H', 'Origin: https://frontlines.hayuriag.workers.dev', '-o', dest, P + urllib.parse.quote(url, safe='')])
    ok = os.path.exists(dest) and os.path.getsize(dest) > 2000 and open(dest, 'rb').read(3) == b'\xff\xd8\xff'
    if not ok and os.path.exists(dest): os.remove(dest)
    return ok
with ThreadPoolExecutor(6) as ex: res = list(ex.map(dl, jobs))
bad = {d for (u, d), ok in zip(jobs, res) if not ok}
for r in R:   # drop photos that failed to download; keep covers optional
    r['media'] = [m for m in r['media'] if DR + m[len(RAW):] not in bad]
    if '_wantMedia' in r:
        r['_wantMedia'] = [v if '#flvposter=' not in v or DR + urllib.parse.unquote(v.split('#flvposter=')[1])[len(RAW):] not in bad else v.split('#')[0] for v in r['_wantMedia']]
json.dump(R, open('/tmp/fire/new_records.json', 'w'), ensure_ascii=False, indent=1)
print('downloads', len(jobs), 'ok', sum(res), 'failed', len(bad))
print('records with photos', sum(1 for r in R if r['media']), 'photos', sum(len(r['media']) for r in R), '| records with videos queued', sum(1 for r in R if r.get('_wantMedia')), 'videos', sum(len(r.get('_wantMedia', [])) for r in R))
