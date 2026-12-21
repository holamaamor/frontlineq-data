"""CDNROUTE-v1 — copy the data repository and its release videos into Cloudflare R2 (bucket frontlines-media),
where the frontlines-media Worker serves them (cloudflare/media/worker.js). GitHub stays the source of truth;
the site's service worker reads from R2 and falls back to GitHub when a file is not there yet.

  python3 tools/r2_sync.py videos            release assets tgv-*/<name> → v/<tag>/<name> (only the missing ones)
  python3 tools/r2_sync.py files --all       every data file of this checkout whose size/MD5 differs in R2
  python3 tools/r2_sync.py files             files changed on main since the last sync (GitHub compare API),
                                             read at the exact commit; removed files are removed from R2;
                                             exit code 3 = too much changed / no sync point → run --all
Options: --budget MIN (stop taking new work after MIN minutes, default 50) · --dry-run

Environment: R2_ACCOUNT_ID, R2_ACCESS_KEY_ID, R2_SECRET_ACCESS_KEY (GitHub secrets), R2_BUCKET (default
frontlines-media), GITHUB_TOKEN, GITHUB_REPOSITORY (default holamaamor/frontlineq-data)."""
import hashlib, json, os, sys, tempfile, time
import requests

REPO = os.environ.get('GITHUB_REPOSITORY', 'holamaamor/frontlineq-data')
API = 'https://api.github.com/repos/' + REPO
BUCKET = os.environ.get('R2_BUCKET', 'frontlines-media')
SHA_KEY = '_sync/files.sha'
SKIP_DIRS = ('.git/', '.github/', 'tools/', 'state/', 'tests/', 'cloudflare/')
SKIP_FILES = {'README.md', 'notes.md'}
TYPES = {'mp4': 'video/mp4', 'webm': 'video/webm', 'jpg': 'image/jpeg', 'jpeg': 'image/jpeg', 'png': 'image/png',
         'webp': 'image/webp', 'gif': 'image/gif', 'svg': 'image/svg+xml', 'json': 'application/json; charset=utf-8',
         'geojson': 'application/geo+json', 'txt': 'text/plain; charset=utf-8', 'csv': 'text/csv; charset=utf-8',
         'pdf': 'application/pdf', 'md': 'text/markdown; charset=utf-8', 'html': 'text/html; charset=utf-8'}
dry = '--dry-run' in sys.argv
budget = 50.0
if '--budget' in sys.argv:
    budget = float(sys.argv[sys.argv.index('--budget') + 1])
T0 = time.time()


def log(*a):
    print(*a, flush=True)


def out_of_time():
    return time.time() - T0 > budget * 60


def gh(method, url, **kw):
    h = kw.pop('headers', {})
    h.setdefault('Accept', 'application/vnd.github+json')
    if os.environ.get('GITHUB_TOKEN'):
        h['Authorization'] = 'Bearer ' + os.environ['GITHUB_TOKEN']
    for a in range(4):
        r = requests.request(method, url, headers=h, timeout=120, **kw)
        if r.status_code in (500, 502, 503, 504) or (r.status_code == 403 and 'rate limit' in r.text.lower()):
            time.sleep(5 * (a + 1))
            continue
        return r
    return r


def s3():
    import boto3
    from botocore.config import Config
    acct = os.environ['R2_ACCOUNT_ID'].strip()
    return boto3.client('s3', endpoint_url='https://%s.r2.cloudflarestorage.com' % acct, region_name='auto',
                        aws_access_key_id=os.environ['R2_ACCESS_KEY_ID'].strip(),
                        aws_secret_access_key=os.environ['R2_SECRET_ACCESS_KEY'].strip(),
                        config=Config(retries={'max_attempts': 6, 'mode': 'standard'}, s3={'addressing_style': 'path'}))


