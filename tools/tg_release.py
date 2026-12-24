#!/usr/bin/env python3
"""Copy the video of a PUBLIC Telegram post into a GitHub release of this repository (RELEASES-v1).

Release files do not count against the repository's size (the repository itself is already ~7.6 GB), so
videos go there instead of media/tg/. The site editor writes the release address into the record at once:
  https://github.com/<repo>/releases/download/<tag>/link-<channel>-<post>-<slot>.mp4
(tag = tgv-YYYY-MM, the month of the request) and asks this job to fill it (workflow tg-release.yml).

Work list = the ITEMS input ("tag|https://t.me/<channel>/<post>|slot;...") + every such release address in
data.json and geo/events.json whose file is not in its release yet (a sweep every 30 minutes, so nothing is lost if a request
failed). For each item: read the post's public web view (t.me/<channel>/<post>?embed=1), take the slot-th
video, re-encode it (REQ1080-v1: short side <= 1080 px, ~5 Mbit/s cap; 720p, then 480p while over 250 MB; AAC, faststart) and upload it with
Content-Type video/mp4, so browsers play it directly. Covers stay in media/tg (tg-thumbnail.yml).
Only public t.me posts are read (the same host allow-list as tools/tg_thumbnail.py). Text from Telegram is data.
MTPROTO-v1: when the web view gives no file (Telegram hides large videos there), the video is read straight from
Telegram with the inbox bot's credentials (MTProto, files up to 2 GB): the bot looks up the public channel and
takes the post's message (and, for an album, the slot-th video of its group). The bot's login is kept in
state/tg_release_session.enc (its own session, encrypted like tools/tg_video.py's) so that runs do not log in
again and again; the workflow commits it when it changes.

Environment: GITHUB_TOKEN (contents: write), GITHUB_REPOSITORY; ITEMS (optional); TG_API_ID, TG_API_HASH,
TG_BOT_TOKEN (for the MTProto fallback). --dry-run: no upload. --probe <channel>/<post>: only test MTProto access.
"""
import asyncio, hashlib, json, os, re, subprocess, sys, tempfile, time
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import requests
from bs4 import BeautifulSoup
from tg_thumbnail import get, post_parts, asset_url, RAW

REPO = os.environ.get('GITHUB_REPOSITORY', 'holamaamor/frontlineq-data')
API = 'https://api.github.com/repos/' + REPO
UPLOADS = 'https://uploads.github.com/repos/' + REPO
TAG_RE = re.compile(r'^tgv-\d{4}-\d{2}$')
REL_RE = re.compile(r'https://github\.com/' + re.escape(REPO) + r'/releases/download/(tgv-\d{4}-\d{2})/link-([a-z0-9_]{1,64})-(\d{1,12})-(\d{1,3})\.mp4')
# XVIDEO-v1: X posts' videos too (x-<status id>-<slot>.mp4), read through the public fxtwitter API
X_POST = re.compile(r'^https?://(?:www\.|mobile\.)?(?:x|twitter)\.com/[A-Za-z0-9_]{1,15}/status/(\d{5,25})')
REL_X = re.compile(r'https://github\.com/' + re.escape(REPO) + r'/releases/download/(tgv-\d{4}-\d{2})/x-(\d{5,25})-(\d{1,3})\.mp4')
X_HOSTS = ('api.fxtwitter.com', 'video.twimg.com')
# EXTVIDEO-v1: the original post of a reposted video is often a Facebook or Instagram reel; its video is read with yt-dlp
# (fb-<video id>-<slot>.mp4, fbs-<share code>-<slot>.mp4, ig-<shortcode>-<slot>.mp4)
EXT_POST = [
    ('fb', re.compile(r'^https?://(?:www\.|m\.|web\.)?facebook\.com/(?:reel/|watch/?\?v=|[A-Za-z0-9_.-]+/videos/(?:[A-Za-z0-9_.-]+/)?)(\d{6,25})')),
    ('fbs', re.compile(r'^https?://(?:www\.|m\.|web\.)?facebook\.com/share/[rv]/([A-Za-z0-9]{6,30})')),
    ('ig', re.compile(r'^https?://(?:www\.)?instagram\.com/(?:[A-Za-z0-9_.]+/)?(?:reels?|p|tv)/([A-Za-z0-9_-]{5,20})')),
]
REL_EXT = re.compile(r'https://github\.com/' + re.escape(REPO) + r'/releases/download/(tgv-\d{4}-\d{2})/(fbs|fb|ig)-([A-Za-z0-9_-]{5,30})-(\d{1,3})\.mp4')
def ext_url(kind, code):
    return {'fb': 'https://www.facebook.com/watch/?v=%s', 'fbs': 'https://www.facebook.com/share/v/%s/',
            'ig': 'https://www.instagram.com/reel/%s/'}[kind] % code
