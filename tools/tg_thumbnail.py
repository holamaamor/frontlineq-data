#!/usr/bin/env python3
"""FrontLineQ thumbnail archive. Run from the frontlineq-data root.
Only public Telegram post URLs or existing media/tg videos are accepted.
No bot token, no private message downloads, no changes to records unless --repair.
"""
import argparse, io, json, os, re, subprocess, tempfile, time
from pathlib import Path
from urllib.parse import urlsplit, urljoin, unquote, quote
import requests
from bs4 import BeautifulSoup
from PIL import Image, ImageOps

ROOT=Path.cwd().resolve(); MEDIA=ROOT/'media/tg'; DATA=ROOT/'data.json'
POST=re.compile(r'https?://(?:t\.me|telegram\.me)/(?:s/)?(?!(?:c|joinchat)/)([A-Za-z0-9_]+)/([0-9]+)(?:[/?#].*)?$',re.I)
NAME=re.compile(r'link-([a-z0-9_]+)-([0-9]+)-(cover|image)-([0-9]+)\.jpg$',re.I)
VIDEO=re.compile(r'media/tg/[A-Za-z0-9_-]+\.(mp4|webm|mov|m4v)$',re.I)
REPO=os.environ.get('GITHUB_REPOSITORY','holamaamor/frontlineq-data')
BRANCH=os.environ.get('GITHUB_REF_NAME','main')
RAW=f'https://raw.githubusercontent.com/{REPO}/{quote(BRANCH,safe="")}/'
SESSION=requests.Session(); SESSION.headers.update({'User-Agent':'FrontLineQ thumbnail archiver/1.0'})
Image.MAX_IMAGE_PIXELS=40_000_000

def post_parts(url):
    m=POST.fullmatch(url or '')
    if not m: raise ValueError('Expected a public Telegram post URL')
    return m[1].lower(),m[2]

def allowed(url):
    u=urlsplit(url); h=(u.hostname or '').lower()
    return u.scheme=='https' and not u.username and not u.password and u.port in (None,443) and (h=='t.me' or any(h==d or h.endswith('.'+d) for d in ('telegram.org','telegram-cdn.org','cdn-telegram.org','telesco.pe','telegram.me')))

def get(url, limit):
    for attempt in range(3):
        try:
            u=url
            for _ in range(5):
                if not allowed(u): raise ValueError('Non-Telegram URL rejected')
                with SESSION.get(u,timeout=(8,20),stream=True,allow_redirects=False) as r:
                    if r.is_redirect:
                        u=urljoin(u,r.headers['Location']); continue
                    r.raise_for_status(); data=bytearray()
                    for block in r.iter_content(65536):
                        data.extend(block)
                        if len(data)>limit: raise ValueError('Response too large')
                    return bytes(data)
            raise ValueError('Too many redirects')
        except (requests.RequestException,ValueError) as e:
            if attempt==2: raise
            time.sleep(2**attempt)

def asset_url(value):
    if not value or not value.strip():return ''
    url=urljoin('https://t.me/',value.strip())
    return url if allowed(url) else ''

def bg(el):
    if not el:return ''
    m=re.search(r'url\(\s*([\'\"]?)(.*?)\1\s*\)',el.get('style',''))
    return asset_url(m[2]) if m else ''

def cover_slots(root):
    # Each player owns a single slot, even without a downloadable video.
    players=['tgme_widget_message_video_player','tgme_widget_message_roundvideo_player']
    thumbs=['tgme_widget_message_video_thumb','tgme_widget_message_roundvideo_thumb']
    selector=', '.join(['.'+c for c in players+thumbs]+['video'])
    for el in root.select(selector):
        if el.find_parent(class_=players):continue
        thumb=el if any(c in el.get('class',[]) for c in thumbs) else el.find(class_=thumbs)
        video=el if el.name=='video' else el.find('video')
        yield bg(thumb) or (asset_url(video.get('poster')) if video else '')

