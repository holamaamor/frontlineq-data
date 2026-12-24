#!/usr/bin/env python3
"""ÖZKAPAK (HIRESCOVER-v2): keep each video's OWN cover — the picture its original post shows — but sharp.
Telegram keeps only a small thumbnail of a video's cover (<= 320 px; many archived copies were blown up from it).
That thumbnail is a frame of the video, so the same frame is found in the first seconds of the (now 1080p) video
and saved at <= 1280 px. Nothing is changed when no frame clearly matches (e.g. a post's own designed cover image)."""
import subprocess, tempfile, os, sys, glob
import cv2, numpy as np

MAX_SIDE = 1280
SECS = 8
MIN_CORR, EARLY_CORR = 0.90, 0.80

def vec(img, n=48):
    g = cv2.resize(cv2.cvtColor(img, cv2.COLOR_BGR2GRAY) if img.ndim == 3 else img, (n, n), interpolation=cv2.INTER_AREA).astype(np.float32)
    g -= g.mean(); s = float(np.sqrt((g * g).sum())) or 1.0
    return (g / s).ravel(), float(img.std())

def find_time(video, cover_path, fps=2):
    """The time of the frame that best matches the cover anywhere in the video (low-res scan), or (corr, None)."""
    cov = cv2.imread(cover_path)
    if cov is None: return -2.0, None
    cv_, _ = vec(cov)
    p = subprocess.Popen(['ffmpeg', '-v', 'error', '-i', video, '-vf', 'fps=%d,scale=96:54' % fps, '-pix_fmt', 'gray',
                          '-f', 'rawvideo', '-'], stdout=subprocess.PIPE)
    best, i = (-2.0, None), 0
    while True:
        buf = p.stdout.read(96 * 54)
        if len(buf) < 96 * 54: break
        g = np.frombuffer(buf, np.uint8).reshape(54, 96)
        v, _ = vec(g)
        c = float((v * cv_).sum())
        if c > best[0]: best = (c, i / fps)
        i += 1
    p.wait()
    return best

def grab_at(video, t, out):
    subprocess.run(['ffmpeg', '-v', 'error', '-y', '-ss', '%.2f' % max(0, t - 0.6), '-i', video, '-t', '1.2', '-vf',
                    "fps=10,scale='if(gt(iw,ih),min(%d,iw),-2)':'if(gt(iw,ih),-2,min(%d,ih))'" % (MAX_SIDE, MAX_SIDE),
                    '-q:v', '2', out], capture_output=True, timeout=120)

def match_frame(video, cover_path, out, secs=SECS):
    cov = cv2.imread(cover_path)
    if cov is None: return None, 'cover unreadable'
    cv_, csd = vec(cov)
    ch, cw = cov.shape[:2]
    with tempfile.TemporaryDirectory() as tmp:
        r = subprocess.run(['ffmpeg', '-v', 'error', '-y', '-t', str(secs), '-i', video, '-vf',
                            "fps=10,scale='if(gt(iw,ih),min(%d,iw),-2)':'if(gt(iw,ih),-2,min(%d,ih))'" % (MAX_SIDE, MAX_SIDE),
                            '-q:v', '2', os.path.join(tmp, 'f%03d.jpg')], capture_output=True, timeout=240)
        frames = sorted(glob.glob(os.path.join(tmp, 'f*.jpg')))
        if not frames: return None, 'no frames: ' + r.stderr.decode(errors='replace')[-100:].strip()
        best = (-2.0, None, 0)
        for i, f in enumerate(frames):
            im = cv2.imread(f)
            if im is None: continue
            fh, fw = im.shape[:2]
            if abs(fw / fh - cw / ch) > 0.08: continue           # another shape: not this cover
            v, _ = vec(im)
            c = float((v * cv_).sum())
            if c > best[0]: best = (c, f, i / 10.0)
        c, f, t = best
        if f is None: return None, 'aspect differs'
        if csd < 6:                                             # an almost uniform cover (all black): any match is noise
            return None, 'cover is one flat colour (corr %.2f)' % c
        if not (c >= MIN_CORR or (t <= 1.5 and c >= EARLY_CORR)):
            return None, 'no matching frame (best %.2f at %.1fs)' % (c, t)
        im = cv2.imread(f)
        cv2.imwrite(out, im, [cv2.IMWRITE_JPEG_QUALITY, 85, cv2.IMWRITE_JPEG_PROGRESSIVE, 1])
        return {'corr': round(c, 3), 't': t, 'w': im.shape[1], 'h': im.shape[0]}, 'matched'

if __name__ == '__main__':
    print(match_frame(sys.argv[1], sys.argv[2], sys.argv[3]))