def ext_video(kind, code, slot, dst):
    """EXTVIDEO-v1: the slot-th video of a public Facebook / Instagram post, through yt-dlp (no login)"""
    out = dst + '.%(ext)s'
    r = subprocess.run(['yt-dlp', '-q', '--no-warnings', '--no-playlist' if slot == 1 else '--yes-playlist',
                        '--playlist-items', str(slot), '-f', 'bv*[height<=1080]+ba/b[height<=1080]/bv*+ba/b',
                        '--merge-output-format', 'mp4', '--max-filesize', str(LIMIT_IN), '-o', out, ext_url(kind, code)],
                       capture_output=True, text=True, timeout=900)
    got = [f for f in os.listdir(os.path.dirname(dst)) if f.startswith(os.path.basename(dst) + '.')]
    if r.returncode != 0 or not got:
        raise ValueError('yt-dlp: ' + ((r.stderr or r.stdout or '').strip().splitlines() or ['no video'])[-1][:200])
    os.replace(os.path.join(os.path.dirname(dst), got[0]), dst)
LIMIT_IN = 400 * 1024 * 1024
SESSION = 'state/tg_release_session.enc'
NO_FILE = 'NOFILE: '

LIMIT_OUT = 250 * 1024 * 1024        # REQ1080-v1 (was 95 MB at 720 px wide)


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


GX_KEYS = set()
GX_PER_RUN = int(os.environ.get('GX_PER_RUN', '0'))      # the scheduled job leaves geo/events.json to gx-media.yml
# GXSHARD-v1: gx-media.yml runs n jobs side by side, job i copies the geo/events.json videos whose name hashes to i
GX_SHARD = os.environ.get('GX_SHARD', '')
GX_BUDGET = float(os.environ.get('GX_BUDGET_MIN', '170')) * 60
GX_FAILED = ('state/gx_failed_%s.json' % GX_SHARD.split('/')[0]) if GX_SHARD else 'state/gx_release_failed.json'


def in_shard(name):
    """by channel (link-<channel>-…) or X post, so one job looks up a channel name at most once a run"""
    if not GX_SHARD:
        return True
    i, n = (int(x) for x in GX_SHARD.split('/'))
    m = re.match(r'link-([a-z0-9_]+)-', name) or re.match(r'x-(\d+)-', name) or re.match(r'(?:fbs|fb|ig)-([A-Za-z0-9_-]+)-\d+\.mp4$', name)
    key = m.group(1) if m else name
    return int(hashlib.sha1(key.encode()).hexdigest()[:8], 16) % n == i


# PEERCACHE-v1: looking up a channel name (contacts.resolveUsername) has a tight Telegram limit — a burst of them
# got the bot a 5-hour wait on 2026-12-20. Resolved channels are kept (id + access hash, valid for this bot on any
# login) and reused; every job writes its own file and reads all of them.
PEER_DIR = 'state'
PEER_NEW_MAX = int(os.environ.get('PEER_NEW_MAX', '25' if GX_SHARD else '60'))   # new channel look-ups a run
PEER_GAP = float(os.environ.get('PEER_GAP', '8'))                                 # seconds between look-ups
PEER_OWN = os.path.join(PEER_DIR, ('tg_peers_%s.json' % GX_SHARD.split('/')[0]) if GX_SHARD else 'tg_peers.json')


def peers_load():
    out = {}
    try:
        for f in sorted(os.listdir(PEER_DIR)):
            if f.startswith('tg_peers') and f.endswith('.json'):
                try:
                    out.update(json.load(open(os.path.join(PEER_DIR, f))))
                except Exception:
                    pass
    except OSError:
        pass
    return out


def peers_save(new):
    if not new:
        return
    try:
        old = json.load(open(PEER_OWN)) if os.path.exists(PEER_OWN) else {}
    except Exception:
        old = {}
    old.update(new)
    os.makedirs(PEER_DIR, exist_ok=True)
    json.dump(old, open(PEER_OWN, 'w'), indent=0, sort_keys=True)


