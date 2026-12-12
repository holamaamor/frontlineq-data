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
POST=re.compile(r'https?://(?:t\.me|telegram\.me)/(?:s/)?([A-Za-z0-9_]+)/([0-9]+)(?:[/?#].*)?$',re.I)
NAME=re.compile(r'link-([a-z0-9_]+)-([0-9]+)-(cover|image)-([0-9]+)\.jpg$',re.I)
VIDEO=re.compile(r'media/tg/[A-Za-z0-9_-]+\.(mp4|webm|mov|m4v)$',re.I)
REPO=os.environ.get('GITHUB_REPOSITORY','holamaamor/frontlineq-data')
BRANCH=os.environ.get('GITHUB_REF_NAME','main')
RAW=f'https://raw.githubusercontent.com/{REPO}/{quote(BRANCH,safe="")}/'
SESSION=requests.Session(); SESSION.headers.update({'User-Agent':'FrontLineQ thumbnail archiver/1.0'})
Image.MAX_IMAGE_PIXELS=40_000_000

def post_parts(url):
    m=POST.fullmatch(url or '')
    if not m or m[1].lower()=='c': raise ValueError('Expected a public Telegram post URL')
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

def bg(el):
    if not el:return ''
    m=re.search(r'url\(\s*([\'\"]?)(.*?)\1\s*\)',el.get('style',''))
    return urljoin('https://t.me/',m[2]) if m else ''

def public_url(post, kind, slot):
    ch,mid=post_parts(post); url=f'https://t.me/{ch}/{mid}?embed=1&mode=tme'
    soup=BeautifulSoup(get(url,3_000_000),'html.parser')
    root=soup.select_one('.tgme_widget_message')
    if not root:raise ValueError('Post unavailable or not public')
    if kind=='image':
        urls=[bg(x) for x in root.select('.tgme_widget_message_photo_wrap')]
    else:
        urls=[]
        for v in root.select('video'):
            wrap=v.find_parent(class_=lambda c: c and ('tgme_widget_message_video_player' in c or 'tgme_widget_message_roundvideo_player' in c)) or v.parent
            el=wrap.select_one('.tgme_widget_message_video_thumb, .tgme_widget_message_roundvideo_thumb') if wrap else None
            urls.append(bg(el) or (urljoin('https://t.me/',v['poster']) if v.get('poster') else ''))
        thumbs=[bg(x) for x in root.select('.tgme_widget_message_video_thumb, .tgme_widget_message_roundvideo_thumb')]
        for i in range(len(urls)): 
            if not urls[i] and i<len(thumbs):urls[i]=thumbs[i]
        if not urls:urls=thumbs
        elif len(thumbs)>len(urls):urls.extend(thumbs[len(urls):])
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

def archive(post,kind,slot):
    ch,mid=post_parts(post)
    if kind not in ('cover','image') or not 1<=slot<=100:raise ValueError('Invalid kind/slot')
    path=MEDIA/f'link-{ch}-{mid}-{kind}-{slot}.jpg'
    if not path.exists():write_jpeg(get(public_url(post,kind,slot),20_000_000),path)
    print('Ready:',path.relative_to(ROOT));return path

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
            src,sep,frag=val.partition('#flvposter='); p=unquote(frag) if sep else unquote(val.partition('#flposter=')[2]) if '#flposter=' in val else val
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
            public=POST.fullmatch(src) and POST.fullmatch(src)[1].lower()!='c'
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
    ap=argparse.ArgumentParser();ap.add_argument('--post',default='');ap.add_argument('--kind',choices=['cover','image'],default='cover');ap.add_argument('--slot',type=int,default=1);ap.add_argument('--video-path',default='');ap.add_argument('--pending',action='store_true');ap.add_argument('--repair',action='store_true');ap.add_argument('--apply',action='store_true');ap.add_argument('--limit',type=int,default=20);a=ap.parse_args()
    if a.post:archive(a.post,a.kind,a.slot)
    if a.video_path:
        # Dispatch can arrive before the existing tg-video.yml job. Scheduled scan retries later.
        try:video_cover(a.video_path)
        except FileNotFoundError as e:print(e);return
    if a.pending or a.repair:
        data=json.loads(DATA.read_text(encoding='utf-8-sig'))
        if a.pending:pending(data,a.limit)
        if a.repair:
            n=repair(data,a.limit,a.apply); print('Records changed:',n)
            if a.apply and n:
                tmp=DATA.with_suffix('.json.thumbnail-tmp');tmp.write_text(json.dumps(data,ensure_ascii=False,indent=2)+'\n',encoding='utf-8');os.replace(tmp,DATA)
if __name__=='__main__':main()
