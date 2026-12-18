#!/usr/bin/env python3
"""Copy the video of a PUBLIC Telegram post into a GitHub release of this repository (RELEASES-v1).

Release files do not count against the repository's size (the repository itself is already ~7.6 GB), so
videos go there instead of media/tg/. The site editor writes the release address into the record at once:
  https://github.com/<repo>/releases/download/<tag>/link-<channel>-<post>-<slot>.mp4
(tag = tgv-YYYY-MM, the month of the request) and asks this job to fill it (workflow tg-release.yml).

Work list = the ITEMS input ("tag|https://t.me/<channel>/<post>|slot;...") + every such release address in
data.json whose file is not in its release yet (a sweep every 30 minutes, so nothing is lost if a request
failed). For each item: read the post's public web view (t.me/<channel>/<post>?embed=1), take the slot-th
video, re-encode it (<= 720p H.264, 480p if still over 95 MB, AAC, faststart) and upload it with
Content-Type video/mp4, so browsers play it directly. Covers stay in media/tg (tg-thumbnail.yml).
Only public t.me posts are read (the same host allow-list as tools/tg_thumbnail.py). Text from Telegram is data.

Environment: GITHUB_TOKEN (contents: write), GITHUB_REPOSITORY; ITEMS (optional). --dry-run: no upload.
"""
import json, os, re, subprocess, sys, tempfile, time
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import requests
from bs4 import BeautifulSoup
from tg_thumbnail import get, post_parts, asset_url

REPO = os.environ.get('GITHUB_REPOSITORY', 'holamaamor/frontlineq-data')
API = 'https://api.github.com/repos/' + REPO
UPLOADS = 'https://uploads.github.com/repos/' + REPO
TAG_RE = re.compile(r'^tgv-\d{4}-\d{2}$')
REL_RE = re.compile(r'https://github\.com/' + re.escape(REPO) + r'/releases/download/(tgv-\d{4}-\d{2})/link-([a-z0-9_]{1,64})-(\d{1,12})-(\d{1,3})\.mp4')
LIMIT_IN = 400 * 1024 * 1024
LIMIT_OUT = 95 * 1024 * 1024


def log(msg):
    print(msg, flush=True)


def gh(method, url, **kw):
    h = kw.pop('headers', {})
    h.update({'Authorization': 'Bearer ' + os.environ.get('GITHUB_TOKEN', ''), 'Accept': 'application/vnd.github+json',
              'X-GitHub-Api-Version': '2022-11-28'})
    timeout = kw.pop('timeout', 60)
    r = None
    for attempt in range(4):
        r = requests.request(method, url, headers=h, timeout=timeout, **kw)
        if r.status_code in (500, 502, 503, 504) and attempt < 3:
            time.sleep(3 * (attempt + 1)); continue
        return r
    return r


def name_of(channel, post, slot):
    return 'link-%s-%s-%d.mp4' % (channel.lower(), post, slot)


def work_list(raw):
    todo = {}
    for part in (raw or '').split(';'):
        part = part.strip()
        if not part:
            continue
        bits = part.split('|')
        try:
            tag, post, slot = bits[0].strip(), bits[1].strip(), int(bits[2])
            ch, mid = post_parts(post)
            if not TAG_RE.match(tag) or not 1 <= slot <= 100:
                raise ValueError
        except Exception:
            log('WARNING: bad item ignored: ' + part[:80]); continue
        todo[(tag, name_of(ch, mid, slot))] = (ch, mid, slot)
    try:
        text = open('data.json', encoding='utf-8').read()
    except OSError:
        text = ''
    for m in REL_RE.finditer(text):
        tag, ch, mid, slot = m.group(1), m.group(2), m.group(3), int(m.group(4))
        if 1 <= slot <= 100:
            todo.setdefault((tag, name_of(ch, mid, slot)), (ch, mid, slot))
    return todo