def work_list(raw):
    todo = {}
    for part in (raw or '').split(';'):
        part = part.strip()
        if not part:
            continue
        bits = part.split('|')
        try:
            tag, post, slot = bits[0].strip(), bits[1].strip(), int(bits[2])
            if not TAG_RE.match(tag) or not 1 <= slot <= 100:
                raise ValueError
            mx = X_POST.match(post)
            if mx:
                todo[(tag, 'x-%s-%d.mp4' % (mx.group(1), slot))] = ('x', mx.group(1), slot)
                continue
            ext = next(((k, m.group(1)) for k, rx in EXT_POST for m in [rx.match(post)] if m), None)
            if ext:
                todo[(tag, '%s-%s-%d.mp4' % (ext[0], ext[1], slot))] = (ext[0], ext[1], slot, 'ext')
                continue
            ch, mid = post_parts(post)
        except Exception:
            log('WARNING: bad item ignored: ' + part[:80]); continue
        todo[(tag, name_of(ch, mid, slot))] = (ch, mid, slot)
    # GEOEV-v1: geo/events.json (the GeoConfirmed events, ~1500 videos) asks for its videos too, but AFTER the
    # editor's requests and data.json, and at most GX_PER_RUN copies a run, so the site's own new videos never wait.
    for path in ('data.json', 'geo/events.json'):
        try:
            text = open(path, encoding='utf-8').read()
        except OSError:
            continue
        for m in REL_RE.finditer(text):
            tag, ch, mid, slot = m.group(1), m.group(2), m.group(3), int(m.group(4))
            if 1 <= slot <= 100 and (tag, name_of(ch, mid, slot)) not in todo:
                todo[(tag, name_of(ch, mid, slot))] = (ch, mid, slot)
                if path != 'data.json':
                    GX_KEYS.add((tag, name_of(ch, mid, slot)))
        for m in REL_EXT.finditer(text):
            tag, kind, code, slot = m.group(1), m.group(2), m.group(3), int(m.group(4))
            key = (tag, '%s-%s-%d.mp4' % (kind, code, slot))
            if 1 <= slot <= 100 and key not in todo:
                todo[key] = (kind, code, slot, 'ext')
                if path != 'data.json':
                    GX_KEYS.add(key)
        for m in REL_X.finditer(text):
            tag, sid, slot = m.group(1), m.group(2), int(m.group(3))
            if 1 <= slot <= 100 and (tag, 'x-%s-%d.mp4' % (sid, slot)) not in todo:
                todo[(tag, 'x-%s-%d.mp4' % (sid, slot))] = ('x', sid, slot)
                if path != 'data.json':
                    GX_KEYS.add((tag, 'x-%s-%d.mp4' % (sid, slot)))
    return todo


def x_video(sid, slot, dst):
    """XVIDEO-v1: the slot-th video of an X post (largest MP4 variant listed by fxtwitter)."""
    for n in range(3):  # fxtwitter sometimes answers 404 for a readable post; try again
        r = requests.get('https://api.fxtwitter.com/status/' + sid, timeout=40, headers={'User-Agent': 'frontlines-media/1.0'})
        if r.ok:
            break
        time.sleep(10 * (n + 1))
    if not r.ok:
        raise ValueError('X post not readable (HTTP %s)' % r.status_code)
    vids = (((r.json() or {}).get('tweet') or {}).get('media') or {}).get('videos') or []
    if len(vids) < slot:
        raise ValueError('the X post has %d video(s), slot %d asked' % (len(vids), slot))
    v = vids[slot - 1]
    url = v.get('url') or ''
    best = 0
    for f in v.get('variants') or v.get('formats') or []:
        u, br = f.get('url') or '', f.get('bitrate') or 0
        if '.mp4' in u.split('?')[0] and br > best:
            best, url = br, u
    host = re.sub(r'^https://([^/]+)/.*$', r'\1', url)
    if host not in X_HOSTS:
        raise ValueError('unexpected video host')
    with requests.get(url, stream=True, timeout=120, headers={'User-Agent': 'frontlines-media/1.0'}) as d:
        d.raise_for_status()
        n = 0
        with open(dst, 'wb') as fh:
            for chunk in d.iter_content(1 << 20):
                n += len(chunk)
                if n > LIMIT_IN:
                    raise ValueError('video larger than %d MB' % (LIMIT_IN >> 20))
                fh.write(chunk)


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
    ids = {a['name']: (a['id'], a.get('size', 0)) for a in j.get('assets', [])}
    page = 2
    while len(j.get('assets', [])) >= 100 and page < 25:        # the release view lists at most 100 assets
        ra = gh('GET', API + '/releases/%s/assets?per_page=100&page=%d' % (j['id'], page))
        if not ra.ok or not ra.json():
            break
        assets |= {a['name'] for a in ra.json()}; ids.update({a['name']: (a['id'], a.get('size', 0)) for a in ra.json()}); page += 1
    _rel[tag] = {'id': j['id'], 'assets': assets, 'ids': ids}
    return _rel[tag]


def video_url(ch, mid, slot):
    soup = BeautifulSoup(get('https://t.me/%s/%s?embed=1&mode=tme' % (ch, mid), 3_000_000), 'html.parser')
    root = soup.select_one('.tgme_widget_message')
    if not root:
        raise ValueError('post unavailable or not public')
    players = root.select('.tgme_widget_message_video_player, .tgme_widget_message_roundvideo_player')
    if len(players) < slot:
        # ORIGSRC-v1: channels with the web preview turned off, and album posts, show no player on the web — ask MTProto
        raise ValueError(NO_FILE + 'the post shows %d video(s) on the web, slot %d asked' % (len(players), slot))
    v = players[slot - 1].find('video')
    u = asset_url(v.get('src')) if v else ''
    if not u:
        raise ValueError(NO_FILE + 'Telegram shows no video file for this post on the web (too large)')
    return u