def listing(c, prefix=''):
    """key -> (size, etag-without-quotes)"""
    out, token = {}, None
    while True:
        kw = {'Bucket': BUCKET, 'Prefix': prefix, 'MaxKeys': 1000}
        if token:
            kw['ContinuationToken'] = token
        r = c.list_objects_v2(**kw)
        for o in r.get('Contents', []):
            out[o['Key']] = (o['Size'], o.get('ETag', '').strip('"'))
        if not r.get('IsTruncated'):
            return out
        token = r['NextContinuationToken']


def ctype(key):
    return TYPES.get(key.rsplit('.', 1)[-1].lower(), 'application/octet-stream')


def put_file(c, path, key):
    if dry:
        log('  would upload', key)
        return
    from boto3.s3.transfer import TransferConfig
    c.upload_file(path, BUCKET, key, ExtraArgs={'ContentType': ctype(key)},
                  Config=TransferConfig(multipart_threshold=64 * 1024 * 1024, multipart_chunksize=32 * 1024 * 1024))


def put_bytes(c, data, key):
    if dry:
        log('  would upload', key, len(data))
        return
    c.put_object(Bucket=BUCKET, Key=key, Body=data, ContentType=ctype(key))


def wanted(path):
    path = path.replace('\\', '/')
    return not path.startswith(SKIP_DIRS) and path not in SKIP_FILES and not path.endswith(('.py', '.pyc'))


# ---------------------------------------------------------------------------------------------- videos
def videos(c):
    have = listing(c, 'v/')
    log('R2 has %d release copies' % len(have))
    rels, page = [], 1
    while True:
        r = gh('GET', API + '/releases?per_page=100&page=%d' % page)
        if r.status_code != 200 or not r.json():
            break
        rels += [x for x in r.json() if x['tag_name'].startswith('tgv-')]
        page += 1
    todo = []
    for rel in rels:
        assets, page = [], 1
        while True:
            r = gh('GET', API + '/releases/%d/assets?per_page=100&page=%d' % (rel['id'], page))
            if r.status_code != 200 or not r.json():
                break
            assets += r.json()
            page += 1
        for a in assets:
            if a['name'].startswith('hd-'):
                continue                       # REQ1080-v1: a 1080p copy waiting for its final name
            key = 'v/%s/%s' % (rel['tag_name'], a['name'])
            if key not in have or have[key][0] != a['size']:
                todo.append((key, a))
    log('%d videos to copy' % len(todo))
    done = failed = 0
    for key, a in sorted(todo, key=lambda x: x[0]):
        if out_of_time():
            log('time budget used — %d left for the next run' % (len(todo) - done - failed))
            break
        try:
            with tempfile.TemporaryDirectory() as tmp:
                p = os.path.join(tmp, 'f')
                with gh('GET', API + '/releases/assets/%d' % a['id'], headers={'Accept': 'application/octet-stream'},
                        stream=True, allow_redirects=True) as r:
                    if r.status_code != 200:
                        raise RuntimeError('download HTTP %d' % r.status_code)
                    with open(p, 'wb') as f:
                        for chunk in r.iter_content(1 << 20):
                            f.write(chunk)
                if os.path.getsize(p) != a['size']:
                    raise RuntimeError('short download')
                put_file(c, p, key)
            done += 1
            if done % 50 == 0:
                log('  %d copied (%s)' % (done, key))
        except Exception as ex:
            failed += 1
            log('  FAILED %s: %s' % (key, str(ex)[:200]))
    log('videos: %d copied, %d failed' % (done, failed))
    return failed == 0


# ---------------------------------------------------------------------------------------------- files
def md5(path):
    h = hashlib.md5()
    with open(path, 'rb') as f:
        for chunk in iter(lambda: f.read(1 << 20), b''):
            h.update(chunk)
    return h.hexdigest()


def head_sha():
    r = gh('GET', API + '/commits/main')
    r.raise_for_status()
    return r.json()['sha']


