"""Copy the media of messages forwarded to the Telegram inbox bot into media/tg/.

Runs in GitHub Actions (workflow tg-video.yml), started by the site editor's Telegram inbox:
a browser cannot download Telegram files (no CORS on api.telegram.org/file) and the Bot API stops at 20 MB.
The bot logs in over MTProto (api_id/api_hash + bot token; downloads up to 2 GB), reads each message the
owner forwarded to it (by message id in the bot's private chat) and writes:
  videos -> MP4, at most 720p H.264 (480p if still over 95 MB)
  photos -> JPEG, at most 1600 px wide

Environment: TG_API_ID, TG_API_HASH, TG_BOT_TOKEN (repository secrets);
ITEMS = "msgid:media/tg/name.mp4;msgid:media/tg/name.jpg" (workflow input).
"""
import asyncio, os, re, subprocess, sys, tempfile

LIMIT = 95 * 1024 * 1024
ITEM_RE = re.compile(r'(\d{1,12}):(media/tg/[A-Za-z0-9_-]{1,80}\.(mp4|jpg))')


def fail(msg):
    print('ERROR: ' + msg)
    sys.exit(1)


def ff(args):
    subprocess.run(['ffmpeg', '-v', 'error', '-y'] + args, check=True)


def encode_video(src, dst, width, crf):
    ff(['-i', src, '-map', '0:v:0', '-map', '0:a:0?', '-vf', "scale='min(%d,iw)':-2" % width,
        '-c:v', 'libx264', '-preset', 'veryfast', '-crf', str(crf), '-pix_fmt', 'yuv420p',
        '-c:a', 'aac', '-b:a', '96k', '-movflags', '+faststart', dst])
    return os.path.getsize(dst)


def encode_photo(src, dst):
    ff(['-i', src, '-vf', "scale='min(1600,iw)':-2", '-q:v', '4', '-frames:v', '1', dst])


def parse_items(raw):
    items = []
    for part in (raw or '').split(';'):
        part = part.strip()
        if not part:
            continue
        m = ITEM_RE.fullmatch(part)
        if not m:
            fail('bad item: ' + part[:60])
        items.append((int(m.group(1)), m.group(2), m.group(3)))
    if not items or len(items) > 20:
        fail('need 1 to 20 items')
    return items


async def main():
    for k in ('TG_API_ID', 'TG_API_HASH', 'TG_BOT_TOKEN'):
        if not os.environ.get(k):
            fail('secret %s is missing - add it under Settings > Secrets and variables > Actions' % k)
    items = parse_items(os.environ.get('ITEMS', ''))
    from telethon import TelegramClient
    from telethon.sessions import StringSession
    client = TelegramClient(StringSession(), int(os.environ['TG_API_ID']), os.environ['TG_API_HASH'], receive_updates=False)
    await client.start(bot_token=os.environ['TG_BOT_TOKEN'])
    tmp = tempfile.mkdtemp()
    got = []
    try:
        for i, (mid, out, kind) in enumerate(items):
            m = await client.get_messages(None, ids=mid)
            if not m or not m.media:
                print('WARNING: message %d not found or has no media' % mid)
                continue
            is_video = bool(m.video or m.gif or (m.document and (m.document.mime_type or '').startswith('video/')))
            if kind == 'mp4' and not is_video:
                print('WARNING: message %d has no video' % mid)
                continue
            if kind == 'jpg' and not m.photo and not (m.document and (m.document.mime_type or '').startswith('image/')):
                print('WARNING: message %d has no photo' % mid)
                continue
            size = m.file.size if m.file else 0
            print('message %d: %s, %.1f MB' % (mid, kind, (size or 0) / 1048576))
            src = await client.download_media(m, file=os.path.join(tmp, 'in%d' % i))
            got.append((src, out, kind))
    finally:
        await client.disconnect()
    done = 0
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
                    print('WARNING: %s still %.0f MB after re-encoding - skipped' % (out, n / 1048576))
                    continue
            print('wrote %s (%.1f MB)' % (out, os.path.getsize(out) / 1048576))
            done += 1
        except subprocess.CalledProcessError as e:
            print('WARNING: could not convert %s: %s' % (out, e))
    if not done:
        fail('nothing was copied')


asyncio.run(main())
