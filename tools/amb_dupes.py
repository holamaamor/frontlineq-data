#!/usr/bin/env python3
"""Find the same picture or video attached twice to one Ambargo record.

Usage (repo root):  python3 tools/amb_dupes.py [--ext] [--sheet out.jpg]
  reads data.json (ambargo) + ambargo.json (overlay media), fingerprints each record's media and lists
  the pairs that look the same: byte-identical files, re-encodes / reposts with another channel's
  watermark (three frames at 20/50/80 % match, same length), and photos that are a still of a video
  in the same record. --ext also downloads non-repo media (X/Twitter, catbox, data: URIs) to compare.
  --sheet writes a contact sheet of the found pairs: look at it before dropping anything.
Fix: remove the later copy from the record's media (the still photo when it copies a video) in data.json,
and add it to that record's fix.dropMedia in ambargo.json so editor devices holding their own copy drop it too.
Needs ffmpeg/ffprobe and Pillow. Telegram embeds (t.me links) are skipped: a poster alone proves nothing.
"""
import base64, hashlib, io, json, os, re, subprocess, sys, tempfile, urllib.request
from PIL import Image, ImageDraw

RAW = re.compile(r'frontlineq-data/main/([^?#]+)$')
CACHE = os.path.join(tempfile.gettempdir(), 'amb_dupes')

def ham(a, b): return bin(a ^ b).count('1')

def dhash(im):
    g = im.convert('L').resize((9, 8), Image.LANCZOS); px = g.tobytes()
    return sum(1 << i for i in range(64) if px[(i // 8) * 9 + i % 8] > px[(i // 8) * 9 + i % 8 + 1])

def frame(p, t, w=64):
    r = subprocess.run(['ffmpeg', '-v', 'error', '-ss', '%.2f' % t, '-i', p, '-frames:v', '1', '-vf', 'scale=%d:-2' % w,
                        '-f', 'image2pipe', '-vcodec', 'png', '-'], capture_output=True)
    try: return Image.open(io.BytesIO(r.stdout)).convert('RGB')
    except Exception: return None

def duration(p):
    r = subprocess.run(['ffprobe', '-v', 'error', '-show_entries', 'format=duration', '-of', 'csv=p=0', p], capture_output=True, text=True)
    try: return float(r.stdout.strip())
    except ValueError: return 0.0

def fetch(u):
    os.makedirs(CACHE, exist_ok=True)
    vid = bool(re.search(r'\.mp4|video\.twimg|^data:video', u, re.I))
    p = os.path.join(CACHE, hashlib.md5(u.encode()).hexdigest()[:16] + ('.mp4' if vid else '.jpg'))
    if os.path.exists(p): return p
    try:
        if u.startswith('data:'): data = base64.b64decode(u.split(',', 1)[1])
        else: data = urllib.request.urlopen(urllib.request.Request(u, headers={'User-Agent': 'Mozilla/5.0'}), timeout=90).read()
        open(p, 'wb').write(data); return p
    except Exception as e:
        print('  ! not readable', u[:90], str(e)[:60], file=sys.stderr); return None

FP = {}
def fingerprint(p):
    if p in FP: return FP[p]
    md = hashlib.md5(open(p, 'rb').read()).hexdigest()
    if not p.lower().endswith('.mp4'):
        try: FP[p] = {'k': 'img', 'h': dhash(Image.open(p)), 'md': md}
        except Exception: FP[p] = None
        return FP[p]
    d = duration(p) or 1.0
    f3 = [frame(p, d * f) for f in (0.2, 0.5, 0.8)]
    f7 = [frame(p, t) for t in (0, 0.5, d * 0.1, d * 0.25, d * 0.5, d * 0.75, max(d - 0.5, 0))]
    FP[p] = {'k': 'vid', 'd': d, 'md': md, 'f3': [dhash(x) if x else None for x in f3], 'f7': [dhash(x) for x in f7 if x]}
    return FP[p]

def same(a, b):
    """'ident' | 'img' | 'vid' | 'still' when the two look the same, else None."""
    if a['md'] == b['md']: return 'ident'
    if a['k'] == 'img' and b['k'] == 'img': return 'img' if ham(a['h'], b['h']) <= 8 else None
    if a['k'] == 'vid' and b['k'] == 'vid':
        if abs(a['d'] - b['d']) > 1.6: return None
        ds = sorted(ham(x, y) for x, y in zip(a['f3'], b['f3']) if x is not None and y is not None)
        return 'vid' if ds and (ds[-1] <= 10 or (ds[1] <= 10 and sum(ds) / len(ds) <= 12)) else None
    im, v = (a, b) if a['k'] == 'img' else (b, a)
    return 'still' if min([ham(im['h'], f) for f in v['f7']] or [99]) <= 8 else None

def main():
    ext = '--ext' in sys.argv
    sheet = sys.argv[sys.argv.index('--sheet') + 1] if '--sheet' in sys.argv else None
    amb = json.load(open('data.json', encoding='utf-8'))['ambargo']
    over = {}
    if os.path.exists('ambargo.json'):
        for r in json.load(open('ambargo.json', encoding='utf-8')).get('records', []):
            over.setdefault((r.get('name') or '') + '|' + (r.get('date') or ''), r)
    found = []
    for i, e in enumerate(amb):
        media = list(e.get('media') or [])
        r = over.get((e.get('name') or '') + '|' + (e.get('date') or ''))
        if r:
            drop = set((r.get('fix') or {}).get('dropMedia') or [])
            media = [u for u in media if u not in drop] + [u for u in (r.get('media') or []) if u not in media and u not in drop]
        if len(media) < 2: continue
        items = []
        for u in media:
            u = str(u)
            if 't.me/' in u: continue
            m = RAW.search(u)
            p = m.group(1) if m and os.path.exists(m.group(1)) else (fetch(u) if ext and not m else None)
            if p:
                f = fingerprint(p)
                if f: items.append((u, p, f))
        gone = set()
        for a in range(len(items)):
            for b in range(a + 1, len(items)):
                if a in gone or b in gone: continue
                k = same(items[a][2], items[b][2])
                if not k: continue
                later = a if (k == 'still' and items[a][2]['k'] == 'img') else b
                gone.add(later)
                found.append((i, e.get('date'), e.get('name'), k, items[a if later == b else b], items[later]))
    for i, date, name, k, keep, drop in found:
        print('%4d %s %-48s %-5s keep %s  drop %s' % (i, date, (name or '')[:48], k, keep[0].split('/')[-1][:40], drop[0].split('/')[-1][:40]))
    print('%d duplicate(s) in %d record(s)' % (len(found), len({x[0] for x in found})))
    if sheet and found:
        W, H = 150, 100
        img = Image.new('RGB', (W * 6 + 40, (H + 16) * len(found)), (30, 30, 30)); dr = ImageDraw.Draw(img)
        for j, (i, date, name, k, keep, drop) in enumerate(found):
            y = j * (H + 16); dr.text((4, y + 2), '%d %s %s | %s' % (i, k, keep[0].split('/')[-1][:40], drop[0].split('/')[-1][:40]), fill=(255, 255, 0))
            for col, (_, p, f) in ((0, keep), (W * 3 + 40, drop)):
                shots = [Image.open(p).convert('RGB')] if f['k'] == 'img' else [frame(p, f['d'] * t, W) for t in (0.2, 0.5, 0.8)]
                for n, s in enumerate(x for x in shots if x):
                    s.thumbnail((W, H)); img.paste(s, (col + n * W, y + 14))
        img.save(sheet, quality=80); print('contact sheet:', sheet)
    return 1 if found else 0

if __name__ == '__main__':
    sys.exit(main())