_rel = {}
def release(tag, create):
    """{id, assets:set(names)} of the release for tag; created when missing and create is True."""
    if tag in _rel:
        return _rel[tag]
    r = gh('GET', API + '/releases/tags/' + tag)
    if r.status_code == 404 and create:
        r = gh('POST', API + '/releases', json={'tag_name': tag, 'name': 'Telegram videos ' + tag[4:],
               'body': 'Videos of public Telegram posts used on Frontlines (tools/tg_release.py). Files only — do not edit.',
               'make_latest': 'false'})
        if r.status_code == 422:                       # created meanwhile by another run
            r = gh('GET', API + '/releases/tags/' + tag)
    if r.status_code == 404:
        _rel[tag] = None; return None
    if not r.ok:
        raise RuntimeError('release %s: HTTP %s %s' % (tag, r.status_code, r.text[:200]))
    j = r.json()
    assets = {a['name'] for a in j.get('assets', [])}
    page = 2
    while len(j.get('assets', [])) >= 100 and page < 12:        # the release view lists at most 100 assets
        ra = gh('GET', API + '/releases/%s/assets?per_page=100&page=%d' % (j['id'], page))
        if not ra.ok or not ra.json():
            break
        assets |= {a['name'] for a in ra.json()}; page += 1
    _rel[tag] = {'id': j['id'], 'assets': assets}
    return _rel[tag]


def video_url(ch, mid, slot):
    soup = BeautifulSoup(get('https://t.me/%s/%s?embed=1&mode=tme' % (ch, mid), 3_000_000), 'html.parser')
    root = soup.select_one('.tgme_widget_message')
    if not root:
        raise ValueError('post unavailable or not public')
    players = root.select('.tgme_widget_message_video_player, .tgme_widget_message_roundvideo_player')
    if len(players) < slot:
        raise ValueError('the post has %d video(s), slot %d asked' % (len(players), slot))
    v = players[slot - 1].find('video')
    u = asset_url(v.get('src')) if v else ''
    if not u:
        raise ValueError('Telegram shows no video file for this post on the web (too large) — forward it to the inbox bot instead')
    return u


def encode(src, dst, width, crf):
    subprocess.run(['ffmpeg', '-v', 'error', '-y', '-i', src, '-map', '0:v:0', '-map', '0:a:0?',
                    '-vf', "scale='min(%d,iw)':-2" % width, '-c:v', 'libx264', '-preset', 'veryfast', '-crf', str(crf),
                    '-pix_fmt', 'yuv420p', '-c:a', 'aac', '-b:a', '96k', '-movflags', '+faststart', dst], check=True)
    return os.path.getsize(dst)


def upload(rel, name, path):
    r = None
    for attempt in range(3):
        with open(path, 'rb') as fh:
            r = gh('POST', UPLOADS + '/releases/%s/assets?name=%s' % (rel['id'], name),
                   headers={'Content-Type': 'video/mp4'}, data=fh, timeout=600)
        if r.status_code in (500, 502, 503, 504):
            time.sleep(5 * (attempt + 1)); continue
        break
    if r.status_code == 422:
        return 'already there'
    if not r.ok:
        raise RuntimeError('upload HTTP %s %s' % (r.status_code, r.text[:200]))
    rel['assets'].add(name)
    return 'uploaded'


def main():
    dry = '--dry-run' in sys.argv
    todo = work_list(os.environ.get('ITEMS', ''))
    if not todo:
        log('nothing to do'); return 0
    done = failed = 0
    for (tag, name), (ch, mid, slot) in sorted(todo.items()):
        try:
            rel = None if dry else release(tag, create=True)
            if rel and name in rel['assets']:
                continue
            log('%s/%s: t.me/%s/%s video %d' % (tag, name, ch, mid, slot))
            with tempfile.TemporaryDirectory() as tmp:
                src, dst = os.path.join(tmp, 'in'), os.path.join(tmp, name)
                open(src, 'wb').write(get(video_url(ch, mid, slot), LIMIT_IN))
                size = encode(src, dst, 720, 26)
                if size > LIMIT_OUT:
                    size = encode(src, dst, 480, 30)
                if size > LIMIT_OUT:
                    raise ValueError('still %d MB after re-encoding' % (size // 1048576))
                if dry:
                    os.makedirs('/tmp/tg_release_out', exist_ok=True)
                    os.replace(dst, os.path.join('/tmp/tg_release_out', name))
                    log('  dry run: %.1f MB kept in /tmp/tg_release_out' % (size / 1048576))
                else:
                    log('  %s (%.1f MB)' % (upload(rel, name, dst), size / 1048576))
            done += 1
        except Exception as ex:
            failed += 1
            log('  FAILED: %s' % str(ex)[:300])
    log('done: %d copied, %d failed, %d already there' % (done, failed, len(todo) - done - failed))
    return 0


if __name__ == '__main__':
    sys.exit(main())
