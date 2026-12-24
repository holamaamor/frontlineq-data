#!/usr/bin/env python3
"""HIRESCOVER-v2: a video's cover picked from the video itself when the stored one is bad (black, a flat title/logo card,
tiny or blurry). Several frames are read from the video (byte-range seeks, no full download), each is scored for
brightness, contrast, how much of it is one flat colour, and sharpness; the best one is saved at <= 1280 px.
The stored cover is only replaced when a frame clearly beats it."""
import subprocess, tempfile, os, math, json, sys
import cv2, numpy as np

MAX_SIDE = 1280

def duration(url):
    r = subprocess.run(['ffprobe', '-v', 'error', '-show_entries', 'format=duration', '-of', 'csv=p=0', url],
                       capture_output=True, text=True, timeout=90)
    try: return float(r.stdout.strip().split('\n')[0])
    except Exception: return 0.0

def grab(url, t, out):
    subprocess.run(['ffmpeg', '-v', 'error', '-y', '-ss', '%.2f' % t, '-i', url, '-frames:v', '1', '-vf',
                    "scale='if(gt(iw,ih),min(%d,iw),-2)':'if(gt(iw,ih),-2,min(%d,ih))'" % (MAX_SIDE, MAX_SIDE),
                    '-q:v', '2', out], capture_output=True, timeout=90)
    return os.path.exists(out) and os.path.getsize(out) > 0

def score(path):
    im = cv2.imread(path, cv2.IMREAD_GRAYSCALE)
    if im is None: return None
    h, w = im.shape
    sm = cv2.resize(im, (320, max(1, int(320 * h / w))), interpolation=cv2.INTER_AREA)
    m, s = float(sm.mean()), float(sm.std())
    med = float(np.median(sm))
    flat = float((np.abs(sm.astype(np.int16) - med) <= 10).mean())       # share of one flat colour (cards, black)
    lap = float(cv2.Laplacian(sm, cv2.CV_64F).var())                      # sharpness / detail
    ok = 38 <= m <= 225 and s >= 24 and flat <= 0.55 and lap >= 40
    sc = math.log1p(lap) + 0.03 * min(s, 70) - 2.5 * max(0.0, flat - 0.30)
    return {'mean': round(m), 'sd': round(s), 'flat': round(flat, 2), 'lap': round(lap), 'ok': ok, 'score': round(sc, 3), 'w': w, 'h': h}

def best_frame(url, out):
    d = duration(url)
    if d <= 0: return None, 'no duration'
    ts = [1.0, 2.5, 4.0, 6.0, 9.0] + [d * f for f in (0.15, 0.3, 0.45, 0.6, 0.72)]
    ts = sorted({round(min(max(0.3, t), max(0.3, d - 0.6)), 1) for t in ts})
    best = None
    with tempfile.TemporaryDirectory() as tmp:
        for i, t in enumerate(ts):
            f = os.path.join(tmp, 'f%02d.jpg' % i)
            if not grab(url, t, f): continue
            sc = score(f)
            if sc and t < 2.5: sc['score'] -= 0.4          # the first seconds are mostly intro cards
            if sc and sc['ok'] and (best is None or sc['score'] > best[0]['score']):
                best = (sc, f, t)
        if not best: return None, 'no good frame in %d tries' % len(ts)
        im = cv2.imread(best[1])
        cv2.imwrite(out, im, [cv2.IMWRITE_JPEG_QUALITY, 82, cv2.IMWRITE_JPEG_PROGRESSIVE, 1])
    return best[0], 't=%.1fs' % best[2]

if __name__ == '__main__':
    print(best_frame(sys.argv[1], sys.argv[2]))