def post_images(post, kind):
    ch,mid=post_parts(post); url=f'https://t.me/{ch}/{mid}?embed=1&mode=tme'
    soup=BeautifulSoup(get(url,3_000_000),'html.parser')
    root=soup.select_one('.tgme_widget_message')
    if not root:raise ValueError('Post unavailable or not public')
    # Match the editor's one-based DOM positions. Empty slots must not shift later photos.
    photos=[bg(x) for x in root.select('.tgme_widget_message_photo_wrap')]
    if kind=='image':return photos
    urls=list(cover_slots(root))
    # If a single video is missing its thumb, check the public post like the editor.
    # Do not pick a channel avatar from a text-only post or guess between album items.
    if (urls==[''] or (not urls and root.select_one('.message_media_not_supported'))) and not any(photos):
        page=BeautifulSoup(get(f'https://t.me/{ch}/{mid}',3_000_000),'html.parser')
        og=page.select_one('meta[property="og:image"],meta[name="og:image"]')
        urls=[asset_url(og.get('content')) if og else '']
    # If the browser couldn't inspect a photo-only post, its card needs a generic preview.
    return urls or [next(filter(None,photos),'')]

def public_url(post, kind, slot, urls=None):
    if urls is None:urls=post_images(post,kind)
    if not 1<=slot<=len(urls) or not urls[slot-1]:raise ValueError('Requested image/cover is unavailable')
    return urls[slot-1]

def write_jpeg(raw,path):
    with Image.open(io.BytesIO(raw)) as im:
        im=ImageOps.exif_transpose(im); im.thumbnail((1280,1280)); im=im.convert('RGB')
        path.parent.mkdir(parents=True,exist_ok=True)
        fd,tmp=tempfile.mkstemp(dir=path.parent,suffix='.jpg');os.close(fd)
        try:im.save(tmp,format='JPEG',quality=78,optimize=True);os.replace(tmp,path)
        finally:
            if os.path.exists(tmp):os.unlink(tmp)

def archive(post,kind,slot,urls=None):
    ch,mid=post_parts(post)
    if kind not in ('cover','image') or not 1<=slot<=100:raise ValueError('Invalid kind/slot')
    path=MEDIA/f'link-{ch}-{mid}-{kind}-{slot}.jpg'
    if not path.exists():write_jpeg(get(public_url(post,kind,slot,urls),20_000_000),path)
    print('Ready:',path.relative_to(ROOT));return path

def archive_slots(post,kind,slot_list):
    """Accept the original numeric input or a comma-separated album in one run."""
    if not re.fullmatch(r'[0-9]{1,3}(?:,[0-9]{1,3}){0,99}',slot_list):
        raise ValueError('Invalid slots')
    slots=list(dict.fromkeys(int(n) for n in slot_list.split(',')))
    if not all(1<=n<=100 for n in slots):raise ValueError('Invalid slot')
    if len(slots)==1:return archive(post,kind,slots[0])
    urls=post_images(post,kind)
    ready=0
    for n in slots:
        try:
            archive(post,kind,n,urls)
            ready+=1
        except (ValueError, OSError, requests.RequestException) as exc:
            # Keep successful photos. The scheduled scan will retry the missing ones.
            print('Unavailable:',kind,n,type(exc).__name__)
    if not ready:raise ValueError('No requested images were available')

def video_cover(rel):
    if not VIDEO.fullmatch(rel):raise ValueError('Invalid archive video path')
    p=ROOT/rel; out=p.with_name(p.stem+'_poster.jpg')
    if out.exists():return out
    if not p.is_file():raise FileNotFoundError('Video not yet archived: '+rel)
    out.parent.mkdir(parents=True,exist_ok=True)
    with tempfile.TemporaryDirectory() as tmp:
        frame=Path(tmp)/'frame.jpg'
        subprocess.run(['ffmpeg','-hide_banner','-loglevel','error','-nostdin','-i',str(p),'-frames:v','1','-vf',"scale='min(1280,iw)':-2",'-y',str(frame)],check=True,timeout=90)
        write_jpeg(frame.read_bytes(),out)
    print('Ready:',out.relative_to(ROOT));return out

def iter_media(obj):
    if isinstance(obj,dict):
        for k,v in obj.items():
            if k in ('media','geoMedia') and isinstance(v,list):yield v
            else:yield from iter_media(v)
    elif isinstance(obj,list):
        for v in obj:yield from iter_media(v)

