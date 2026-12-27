import json, re, os, html, urllib.parse, subprocess, time
from concurrent.futures import ThreadPoolExecutor
P = 'https://frontlines-media.hayuriag.workers.dev/p?u='
def get(url, out=None):
    cmd = ['curl', '-s', '-m', '40', '-H', 'Origin: https://frontlines.hayuriag.workers.dev', P + urllib.parse.quote(url, safe='')]
    if out: cmd += ['-o', out]
    r = subprocess.run(cmd, capture_output=not out)
    return r.stdout.decode('utf-8', 'replace') if not out else os.path.exists(out) and os.path.getsize(out) > 0
recs = json.load(open('/tmp/fire/new_records.json'))
posts = []
for r in recs:
    for u in r['sources']:
        m = re.match(r'https?://(?:www\.)?t\.me/(?:s/)?([A-Za-z0-9_]+)/(\d+)', u)
        if m and (m.group(1), m.group(2)) not in posts: posts.append((m.group(1), m.group(2)))
print('posts', len(posts))
def scan(p):
    ch, mid = p
    f = '/tmp/fire/tg/%s_%s.html' % (ch, mid)
    if not os.path.exists(f) or os.path.getsize(f) < 500:
        s = get('https://t.me/%s/%s?embed=1&mode=tme' % (ch, mid))
        open(f, 'w').write(s)
    s = open(f).read()
    vids = re.findall(r'tgme_widget_message_video_thumb"\s+style="background-image:url\(\'([^\']+)\'\)', s)
    big = len(re.findall(r'message_video_too_big|Media is too big', s))
    nvid = len(re.findall(r'class="tgme_widget_message_video_player', s))
    photos = re.findall(r'tgme_widget_message_photo_wrap[^"]*"[^>]*style="[^"]*background-image:url\(\'([^\']+)\'\)', s)
    text = re.search(r'<div class="tgme_widget_message_text[^"]*"[^>]*>(.*?)</div>', s, re.S)
    date = re.search(r'<time[^>]*datetime="([^"]+)"', s)
    return {'ch': ch, 'id': mid, 'nvid': nvid, 'vthumbs': vids, 'big': big, 'photos': photos,
            'text': html.unescape(re.sub(r'<[^>]+>', ' ', text.group(1)))[:300] if text else '', 'date': date.group(1) if date else '',
            'ok': 'tgme_widget_message' in s, 'len': len(s)}
with ThreadPoolExecutor(4) as ex: res = list(ex.map(scan, posts))
json.dump(res, open('/tmp/fire/tgscan.json', 'w'), ensure_ascii=False)
import collections
print('ok', sum(r['ok'] for r in res), 'with video', sum(1 for r in res if r['nvid']), 'videos', sum(r['nvid'] for r in res), 'with photos', sum(1 for r in res if r['photos']), 'photos', sum(len(r['photos']) for r in res))
print([ (r['ch'], r['id'], r['len']) for r in res if not r['ok']][:10])
