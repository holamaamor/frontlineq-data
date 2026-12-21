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
  if (key.startsWith('v/')) return 'public, max-age=31536000, immutable';      /* release copies never change */
  if (/\.(json|geojson|csv|txt)$/i.test(key)) return 'public, max-age=20, must-revalidate';
  return 'public, max-age=86400';                                              /* covers can be enlarged later */
}

export default {
  async fetch(req, env) {
    if (req.method === 'OPTIONS') return new Response(null, { status: 204, headers: { ...CORS, 'access-control-max-age': '86400' } });
    if (req.method !== 'GET' && req.method !== 'HEAD') return new Response('method not allowed', { status: 405, headers: CORS });
    const url = new URL(req.url);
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