def pending(data,limit):
    candidates={}
    for arr in iter_media(data):
        for val in arr:
            if not isinstance(val,str):continue
            src,sep,frag=val.partition('#flvposter=')
            p=unquote(frag if sep else val.split('#flposter=',1)[-1])
            if not p.startswith(RAW+'media/tg/'):continue
            rel=p[len(RAW):]
            if not re.fullmatch(r'media/tg/[A-Za-z0-9_-]+\.jpg',rel) or (ROOT/rel).exists():continue
            if sep and src.startswith(RAW) and VIDEO.fullmatch(src[len(RAW):]) and rel==re.sub(r'\.[^.]+$','_poster.jpg',src[len(RAW):]):
                candidates[rel]=('video',src[len(RAW):])
            else:
                m=NAME.fullmatch(Path(rel).name)
                if m:candidates[rel]=('post',f'https://t.me/{m[1]}/{m[2]}',m[3],int(m[4]))
    items=sorted(candidates.items())
    if not items:return
    offset=(int(time.time()//3600)*limit)%len(items)
    for rel,args in (items[offset:]+items[:offset])[:limit]:
        try:
            if args[0]=='video':video_cover(args[1])
            else:archive(*args[1:])
        except Exception as e:print('Pending/unavailable:',rel,str(e))

def repair(data,limit,apply):
    """Only fix existing public Telegram cards with missing/temporary cover, or GitHub archive video without a poster. Never delete records."""
    count=0; changed=0
    for arr in iter_media(data):
        for i,val in enumerate(arr):
            if not isinstance(val,str):continue
            src=val.split('#flposter=',1)[0]; old=unquote(val.partition('#flposter=')[2]); new=None
            public=POST.fullmatch(src)
            if public and (not old or allowed(old)):
                if count>=limit:return changed
                count+=1;print('Repair candidate:',src)
                if apply:
                    try:
                        p=archive(src,'cover',1);new=src+'#flposter='+quote(RAW+p.relative_to(ROOT).as_posix(),safe='')
                    except Exception as e:print('Unchanged:',str(e))
            elif val.startswith(RAW) and VIDEO.fullmatch(val[len(RAW):]):
                if count>=limit:return changed
                count+=1;print('Repair candidate:',val)
                if apply:
                    try:
                        p=video_cover(val[len(RAW):]);new=val+'#flvposter='+quote(RAW+p.relative_to(ROOT).as_posix(),safe='')
                    except Exception as e:print('Unchanged:',str(e))
            if new and new!=val:arr[i]=new;changed+=1
    return changed

def main():
    ap=argparse.ArgumentParser();ap.add_argument('--post',default='');ap.add_argument('--kind',choices=['cover','image'],default='cover');ap.add_argument('--slot',default='1');ap.add_argument('--video-path',default='');ap.add_argument('--pending',action='store_true');ap.add_argument('--repair',action='store_true');ap.add_argument('--apply',action='store_true');ap.add_argument('--limit',type=int,default=20);a=ap.parse_args()
    if a.post:archive_slots(a.post,a.kind,a.slot)
    if a.video_path:
        # Dispatch can arrive before the existing tg-video.yml job. Scheduled scan retries later.
        try:video_cover(a.video_path)
        except FileNotFoundError as e:print(e);return
    if a.pending or a.repair:
        data=json.loads(DATA.read_text(encoding='utf-8-sig'))
        if a.pending:
            gx=ROOT/'geo/events.json'   # GEOEV-v1: covers asked for by the GeoConfirmed events file too
            try:extra=json.loads(gx.read_text(encoding='utf-8')) if gx.exists() else {}
            except ValueError:extra={}
            pending({'data':data,'gx':extra},a.limit)
        if a.repair:
            n=repair(data,a.limit,a.apply); print('Records changed:',n)
            if a.apply and n:
                tmp=DATA.with_suffix('.json.thumbnail-tmp');tmp.write_text(json.dumps(data,ensure_ascii=False,indent=2)+'\n',encoding='utf-8');os.replace(tmp,DATA)
if __name__=='__main__':main()
