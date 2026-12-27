/* CDNROUTE-v1 — Frontlines media and data from Cloudflare R2 (bucket frontlines-media, binding MEDIA).
   Keys mirror the data repository: data.json, geo/events.json, media/tg/…jpg …; release videos under
   v/<tag>/<name> (copied by tools/r2_sync.py). Serves GET/HEAD with byte ranges (video seeking), ETag /
   If-None-Match, and open CORS so the site (and its service worker) can read it from any origin. */
const CORS = {
  'access-control-allow-origin': '*',
  'access-control-allow-methods': 'GET, HEAD, OPTIONS',
  'access-control-allow-headers': 'range, if-none-match, if-range, if-modified-since, cache-control',
  'access-control-expose-headers': 'content-length, content-range, etag, accept-ranges, last-modified',
};
const TYPES = { mp4: 'video/mp4', webm: 'video/webm', jpg: 'image/jpeg', jpeg: 'image/jpeg', png: 'image/png',
  webp: 'image/webp', gif: 'image/gif', svg: 'image/svg+xml', json: 'application/json; charset=utf-8',
  geojson: 'application/geo+json', txt: 'text/plain; charset=utf-8', csv: 'text/csv; charset=utf-8', pdf: 'application/pdf' };

function cacheFor(key) {
  if (key.startsWith('v/')) return 'public, max-age=86400';      /* REQ1080-v1: a copy can be replaced by its 1080p version */
  if (/\.(json|geojson|csv|txt)$/i.test(key)) return 'public, max-age=20, must-revalidate';
  return 'public, max-age=86400';                                              /* covers can be enlarged later */
}

/* TGPROXY-v1 — /p?u=<url>: the editor reads public Telegram posts (t.me … ?embed=1) and Telegram's CDN files through
   this instead of public CORS proxies, which often fail (then a post became a Telegram card instead of a video).
   Only Telegram hosts, only GET/HEAD, and only for the site's own pages (a browser request from another origin is refused). */
const PROXY_HOSTS = /^(?:t\.me|telegram\.me|[a-z0-9-]+\.telesco\.pe|[a-z0-9-]+\.cdn-telegram\.org|[a-z0-9-]+\.telegram-cdn\.org)$/i;
const PROXY_ORIGINS = /^(?:https:\/\/holamaamor\.github\.io|https:\/\/frontlines\.hayuriag\.workers\.dev|http:\/\/(?:localhost|127\.0\.0\.1)(?::\d+)?|null)$/;
/* TWPROXY-v1: pictures and videos on X's servers (the geolocation maps, X videos) for the site's own pages, as a second try when
   they do not load straight from X (an X outage, or a viewer's network slowing X down). Pictures are kept in Cloudflare's cache. */
const TW_HOSTS = /^(?:pbs|video)\.twimg\.com$/i;
const allowedHost = h => PROXY_HOSTS.test(h) || TW_HOSTS.test(h);
async function proxy(req, url) {
  const origin = req.headers.get('origin');
  if (origin && !PROXY_ORIGINS.test(origin)) return new Response('origin not allowed', { status: 403, headers: CORS });
  let target;
  try { target = new URL(url.searchParams.get('u') || ''); } catch (e) { target = null; }
  if (!target || target.protocol !== 'https:' || !allowedHost(target.hostname)) return new Response('host not allowed', { status: 400, headers: CORS });
  const tw = TW_HOSTS.test(target.hostname);
  if (tw) {                                                    /* a picture on a page that is not the site's: refused */
    const ref = req.headers.get('referer');
    let refOrigin = null; try { refOrigin = ref ? new URL(ref).origin : null; } catch (e) {}
    if (refOrigin && !PROXY_ORIGINS.test(refOrigin)) return new Response('referer not allowed', { status: 403, headers: CORS });
  }
  let r;
  try {
    r = await fetch(target.href, { method: req.method, redirect: 'follow', headers: {
      'user-agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0 Safari/537.36',
      'accept-language': 'en-US,en;q=0.9', ...(req.headers.has('range') ? { range: req.headers.get('range') } : {}) },
      ...(tw && /^pbs\./i.test(target.hostname) ? { cf: { cacheEverything: true, cacheTtl: 2592000 } } : {}) });
  } catch (e) { return new Response('upstream unreachable', { status: 502, headers: CORS }); }
  const final = new URL(r.url || target.href);
  if (!allowedHost(final.hostname) || TW_HOSTS.test(final.hostname) !== tw) return new Response('redirected elsewhere', { status: 502, headers: CORS });
  const h = new Headers(CORS);
  for (const k of ['content-type', 'content-length', 'content-range', 'accept-ranges', 'last-modified', 'etag']) { const v = r.headers.get(k); if (v) h.set(k, v); }
  h.set('cache-control', /^(?:t\.me|telegram\.me)$/i.test(target.hostname) ? 'public, max-age=60' : tw ? 'public, max-age=604800' : 'public, max-age=3600');
  h.set('x-content-type-options', 'nosniff');
  return new Response(req.method === 'HEAD' ? null : r.body, { status: r.status, headers: h });
}

export default {
  async fetch(req, env) {
    if (req.method === 'OPTIONS') return new Response(null, { status: 204, headers: { ...CORS, 'access-control-max-age': '86400' } });
    if (req.method !== 'GET' && req.method !== 'HEAD') return new Response('method not allowed', { status: 405, headers: CORS });
    const url = new URL(req.url);
    if (url.pathname === '/p') return proxy(req, url);
    let key;
    try { key = decodeURIComponent(url.pathname.replace(/^\/+/, '')); } catch (e) { key = ''; }
    if (!key) return new Response('Frontlines media', { status: 200, headers: { ...CORS, 'content-type': 'text/plain' } });
    if (key.includes('..') || key.startsWith('_sync/')) return new Response('not found', { status: 404, headers: CORS });

    const hasRange = req.headers.has('range');
    const obj = await env.MEDIA.get(key, { range: hasRange ? req.headers : undefined, onlyIf: req.headers });
    if (obj === null) return new Response('not found', { status: 404, headers: { ...CORS, 'cache-control': 'no-store' } });

    const h = new Headers(CORS);
    obj.writeHttpMetadata(h);
    if (!h.get('content-type')) h.set('content-type', TYPES[(key.split('.').pop() || '').toLowerCase()] || 'application/octet-stream');
    h.set('etag', obj.httpEtag);
    h.set('accept-ranges', 'bytes');
    h.set('cache-control', cacheFor(key));
    if (obj.uploaded) h.set('last-modified', obj.uploaded.toUTCString());

    if (!('body' in obj)) return new Response(null, { status: 304, headers: h });          /* If-None-Match matched */

    let status = 200, len = obj.size;
    if (hasRange && obj.range) {
      let start, end;
      const rg = obj.range;                                     /* R2 may list unused keys as undefined */
      if (rg.suffix != null) { start = Math.max(0, obj.size - rg.suffix); end = obj.size - 1; }
      else { start = rg.offset || 0; end = rg.length != null ? start + rg.length - 1 : obj.size - 1; }
      end = Math.min(end, obj.size - 1);
      status = 206; len = end - start + 1;
      h.set('content-range', 'bytes ' + start + '-' + end + '/' + obj.size);
    }
    h.set('content-length', String(len));
    return new Response(req.method === 'HEAD' ? null : obj.body, { status, headers: h });
  },
};
