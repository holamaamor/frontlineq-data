#!/usr/bin/env python3
"""HIRESCOVER-v1: a video's cover at full resolution, still Telegram's own picture.

Telegram keeps only a small thumbnail with a video (<= 320 px) unless the post has its own cover image. That
thumbnail is a frame of the video, so the same frame is looked up in the first seconds of the video file and saved
at the video's resolution (<= 1280 px) in place of the small one. Only a frame that really matches the thumbnail is
used (correlation >= MIN_CORR on a 48x48 grey image, or >= EARLY_CORR for a frame of the first 1.5 s); otherwise the cover is left as it is — a post's own cover
image (not a frame of the video) is never replaced.

Library: better_cover(video_path, cover_path) -> (replaced: bool, info: str)
CLI:     python3 tools/hires_cover.py --scan data.json [--limit N] [--dry]
         every video in data.json whose cover is a small file in media/ (release videos are read from their
         release asset, inbox videos from media/tg/<name>.mp4) gets the larger cover in place (same file name).
"""
import argparse, json, os, re, subprocess, sys, tempfile
from urllib.parse import unquote

from PIL import Image

MIN_CORR = 0.90
EARLY_CORR = 0.80   # a frame of the first 1.5 s (Telegram takes its thumbnail there; motion lowers the match)
SMALL = 480          # covers whose longer side is at most this are worth replacing
MAX_SIDE = 1280
SECS = 5
RAW = 'https://raw.githubusercontent.com/holamaamor/frontlineq-data/main/'
REL = re.compile(r'^https://github\.com/holamaamor/frontlineq-data/releases/download/(tgv-\d{4}-\d{2})/([A-Za-z0-9_.-]+\.mp4)$')


def _grey(im, n=48):
    im = im.convert('L').resize((n, n), Image.BILINEAR)
    px = list(im.tobytes())
    m = sum(px) / len(px)
    d = [p - m for p in px]
    s = sum(x * x for x in d) ** 0.5 or 1.0
    return [x / s for x in d]


def _corr(a, b):
    return sum(x * y for x, y in zip(a, b))


def better_cover(video, cover, min_corr=MIN_CORR, secs=SECS, dry=False):
    try:
        th = Image.open(cover)
        tw, thh = th.size
    except Exception as ex:
        return False, 'cover unreadable: %s' % ex
    if max(tw, thh) > SMALL:
        return False, 'cover already %dx%d' % (tw, thh)
    tg = _grey(th)
    with tempfile.TemporaryDirectory() as tmp:
        r = subprocess.run(['ffmpeg', '-v', 'error', '-y', '-t', str(secs), '-i', video, '-vf',
                            "fps=10,scale='min(%d,iw)':-2" % MAX_SIDE, '-q:v', '2', os.path.join(tmp, 'f%03d.jpg')],
                           capture_output=True)
        frames = sorted(f for f in os.listdir(tmp) if f.endswith('.jpg'))
        if not frames:
            return False, 'no frames (%s)' % r.stderr.decode(errors='replace')[-120:].strip()
        best, bf = -2.0, None
        for f in frames:
            try:
                c = _corr(tg, _grey(Image.open(os.path.join(tmp, f))))
            except Exception:
                continue
            if c > best:
                best, bf = c, f
        early = bf is not None and int(re.sub(r'\D', '', bf) or 99) <= 15   # within the first 1.5 s
        if bf is None or not (best >= min_corr or (early and best >= EARLY_CORR)):
            return False, 'no matching frame (best %.2f)' % best
        im = Image.open(os.path.join(tmp, bf)).convert('RGB')
        im.thumbnail((MAX_SIDE, MAX_SIDE))
        if max(im.size) <= max(tw, thh):
            return False, 'video is not larger than the cover'
        if not dry:
            im.save(cover + '.tmp.jpg', 'JPEG', quality=85, optimize=True, progressive=True)
            os.replace(cover + '.tmp.jpg', cover)
        return True, '%dx%d -> %dx%d (frame %s, corr %.3f)' % (tw, thh, im.size[0], im.size[1], bf, best)


def _local(url):
    u = unquote(url or '')
    if u.startswith(RAW):
        p = u[len(RAW):].split('?')[0].split('#')[0]
        if re.fullmatch(r'media/[A-Za-z0-9_./-]+', p) and '..' not in p:
            return p
    return ''


def scan(data_path, limit=0, dry=False):
    d = json.load(open(data_path, encoding='utf-8'))
    jobs = {}
    for e in d.get('events') or []:
        for m in e.get('media') or []:
            if not isinstance(m, str):
                continue
            base = m.split('#')[0]
            cover = ''
            if '#flvposter=' in m:
                cover = _local(m.split('#flvposter=', 1)[1])
            elif re.search(r'/media/tg/[A-Za-z0-9_-]+\.mp4$', base):
                cover = _local(re.sub(r'\.mp4$', '-t.jpg', base))
            if not cover or not os.path.exists(cover):
                continue
            try:
                if max(Image.open(cover).size) > SMALL:
                    continue
            except Exception:
                continue
            jobs.setdefault(cover, base)
    print('covers to improve: %d' % len(jobs), flush=True)
    done = kept = 0
    for n, (cover, base) in enumerate(sorted(jobs.items())):
        if limit and n >= limit:
            break
        with tempfile.TemporaryDirectory() as tmp:
            video = _local(base)
            if video and not os.path.exists(video):
                video = ''
            if not video:
                mr = REL.match(base)
                if not mr:
                    print('skip %s: video not reachable (%s)' % (cover, base[:80]), flush=True); kept += 1; continue
                video = os.path.join(tmp, 'v.mp4')
                subprocess.run(['curl', '-sL', '--max-time', '120', '-r', '0-12000000', '-o', video, base])
                if not os.path.exists(video) or os.path.getsize(video) < 10000:
                    print('skip %s: download failed' % cover, flush=True); kept += 1; continue
            ok, info = better_cover(video, cover, dry=dry)
            print(('OK   ' if ok else 'keep ') + cover + ': ' + info, flush=True)
            done += ok; kept += (not ok)
    print('done: %d improved, %d kept' % (done, kept))


if __name__ == '__main__':
    ap = argparse.ArgumentParser()
    ap.add_argument('--scan')
    ap.add_argument('--limit', type=int, default=0)
    ap.add_argument('--dry', action='store_true')
    a = ap.parse_args()
    if a.scan:
        scan(a.scan, a.limit, a.dry)