# ---- MTPROTO-v1: the bot reads the public post itself ----
def _key():
    return hashlib.sha256(('tg-release-session:' + os.environ['TG_BOT_TOKEN']).encode()).hexdigest()


def load_session():
    if not os.path.exists(SESSION):
        return ''
    r = subprocess.run(['openssl', 'enc', '-d', '-aes-256-cbc', '-pbkdf2', '-a', '-A', '-pass', 'env:TGK', '-in', SESSION],
                       capture_output=True, env=dict(os.environ, TGK=_key()))
    return r.stdout.decode().strip() if r.returncode == 0 else ''


def save_session(sess):
    os.makedirs(os.path.dirname(SESSION), exist_ok=True)
    subprocess.run(['openssl', 'enc', '-aes-256-cbc', '-pbkdf2', '-salt', '-a', '-A', '-pass', 'env:TGK', '-out', SESSION],
                   input=sess.encode(), env=dict(os.environ, TGK=_key()))


class MT:
    """One bot login per run, opened only when a post needs it."""
    def __init__(self):
        self.client = None
        self.dead = ''
        self.peers = None
        self.new_peers = {}
        self.looked = 0

    async def open(self):
        if self.client or self.dead:
            return self.client
        if not all(os.environ.get(k) for k in ('TG_API_ID', 'TG_API_HASH', 'TG_BOT_TOKEN')):
            self.dead = 'the Telegram secrets are not available to this job'
            return None
        from telethon import TelegramClient, errors
        from telethon.sessions import StringSession
        old = '' if GX_SHARD else load_session()
        c = TelegramClient(StringSession(old), int(os.environ['TG_API_ID']), os.environ['TG_API_HASH'], receive_updates=False)
        try:
            await c.start(bot_token=os.environ['TG_BOT_TOKEN'])
        except errors.FloodWaitError as e:
            self.dead = 'Telegram asks the bot to wait %d s before logging in again' % e.seconds
            return None
        new = c.session.save()
        if new != old and not GX_SHARD:
            save_session(new)
            log('MTProto: login session saved' + (' (new login)' if not old else ''))
        self.client = c
        return c

    async def download(self, ch, mid, slot, dst):
        c, m = await self.video_message(ch, mid, slot)
        log('  MTProto: message %s (%.1f MB)' % (m.id, ((m.file.size if m.file else 0) or 0) / 1048576))
        got = await c.download_media(m, file=dst)
        if not got or not os.path.exists(got):
            raise ValueError('MTProto: download failed')
        if got != dst:
            os.replace(got, dst)

    async def cover(self, ch, mid, slot, dst):
        """OWNCOVER-v1: the post's own cover image (video_cover) at full size. False when the post has none
        (then Telegram's cover is a frame of the video, which the site already has at full size)."""
        c, m = await self.video_message(ch, mid, slot)
        vc = getattr(m.media, 'video_cover', None)
        if vc is None:
            return False
        got = await c.download_media(vc, file=dst)
        if not got or not os.path.exists(got) or not os.path.getsize(got):
            raise ValueError('MTProto: cover download failed')
        if got != dst:
            os.replace(got, dst)
        return True

    async def video_message(self, ch, mid, slot):
        if self.dead:                                    # a wait asked once holds for the rest of the run
            raise ValueError('MTProto unavailable: ' + self.dead)
        c = await self.open()
        if not c:
            raise ValueError('MTProto unavailable: ' + self.dead)
        from telethon import errors, types
        if self.peers is None:
            self.peers, self.new_peers = peers_load(), {}
        try:
            known = self.peers.get(ch.lower())
            if known:
                ent = types.InputPeerChannel(int(known[0]), int(known[1]))
            else:
                if self.looked >= PEER_NEW_MAX:          # a few look-ups a run, never a burst
                    raise ValueError('MTProto unavailable: this run has looked up its %d channel names' % PEER_NEW_MAX)
                if self.looked:
                    await asyncio.sleep(PEER_GAP)
                self.looked += 1
                ent = await c.get_entity(ch)
                if getattr(ent, 'access_hash', None) is not None:
                    self.peers[ch.lower()] = self.new_peers[ch.lower()] = [ent.id, ent.access_hash]
                    peers_save({ch.lower(): [ent.id, ent.access_hash]})
            ids = list(range(max(1, int(mid) - 9), int(mid) + 10))  # album items can sit before the linked post
            try:
                msgs = [m for m in await c.get_messages(ent, ids=ids) if m]
            except (errors.ChannelInvalidError, errors.ChannelPrivateError, ValueError):
                if not known:
                    raise
                self.peers.pop(ch.lower(), None)                 # a kept channel that no longer answers: look it up
                ent = await c.get_entity(ch)
                msgs = [m for m in await c.get_messages(ent, ids=ids) if m]
        except errors.FloodWaitError as e:
            self.dead = 'Telegram asks to wait %d s' % e.seconds
            raise ValueError('MTProto: ' + self.dead)
        first = next((m for m in msgs if m.id == int(mid)), None)
        if not first:
            raise ValueError('MTProto: the post is not readable by the bot')
        group = [m for m in msgs if first.grouped_id and m.grouped_id == first.grouped_id] or [first]
        vids = [m for m in sorted(group, key=lambda m: m.id)
                if m.video or m.gif or (m.document and (m.document.mime_type or '').startswith('video/'))]
        if len(vids) < slot:
            raise ValueError('MTProto: the post has %d video(s), slot %d asked' % (len(vids), slot))
        return c, vids[slot - 1]

    async def close(self):
        if self.client:
            await self.client.disconnect()


