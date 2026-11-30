"""Copy the media of messages forwarded to the Telegram inbox bot into media/tg/.

Runs in GitHub Actions (workflow tg-video.yml): started by the site editor's Telegram inbox, and every
30 minutes as a sweep. A browser cannot download Telegram files (no CORS on api.telegram.org/file) and
the Bot API stops at 20 MB, so the bot logs in over MTProto (api_id/api_hash + bot token; up to 2 GB).

Work list = the ITEMS input ("msgid:media/tg/name.ext;...") + every media/tg file that data.json links to
but that does not exist yet (the message id is in the file name: m<msgid>.mp4 / m<msgid>.jpg; older names
tg-<msgid>-<time>-1.mp4 / -p1.jpg). Nothing to do -> no Telegram login at all.

Telegram limits how often a bot may log in (FloodWait), so the login session is kept between runs in
state/tg_session.enc, encrypted with a key derived from the bot token (openssl, AES-256, PBKDF2).
A FloodWait ends the run quietly; the next sweep tries again.

Writes videos as MP4 (<= 720p H.264, 480p if still over 95 MB) and photos as JPEG (<= 1600 px).
Environment: TG_API_ID, TG_API_HASH, TG_BOT_TOKEN (secrets); ITEMS (optional input).
"""
import asyncio, hashlib, json, os, re, subprocess, sys, tempfile

LIMIT = 95 * 1024 * 1024
SESSION = 'state/tg_session.enc'
ITEM_RE = re.compile(r'(\d{1,12}):(media/tg/[A-Za-z0-9_-]{1,80}\.(mp4|jpg))')
REF_RE = re.compile(r'raw\.githubusercontent\.com/holamaamor/frontlineq-data/main/(media/tg/[A-Za-z0-9_-]{1,80}\.(?:mp4|jpg))')
NAME_NEW = re.compile(r'media/tg/m(\d{1,12})\.(mp4|jpg)$')
NAME_OLD = re.compile(r'media/tg/tg-(\d{1,12})-\d+-(?:1|p1)\.(mp4|jpg)$')


def log(msg):
    print(msg, flush=True)


def ff(args):
    subprocess.run(['ffmpeg', '-v', 'error', '-y'] + args, check=True)


def encode_video(src, dst, width, crf):
    ff(['-i', src, '-map', '0:v:0', '-map', '0:a:0?', '-vf', "scale='min(%d,iw)':-2" % width,
        '-c:v', 'libx264', '-preset', 'veryfast', '-crf', str(crf), '-pix_fmt', 'yuv420p',
        '-c:a', 'aac', '-b:a', '96k', '-movflags', '+faststart', dst])
    return os.path.getsize(dst)


def encode_photo(src, dst):
    ff(['-i', src, '-vf', "scale='min(1600,iw)':-2", '-q:v', '4', '-frames:v', '1', dst])


def work_list(raw_items):
    todo = {}
    for part in (raw_items or '').split(';'):
        part = part.strip()
        if not part:
            continue
        m = ITEM_RE.fullmatch(part)
        if m:
            todo[m.group(2)] = int(m.group(1))
        else:
            log('WARNING: bad item ignored: ' + part[:60])
    try:
        text = open('data.json', encoding='utf-8').read()
    except OSError:
        text = ''
    for path in set(REF_RE.findall(text)):
        if path in todo or os.path.exists(path):
            continue
        m = NAME_NEW.search(path) or NAME_OLD.search(path)
        if m:
            todo[path] = int(m.group(1))
    return {p: mid for p, mid in todo.items() if not os.path.exists(p)}


def key():
    return hashlib.sha256(('tg-session:' + os.environ['TG_BOT_TOKEN']).encode()).hexdigest()


def load_session():
    if not os.path.exists(SESSION):
        return ''
    r = subprocess.run(['openssl', 'enc', '-d', '-aes-256-cbc', '-pbkdf2', '-a', '-A', '-pass', 'env:TGK', '-in', SESSION],
                       capture_output=True, env=dict(os.environ, TGK=key()))
    return r.stdout.decode().strip() if r.returncode == 0 else ''


def save_session(s):
    os.makedirs(os.path.dirname(SESSION), exist_ok=True)
    r = subprocess.run(['openssl', 'enc', '-aes-256-cbc', '-pbkdf2', '-salt', '-a', '-A', '-pass', 'env:TGK', '-out', SESSION],
                       input=s.encode(), env=dict(os.environ, TGK=key()))
    if r.returncode != 0:
        log('WARNING: could not save the session')


async def main():
    for k in ('TG_API_ID', 'TG_API_HASH', 'TG_BOT_TOKEN'):
        if not os.environ.get(k):
            log('ERROR: secret %s is missing - add it under Settings > Secrets and variables > Actions' % k)
            sys.exit(1)
    todo = work_list(os.environ.get('ITEMS', ''))
    if not todo:
        log('nothing to copy')
        return
    log('to copy: %d file(s)' % len(todo))
    from telethon import TelegramClient, errors
    from telethon.sessions import StringSession
    old = load_session()
    client = TelegramClient(StringSession(old), int(os.environ['TG_API_ID']), os.environ['TG_API_HASH'], receive_updates=False)
    try:
        await client.start(bot_token=os.environ['TG_BOT_TOKEN'])
    except errors.FloodWaitError as e:
        log('Telegram asks to wait %d s before the bot logs in again - the next run (every 30 min) tries again' % e.seconds)
        return
    new = client.session.save()
    if new != old:
        save_session(new)
        log('login session saved' + (' (new login)' if not old else ''))
    tmp = tempfile.mkdtemp()
    got = []
    try:
        for i, (out, mid) in enumerate(sorted(todo.items())):
            kind = out.rsplit('.', 1)[1]
            try:
                m = await client.get_messages(None, ids=mid)
            except errors.FloodWaitError as e:
                log('Telegram asks to wait %d s - stopping, the next run continues' % e.seconds)
                break
            if not m or not m.media:
                log('WARNING: message %d not found or has no media (%s)' % (mid, out))
                continue
            is_video = bool(m.video or m.gif or (m.document and (m.document.mime_type or '').startswith('video/')))
            is_photo = bool(m.photo or (m.document and (m.document.mime_type or '').startswith('image/')))
            if (kind == 'mp4' and not is_video) or (kind == 'jpg' and not is_photo):
                log('WARNING: message %d has no %s (%s)' % (mid, 'video' if kind == 'mp4' else 'photo', out))
                continue
            log('message %d -> %s (%.1f MB)' % (mid, out, ((m.file.size if m.file else 0) or 0) / 1048576))
            try:
                src = await client.download_media(m, file=os.path.join(tmp, 'in%d' % i))
            except errors.FloodWaitError as e:
                log('Telegram asks to wait %d s - stopping, the next run continues' % e.seconds)
                break
            got.append((src, out, kind))
    finally:
        await client.disconnect()
    for src, out, kind in got:
        os.makedirs(os.path.dirname(out), exist_ok=True)
        try:
            if kind == 'jpg':
                encode_photo(src, out)
            else:
                n = encode_video(src, out, 1280, 28)
                if n > LIMIT:
                    n = encode_video(src, out, 854, 30)
                if n > LIMIT:
                    os.remove(out)
                    log('WARNING: %s still %.0f MB after re-encoding - skipped' % (out, n / 1048576))
                    continue
            log('wrote %s (%.1f MB)' % (out, os.path.getsize(out) / 1048576))
        except subprocess.CalledProcessError as e:
            log('WARNING: could not convert %s: %s' % (out, e))


asyncio.run(main())