def files_all(c):
    have = listing(c)
    local = []
    for root, dirs, files in os.walk('.'):
        dirs[:] = [d for d in dirs if not (os.path.relpath(os.path.join(root, d), '.').replace('\\', '/') + '/').startswith(SKIP_DIRS)]
        for f in files:
            rel = os.path.relpath(os.path.join(root, f), '.').replace('\\', '/')
            if wanted(rel):
                local.append(rel)
    log('%d data files in the checkout, %d objects in R2' % (len(local), len(have)))
    done = failed = 0
    for rel in sorted(local):
        if out_of_time():
            log('time budget used — run again for the rest')
            return False
        size = os.path.getsize(rel)
        old = have.get(rel)
        if old and old[0] == size and ('-' in old[1] or old[1] == md5(rel)):   # multipart ETags carry a '-'
            continue
        try:
            put_file(c, rel, rel)
            done += 1
        except Exception as ex:
            failed += 1
            log('  FAILED %s: %s' % (rel, str(ex)[:200]))
    sha = os.popen('git rev-parse HEAD 2>/dev/null').read().strip()
    if sha and not failed and not dry:
        put_bytes(c, sha.encode(), SHA_KEY)
    log('files: %d uploaded, %d failed, synced at %s' % (done, failed, sha[:10] or '?'))
    return failed == 0


def files_changed(c):
    try:
        last = c.get_object(Bucket=BUCKET, Key=SHA_KEY)['Body'].read().decode().strip()
    except Exception:
        log('no sync point in R2 yet — a full sync is needed')
        return 'full'
    head = head_sha()
    if head == last:
        log('files: nothing new since %s' % head[:10])
        return True
    changed, removed = {}, set()
    r = gh('GET', API + '/compare/%s...%s?per_page=1' % (last, head))   # the file list comes whole on page 1 (max 300)
    if r.status_code != 200:
        log('compare failed (HTTP %d) — a full sync is needed' % r.status_code)
        return 'full'
    files = r.json().get('files', [])
    if len(files) >= 300:
        log('300+ files changed — a full sync is needed')
        return 'full'
    for f in files:
        if f['status'] == 'removed':
            removed.add(f['filename'])
        else:
            if f['status'] == 'renamed' and f.get('previous_filename'):
                removed.add(f['previous_filename'])
            changed[f['filename']] = f
    changed = {k: v for k, v in changed.items() if wanted(k)}
    removed = {k for k in removed if wanted(k) and k not in changed}
    log('%d changed, %d removed since %s' % (len(changed), len(removed), last[:10]))
    failed = 0
    for path in sorted(changed):
        try:
            r = gh('GET', API + '/contents/%s?ref=%s' % (requests.utils.quote(path), head),
                   headers={'Accept': 'application/vnd.github.raw'})
            if r.status_code != 200:
                raise RuntimeError('HTTP %d' % r.status_code)
            put_bytes(c, r.content, path)
        except Exception as ex:
            failed += 1
            log('  FAILED %s: %s' % (path, str(ex)[:200]))
    for path in sorted(removed):
        if not dry:
            try:
                c.delete_object(Bucket=BUCKET, Key=path)
            except Exception as ex:
                log('  could not remove %s: %s' % (path, ex))
    if not failed and not dry:
        put_bytes(c, head.encode(), SHA_KEY)
    log('files: %d uploaded, %d failed, synced at %s' % (len(changed) - failed, failed, head[:10]))
    return failed == 0


def main():
    if len(sys.argv) < 2 or sys.argv[1] not in ('videos', 'files'):
        print(__doc__)
        sys.exit(2)
    missing = [k for k in ('R2_ACCOUNT_ID', 'R2_ACCESS_KEY_ID', 'R2_SECRET_ACCESS_KEY') if not os.environ.get(k)]
    if missing:
        log('R2 is not set up yet (missing ' + ', '.join(missing) + ') — nothing to do')
        sys.exit(0)
    c = s3()
    if sys.argv[1] == 'videos':
        ok = videos(c)
    elif '--all' in sys.argv:
        ok = files_all(c)
    else:
        ok = files_changed(c)
        if ok == 'full':
            sys.exit(3)                                   # the workflow then checks the repository out and runs --all
    sys.exit(0 if ok else 1)


if __name__ == '__main__':
    main()