def encode(src, dst, short, crf, maxrate='5M'):
    """REQ1080-v1: the SHORT side is capped (1080 → 1920x1080 landscape / 1080x1920 portrait), never upscaled; the bitrate
    is capped so a 1080p video still streams on an ordinary 4G line. (Until 2026-12-22 the WIDTH was capped at 720 px,
    which made landscape videos 720x406.)"""
    vf = ("scale='if(gt(iw,ih),-2,min(%d,iw))':'if(gt(iw,ih),min(%d,ih),-2)'" % (short, short))
    subprocess.run(['ffmpeg', '-v', 'error', '-y', '-i', src, '-map', '0:v:0', '-map', '0:a:0?',
                    '-vf', vf, '-c:v', 'libx264', '-preset', 'veryfast', '-crf', str(crf),
                    '-maxrate', maxrate, '-bufsize', str(int(maxrate[:-1]) * 2) + 'M',
                    '-pix_fmt', 'yuv420p', '-c:a', 'aac', '-b:a', '128k', '-movflags', '+faststart', dst], check=True)
    return os.path.getsize(dst)


def encode_best(src, dst):
    size = encode(src, dst, 1080, 23)
    if size > LIMIT_OUT:
        size = encode(src, dst, 720, 25, '3M')
    if size > LIMIT_OUT:
        size = encode(src, dst, 480, 29, '1500k')
    if size > LIMIT_OUT:
        raise ValueError('still %d MB after re-encoding' % (size // 1048576))
    return size


def short_side(path_or_url):
    """shorter side of the first video stream (ffprobe reads only the header of a faststart file, also over HTTP)"""
    r = subprocess.run(['ffprobe', '-v', 'error', '-select_streams', 'v:0', '-show_entries', 'stream=width,height',
                        '-of', 'csv=p=0', path_or_url], capture_output=True, text=True, timeout=120)
    try:
        w, h = [int(x) for x in r.stdout.strip().split('\n')[0].split(',')[:2]]
        return min(w, h)
    except Exception:
        return 0


def upgrade_cover(ch, mid, slot, video):
    """HIRESCOVER-v1: the post's archived cover (media/tg/link-<ch>-<post>-cover-<slot>.jpg, Telegram's small thumbnail)
    is replaced by the same frame of the video at full size, through the contents API (the job has no media checkout)."""
    try:
        import base64
        sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
        from hires_cover import better_cover
        path = 'media/tg/link-%s-%s-cover-%d.jpg' % (str(ch).lower(), mid, slot)
        r = gh('GET', API + '/contents/' + path + '?ref=main')
        if r.status_code != 200:
            return
        meta = r.json()
        with tempfile.TemporaryDirectory() as tmp:
            cov = os.path.join(tmp, 'cover.jpg')
            open(cov, 'wb').write(base64.b64decode(meta.get('content') or ''))
            ok, info = better_cover(video, cov)
            if not ok:
                return
            body = {'message': 'Larger cover for t.me/%s/%s (HIRESCOVER-v1)' % (ch, mid), 'branch': 'main', 'sha': meta['sha'],
                    'content': base64.b64encode(open(cov, 'rb').read()).decode()}
            r2 = gh('PUT', API + '/contents/' + path, json=body)
            for _ in range(3):                    # GXSHARD-v1: other jobs commit at the same moment — read the sha again
                if r2.status_code not in (409, 422):
                    break
                time.sleep(3)
                r3 = gh('GET', API + '/contents/' + path + '?ref=main')
                if r3.status_code != 200:
                    break
                body['sha'] = r3.json()['sha']
                r2 = gh('PUT', API + '/contents/' + path, json=body)
            log('  cover %s: %s%s' % (path, info, '' if r2.status_code in (200, 201) else ' (not saved: HTTP %s)' % r2.status_code))
    except Exception as ex:
        log('  WARNING: cover not enlarged: %s' % ex)


COVERS_DONE = 'state/hires_done.json'
COVER_QUEUE = 'state/cover_queue.json'
COVER_PER_RUN = int(os.environ.get('COVER_PER_RUN', '40'))


def put_repo_file(path, data, message):
    """Writes a file of this repository through the contents API (the job has no media checkout)."""
    import base64
    r = gh('GET', API + '/contents/' + path + '?ref=main')
    body = {'message': message, 'branch': 'main', 'content': base64.b64encode(data).decode()}
    if r.status_code == 200:
        body['sha'] = r.json()['sha']
    r2 = gh('PUT', API + '/contents/' + path, json=body)
    for _ in range(3):                                   # other jobs commit at the same moment: read the sha again
        if r2.status_code not in (409, 422):
            break
        time.sleep(3)
        r3 = gh('GET', API + '/contents/' + path + '?ref=main')
        if r3.status_code != 200:
            break
        body['sha'] = r3.json()['sha']
        r2 = gh('PUT', API + '/contents/' + path, json=body)
    return r2.status_code in (200, 201)


async def own_covers(mt, dry):
    """OWNCOVER-v1: posts whose own cover is a designed picture (not a frame of the video) — Telegram's web page only
    shows it at 320 px. The bot reads it at full size and it replaces the archived cover (same file name).
    Queue: state/cover_queue.json {cover path: {"post": "channel/post", "slot": n, "tries": k}}."""
    try:
        q = json.load(open(COVER_QUEUE))
    except Exception:
        return 0
    if not q:
        return 0
    n = got = 0
    for path in sorted(q):
        it = q[path]
        if n >= COVER_PER_RUN or mt.dead:
            break
        if it.get('tries', 0) >= 3:
            continue
        n += 1
        ch, mid = it['post'].split('/')
        log('cover %s: t.me/%s' % (path, it['post']))
        try:
            with tempfile.TemporaryDirectory() as tmp:
                src, out = os.path.join(tmp, 'cover'), os.path.join(tmp, 'cover.jpg')
                if not await mt.cover(ch, int(mid), int(it.get('slot', 1)), src):
                    log('  the post has no cover image of its own: left as it is')
                    q.pop(path); continue
                subprocess.run(['ffmpeg', '-v', 'error', '-y', '-i', src, '-vf',
                                "scale='if(gt(iw,ih),min(1280,iw),-2)':'if(gt(iw,ih),-2,min(1280,ih))'",
                                '-q:v', '2', '-frames:v', '1', '-update', '1', out], check=True)
                w = short_side(out)
                if dry:
                    log('  dry run: cover %s px (short side) not saved' % w)
                elif put_repo_file(path, open(out, 'rb').read(), 'Own cover at full size for t.me/%s (OWNCOVER-v1)' % it['post']):
                    log('  saved (short side %s px)' % w); got += 1
                else:
                    raise ValueError('could not save it')
                q.pop(path)
        except Exception as ex:
            msg = str(ex)
            log('  FAILED: %s' % msg[:200])
            if not ('MTProto unavailable' in msg or 'asks to wait' in msg or 'asks the bot to wait' in msg):
                it['tries'] = it.get('tries', 0) + 1          # the bot's own trouble does not count against the post
    if not dry:
        json.dump(q, open(COVER_QUEUE, 'w'), indent=0, sort_keys=True)
    log('own covers: %d saved, %d still queued' % (got, len(q)))
    return got


def later_cover(tag, name, item, covers):
    """HIRESCOVER-v1: the editor archives a cover AFTER asking for the video, so it is often missing when the video is
    copied. Each sweep looks once more at covers of videos already in the release (state/hires_done.json: done)."""
    ch, mid, slot = item
    path = 'media/tg/link-%s-%s-cover-%d.jpg' % (str(ch).lower(), mid, slot)
    if path in covers or covers.get('_n', 0) >= 25:      # at most 25 per run
        return
    r = requests.get(RAW + path, timeout=30)
    if r.status_code == 404:
        return                                         # not archived yet: next sweep
    covers['_n'] = covers.get('_n', 0) + 1
    try:
        from PIL import Image
        import io
        if r.ok and max(Image.open(io.BytesIO(r.content)).size) > 480:
            covers[path] = 1; return
        with tempfile.TemporaryDirectory() as tmp:
            v = os.path.join(tmp, 'v.mp4')
            subprocess.run(['curl', '-sL', '--max-time', '120', '-r', '0-12000000', '-o', v,
                            'https://github.com/%s/releases/download/%s/%s' % (REPO, tag, name)])
            if os.path.exists(v) and os.path.getsize(v) > 10000:
                upgrade_cover(ch, mid, slot, v)
        covers[path] = 1
    except Exception as ex:
        log('  WARNING: cover check failed for %s: %s' % (path, ex))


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


async def fetch_source(mt, item, src):
    if len(item) == 4 and item[3] == 'ext':
        ext_video(item[0], item[1], item[2], src)
    elif item[0] == 'x' and len(item) == 3:
        x_video(item[1], item[2], src)
    else:
        ch, mid, slot = item
        try:
            open(src, 'wb').write(get(video_url(ch, mid, slot), LIMIT_IN))
        except ValueError as ex:
            if not str(ex).startswith(NO_FILE):
                raise
            await mt.download(ch, mid, slot, src)


def item_of(name):
    """release file name -> the post it was copied from"""
    m = re.match(r'link-([a-z0-9_]+)-(\d+)-(\d+)\.mp4$', name)
    if m: return (m.group(1), int(m.group(2)), int(m.group(3)))
    m = re.match(r'x-(\d+)-(\d+)\.mp4$', name)
    if m: return ('x', m.group(1), int(m.group(2)))
    m = re.match(r'(fbs|fb|ig)-([A-Za-z0-9_-]{5,30})-(\d{1,3})\.mp4$', name)
    if m: return (m.group(1), m.group(2), int(m.group(3)), 'ext')
    return None


def replace_asset(rel, name, path):
    """upload the new file under a temporary name, then delete the old one and give the new one its name
    (a failure in between never leaves the record without a video)"""
    tmpname = 'hd-' + name
    old = rel['ids'].get(tmpname)
    if old: gh('DELETE', API + '/releases/assets/%s' % old[0])
    with open(path, 'rb') as fh:
        r = gh('POST', UPLOADS + '/releases/%s/assets?name=%s' % (rel['id'], tmpname), headers={'Content-Type': 'video/mp4'}, data=fh, timeout=900)
    if not r.ok:
        raise RuntimeError('upload HTTP %s %s' % (r.status_code, r.text[:200]))
    new_id = r.json()['id']
    if name in rel['ids']:
        d = gh('DELETE', API + '/releases/assets/%s' % rel['ids'][name][0])
        if not d.ok and d.status_code != 404:
            raise RuntimeError('delete old HTTP %s' % d.status_code)
    p = gh('PATCH', API + '/releases/assets/%s' % new_id, json={'name': name})
    if not p.ok:
        raise RuntimeError('rename HTTP %s %s' % (p.status_code, p.text[:200]))
    rel['ids'][name] = (new_id, os.path.getsize(path))


REQ_DONE = ('state/req1080_%s.json' % GX_SHARD.split('/')[0]) if GX_SHARD else 'state/req1080.json'
async def requality():
    """REQ1080-v1: every video already in the tgv-* releases is read again from its post and replaced when the post's
    video is sharper than the copy (short side > 1.15x). Progress in state/req1080_<shard>.json; a time budget per run."""
    try:
        doned = json.load(open(REQ_DONE)) if os.path.exists(REQ_DONE) else {}
    except Exception:
        doned = {}
    r = gh('GET', API + '/releases?per_page=100')
    tags = sorted(x['tag_name'] for x in (r.json() if r.ok else []) if re.match(r'tgv-\d{4}-\d{2}$', x['tag_name']))
    work = []
    for tag in tags:
        rel = release(tag, create=False)
        for name in sorted(rel['assets'] if rel else []):
            if name.startswith('hd-') or name in doned or not item_of(name) or not in_shard(name):
                continue
            work.append((tag, name))
    log('REQ1080: %d videos left in this share (%d done before)' % (len(work), len(doned)))
    mt = MT(); t0 = time.time(); up = same = bad = 0
    try:
        for tag, name in work:
            if time.time() - t0 > GX_BUDGET:
                log('REQ1080: time budget used'); break
            rel = release(tag, create=False)
            url = 'https://github.com/%s/releases/download/%s/%s' % (REPO, tag, name)
            try:
                have = short_side(url)
                if have >= 1080:
                    doned[name] = have; same += 1; continue
                with tempfile.TemporaryDirectory() as tmp:
                    src, dst = os.path.join(tmp, 'in'), os.path.join(tmp, name)
                    await fetch_source(mt, item_of(name), src)
                    srcs = short_side(src)
                    if srcs <= have * 1.15:
                        doned[name] = have; same += 1
                        log('%s/%s: source %dp, copy %dp — kept' % (tag, name, srcs, have)); continue
                    size = encode_best(src, dst)
                    replace_asset(rel, name, dst)
                    doned[name] = short_side(dst); up += 1
                    log('%s/%s: %dp -> %dp (%.1f MB)' % (tag, name, have, doned[name], size / 1048576))
            except Exception as ex:
                bad += 1
                n = doned.get('_fail_' + name, 0) + 1
                doned['_fail_' + name] = n
                if n >= 3: doned[name] = -1                        # three failed runs: the copy stays as it is
                log('%s/%s: FAILED %s' % (tag, name, str(ex)[:200]))
                if 'asks to wait' in str(ex) or 'asks the bot to wait' in str(ex):
                    doned['_fail_' + name] = n - 1
    finally:
        await mt.close()
        os.makedirs(os.path.dirname(REQ_DONE), exist_ok=True)
        json.dump(doned, open(REQ_DONE, 'w'), indent=0, sort_keys=True)
    log('REQ1080 done: %d upgraded, %d kept, %d failed, %d left' % (up, same, bad, len(work) - up - same - bad))


async def probe(target):
    ch, mid = target.split('/')[0], int(target.split('/')[1])
    mt = MT()
    try:
        with tempfile.TemporaryDirectory() as tmp:
            await mt.download(ch, mid, 1, os.path.join(tmp, 'probe.bin'))
            log('PROBE OK: %s/%s downloaded over MTProto (%.1f MB)' % (ch, mid, os.path.getsize(os.path.join(tmp, 'probe.bin')) / 1048576))
    except Exception as ex:
        log('PROBE FAILED: %s' % str(ex)[:300])
    finally:
        await mt.close()


async def main_async():
    if '--probe' in sys.argv:
        await probe(sys.argv[sys.argv.index('--probe') + 1]); return 0
    if '--requality' in sys.argv:
        await requality(); return 0
    dry = '--dry-run' in sys.argv
    mt = MT()
    if not os.environ.get('ITEMS'):
        await own_covers(mt, dry)
    todo = work_list(os.environ.get('ITEMS', ''))
    if not todo:
        await mt.close()
        log('nothing to do'); return 0
    done = failed = 0
    try:
        covers = json.load(open(COVERS_DONE)) if os.path.exists(COVERS_DONE) else {}
    except Exception:
        covers = {}
    covers['_n'] = 0
    if GX_SHARD:
        order = sorted(k for k in todo if k in GX_KEYS and in_shard(k[1]))
        log('shard %s: %d geo/events.json videos in this share' % (GX_SHARD, len(order)))
    else:
        order = sorted(k for k in todo if k not in GX_KEYS) + sorted(k for k in todo if k in GX_KEYS)
    t_start = time.time()
    gx_tried = 0
    try:
        gx_fail = json.load(open(GX_FAILED)) if os.path.exists(GX_FAILED) else {}
    except Exception:
        gx_fail = {}
    for (tag, name) in order:
        item = todo[(tag, name)]
        try:
            rel = None if dry else release(tag, create=True)
            if rel and name in rel['assets']:
                if len(item) == 3 and item[0] != 'x' and (tag, name) not in GX_KEYS:
                    later_cover(tag, name, item, covers)
                continue
            if (tag, name) in GX_KEYS:
                limit = 100000 if GX_SHARD else GX_PER_RUN
                if gx_tried >= limit or gx_fail.get(name, 0) >= 3 or (GX_SHARD and time.time() - t_start > GX_BUDGET):
                    continue                                        # three failed runs: given up
                gx_tried += 1
                gx_fail[name] = gx_fail.get(name, 0) + 1          # cleared below when the copy works
            with tempfile.TemporaryDirectory() as tmp:
                src, dst = os.path.join(tmp, 'in'), os.path.join(tmp, name)
                if len(item) == 4 and item[3] == 'ext':
                    log('%s/%s: %s video %d' % (tag, name, ext_url(item[0], item[1]), item[2]))
                elif item[0] == 'x' and len(item) == 3:
                    log('%s/%s: X post %s video %d' % (tag, name, item[1], item[2]))
                else:
                    log('%s/%s: t.me/%s/%s video %d' % (tag, name, item[0], item[1], item[2]))
                await fetch_source(mt, item, src)
                size = encode_best(src, dst)
                if dry:
                    os.makedirs('/tmp/tg_release_out', exist_ok=True)
                    os.replace(dst, os.path.join('/tmp/tg_release_out', name))
                    log('  dry run: %.1f MB kept in /tmp/tg_release_out' % (size / 1048576))
                else:
                    log('  %s (%.1f MB)' % (upload(rel, name, dst), size / 1048576))
                    if len(item) == 3 and item[0] != 'x':
                        upgrade_cover(item[0], item[1], item[2], dst)
            gx_fail.pop(name, None)
            done += 1
        except Exception as ex:
            failed += 1
            log('  FAILED: %s' % str(ex)[:300])
            if ('MTProto unavailable' in str(ex) or 'asks to wait' in str(ex) or 'asks the bot to wait' in str(ex)) and gx_fail.get(name):
                gx_fail[name] -= 1                              # not the post's fault: try again next run
    await mt.close()
    log('done: %d copied, %d failed, %d already there or waiting (geo/events.json: %d tried this run)'
        % (done, failed, len(todo) - done - failed, gx_tried))
    if not dry and gx_tried:
        os.makedirs(os.path.dirname(GX_FAILED), exist_ok=True)
        json.dump(gx_fail, open(GX_FAILED, 'w'), indent=0, sort_keys=True)
    if not dry and covers.get('_n'):
        covers.pop('_n', None)
        os.makedirs(os.path.dirname(COVERS_DONE), exist_ok=True)
        json.dump(covers, open(COVERS_DONE, 'w'), indent=0, sort_keys=True)
    return 0


if __name__ == '__main__':
    sys.exit(asyncio.run(main_async()))
