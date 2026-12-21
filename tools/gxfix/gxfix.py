"""GXFIX-v1 — clean-up of the bulk GeoConfirmed records (geo/events.json) only.
unit: the owner's spelling for the same unit; empty units filled from the main source (channel or text)
front: the zone holding most of the record's geolocations (the main point moves into it when needed)
sector: nearest sector centre inside that front; crimea / russia / sea handled by place
operation: named operations (source text, or unit + area + dates) and the owner's generic categories by event type"""
import json, re, sys, math, collections
sys.path.insert(0, '/tmp/fz'); sys.path.insert(0, '/tmp/wr')
from zat import zone
from unitmap import UNIT_MAP, PARENT_MAP
from shapely.geometry import shape, Point
from shapely.ops import unary_union

SRC = '/home/claude/frontlineq-data/geo/events.json'
J = json.load(open(SRC)); E = J['events']
IN = {d['gx']: d for d in json.load(open('/tmp/wr/gxin.json'))}
OUT = {r['gx']: r for r in json.load(open('/tmp/wr/gxout.json'))}
G = {g['gid']: g for g in json.load(open('/tmp/gx/groups.json'))}
NE = json.load(open('/tmp/fz/ne50.geojson'))
LAND = unary_union([shape(f['geometry']) for f in NE['features'] if (f['properties'].get('ADMIN') in ('Ukraine', 'Russia', 'Belarus', 'Moldova', 'Romania', 'Georgia'))])
RUSSIA = unary_union([shape(f['geometry']) for f in NE['features'] if f['properties'].get('ADMIN') == 'Russia'])
UKRAINE = unary_union([shape(f['geometry']) for f in NE['features'] if f['properties'].get('ADMIN') == 'Ukraine'])
RU_BORDER = {'Belgorod border sector', 'Bryansk border sector', 'Sudzha sector (Kursk)', 'Korenevo sector (Kursk)', 'Hlushkovo sector (Kursk)'}
def on_land(la, lo): return LAND.contains(Point(lo, la))
def km(a, b):
    r = math.pi / 180
    h = math.sin((b[0]-a[0])*r/2)**2 + math.cos(a[0]*r)*math.cos(b[0]*r)*math.sin((b[1]-a[1])*r/2)**2
    return 12742 * math.asin(min(1, math.sqrt(h)))
stats = collections.Counter()

# ---------------- unit ----------------
BAD_LABEL = re.compile(r'^\s*[-–(]|\d:\d\d|^\W')
def canon(u):
    if not u: return u
    if u in UNIT_MAP: return UNIT_MAP[u]
    for a, b in PARENT_MAP.items():
        if u.endswith(a): return u[: -len(a)] + b
    return u
NOT_UNIT_TEXT = {'Hornet Group'}          # "Hornet" in a post is usually the drone model, not the unit
def fill_unit(e):
    r = OUT[e['_gx']]
    if r.get('uh'): return r['uh'], 'channel'
    um = r.get('um')
    if um and not um['guess'] and um['label'] not in NOT_UNIT_TEXT and not BAD_LABEL.search(um['label']): return um['label'], 'text'
    ug = r.get('ug')
    if ug and not ug['guess'] and not BAD_LABEL.search(ug['label']): return ug['label'], 'geoconfirmed'
    return '', ''

# ---------------- front + main point ----------------
def fix_front(e):
    pts = [e['geo']] + [m['geo'] for m in e.get('geoMore', [])]
    zs = [zone(p[0], p[1]) or ('crimea' if not on_land(p[0], p[1]) else e['front']) for p in pts]   # open sea: Crimea / Black Sea
    c = collections.Counter(zs)
    best = max(c, key=lambda z: (c[z], z == zs[0]))
    if best != zs[0]:
        k = zs.index(best)                   # swap the main point with the first point inside the chosen front
        m = e['geoMore'][k - 1]
        main = {'geo': e['geo'], 'src': e.get('geoSrc', ''), 'media': e.get('geoMedia', [])}
        e['geo'], e['geoSrc'], e['geoMedia'] = m['geo'], m.get('src', ''), m.get('media', [])
        e['geoMore'][k - 1] = main
        stats['main point moved'] += 1
    if e['front'] != best: stats['front changed'] += 1
    e['front'] = best
    if len(c) > 1: stats['records with points in several fronts'] += 1

# ---------------- sector ----------------
A = [["Kharkiv sector",49.98,36.25],["Vovchansk sector",50.29,36.94],["Lyptsi sector",50.2,36.45],["Velykyi Burluk sector",50.05,37.39],
     ["Kupiansk sector",49.71,37.62],["Kupiansk-Vuzlovyi sector",49.69,37.75],["Dvorichna sector",49.86,37.68],["Sumy sector",50.92,34.8],
     ["Khotin sector",51.15,34.63],["Chernihiv border sector",52.0,33.3],["Sudzha sector (Kursk)",51.19,35.27],
     ["Korenevo sector (Kursk)",51.41,34.91],["Hlushkovo sector (Kursk)",51.34,34.63],["Belgorod border sector",50.45,36.75],["Bryansk border sector",52.35,33.5],["Yunakivka sector",51.07,35.1],
     ["Lyman sector",48.99,37.81],["Svatove sector",49.41,38.16],["Kreminna sector",49.05,38.22],
     ["Siversk sector",48.87,38.1],["Kostiantynivka sector",48.53,37.71],["Chasiv Yar sector",48.59,37.84],["Toretsk sector",48.39,37.85],
     ["Bakhmut sector",48.59,38.0],["Horlivka sector",48.3,38.02],["Druzhkivka sector",48.62,37.53],["Kramatorsk sector",48.73,37.57],
     ["Sloviansk sector",48.85,37.6],
     ["Pokrovsk sector",48.28,37.18],["Myrnohrad sector",48.31,37.27],["Selydove sector",48.15,37.3],
     ["Dobropillia sector",48.47,37.09],["Kurakhove sector",47.98,37.28],["Vuhledar sector",47.78,37.25],
     ["Marinka sector",47.94,37.51],["Donetsk",48.02,37.8],["Volnovakha",47.6,37.5],
     ["Velyka Novosilka sector",47.84,36.83],["Hulyaipole sector",47.66,36.26],["Pokrovske sector",47.985,36.235],
     ["Orikhiv sector",47.57,35.78],["Robotyne sector",47.44,35.83],["Polohy sector",47.48,36.25],
     ["Stepnohirsk sector",47.585,35.5],["Vasylivka sector",47.44,35.29],
     ["Kherson sector",46.64,32.61],["Oleshky sector",46.63,32.72],
     ["Nova Kakhovka sector",46.76,33.36],["Hola Prystan sector",46.52,32.51],["Kinburn Spit sector",46.55,31.6],
     ["Berdiansk Sector",46.755,36.79],["Melitopol Sector",46.85,35.37],["Henichesk sector",46.17,34.8],["Luhansk",48.57,39.31],["Synelnykove",48.06,36.06],
     ["Crimea — Sevastopol",44.61,33.52],["Crimea — Simferopol",44.95,34.1],["Crimea — Dzhankoi",45.71,34.39],["Crimea — Kerch",45.36,36.47],
     ["Crimea — Yevpatoriia",45.19,33.37],["Crimea — Saky",45.13,33.6],["Crimea — Feodosiia",45.03,35.38],["Crimea — Chornomorske",45.5,32.7]]
ANCH = [(n, la, lo, zone(la, lo)) for n, la, lo in A]
RU = [["Belgorod",50.6,36.6],["Kursk",51.73,36.19],["Bryansk",53.24,34.36],["Voronezh",51.67,39.2],["Rostov",47.23,39.72],["Krasnodar",45.04,38.98],
      ["Oryol",52.97,36.07],["Lipetsk",52.6,39.57],["Tambov",52.72,41.45],["Tula",54.19,37.62],["Kaluga",54.51,36.26],["Smolensk",54.78,32.05],["Moskova",55.75,37.62]]
FAR_KM = 45
def sector(e):
    la, lo = e['geo']; f = e['front']
    if f == 'russia':
        n = min(RU, key=lambda r: km((la, lo), (r[1], r[2])))[0]
        if n == 'Rostov' and lo < 38.9: return 'Rostov · Taganrog'
        return n
    if f == 'ukraine': return 'Air defence engagement' if e['type'] in ('interceptor', 'drone shootdown') else 'Undisclosed sector'
    if f == 'crimea' and not on_land(la, lo):
        return 'Sea of Azov sector' if (la > 45.25 and lo > 34.9) else 'Black Sea maritime sector'
    if f == 'crimea':
        return min((km((la, lo), (a[1], a[2])), a[0]) for a in ANCH if a[0].startswith('Crimea — '))[1]
    if f == 'sever':
        ru = RUSSIA.contains(Point(lo, la)) and UKRAINE.distance(Point(lo, la)) > 0.045   # 1:50m border: a few km of doubt
        pool = [a for a in ANCH if a[3] == 'sever' and (a[0] in RU_BORDER) == ru]
        return min((km((la, lo), (a[1], a[2])), a[0]) for a in pool)[1]
    cand = [(km((la, lo), (a[1], a[2])), a[0]) for a in ANCH if a[3] == f]
    if not cand: return '—'
    d, n = min(cand)
    return n if d <= FAR_KM else 'Occupied rear — deep strike'

# ---------------- operation ----------------
EXPLICIT = [
    ('Vivaldi', r'вівальд|вивальд|vivaldi'),
    ('Inferno-3', r'пекло[- ]?3|inferno-?3'),
    ('Inferno-2', r'пекло[- ]?2|hell-2|inferno-2'),
    ('Inferno', r'операці\S*\s*[«"“]пекло[»"”]'),
    ('Crimean Switch Off', r'кримськ\S*\s+рубильник|крим\.?\s*рубильник'),
    ('PPOpad', r'ппо-?пад'),
    ('MoLoCHKa', r'молочк(?!ари)'),
    ('Abetka', r'абетк'),
    ('Zastava', r'операці\S*\s*[«"“]застава'),
    ('Akhmat Snow', r'сніг ахмат'),
    ('Veles', r'велес|\bveles\b'),
    ('Whale', r'операці\S*\s*[«"“]ки[тт]|operation\s+[«"“]?(?:whale|kyt)'),
]
def fam(u, words): return any(w in u for w in words)
CORPS3 = ['3rd Army Corps', '3rd Separate Assault Brigade', '60th Separate Mechanised Brigade', '63rd Separate Mechanised Brigade',
          '66th Separate Mechanised Brigade', '125th', '21st Unmanned Systems Regiment', 'Kraken', '3rd Separate Reconnaissance Battalion']
KHARTIIA = ['Khartiia', 'R.U.G']
DSHV = ['Air Assault', 'Airmobile', 'Airborne', '7th Rapid Response Corps']
LONG = re.compile(r'fixed wing owad|long range suicide|fp-1|fp-2|liutyi|lyutyi|hornet', re.I)
AD = re.compile(r's-300|s-400|buk|tor\b|pantsir|zrk|sam\b|air defen[cs]e|ппо|зрк|osa\b|nebo|radar', re.I)
TARGETS = {'logistics hit', 'command post hit', 'ammo depot hit', 'fuel depot hit', 'bridge / rail hit', 'energy infrastructure hit',
           'radar / ew hit', 'defence industry hit', 'airfield strike', 'refinery strike', 'ship hit'}
def operation(e, text):
    s = (text + ' ' + e['title']).lower()
    for name, p in EXPLICIT:
        if re.search(p, s): return name, 'named (source)'
    u, d, f = e['unit'] or '', e['date'], e['front']
    if d >= '2026-09-15' and f == 'zapad' and (fam(u, CORPS3) or u == 'K-2'): return 'Vivaldi', 'named (unit+area+date)'
    if '2026-10-15' <= d <= '2026-11-30' and f == 'sever' and fam(u, KHARTIIA) and km(e['geo'], (49.71, 37.62)) <= 35: return 'Veles', 'named (unit+area+date)'
    if '2026-01-29' <= d <= '2026-12-04' and f in ('vostok', 'tsentr') and fam(u, DSHV) and 47.65 <= e['geo'][0] <= 48.3 and 36.0 <= e['geo'][1] <= 37.0:
        return 'Whale', 'named (unit+area+date)'
    t = e['type']
    g = G.get(e['_gx'], {}); gear = ' '.join(' '.join(x.get('gear', [])) + ' ' + x.get('desc', '') for x in g.get('geos', []))
    if t == 'mid-range strike': return 'Middle Strike', 'type'
    if t in TARGETS and f in ('russia', 'crimea'): return 'Deep Strike', 'type'
    if t == 'radar / ew hit' and AD.search(gear + ' ' + e['title']): return 'SEAD/DEAD', 'type'
    if t in TARGETS and LONG.search(gear): return 'Middle Strike', 'type'
    if t == 'counter-battery': return 'Counter-battery', 'type'
    if t == 'raid': return 'Raid', 'type'
    if t == 'recon': return 'Reconnaissance', 'type'
    if t in ('assault', 'counterattack', 'advance', 'settlement liberated', 'breakthrough', 'urban combat'): return 'Assault operation', 'type'
    if t in ('advance stopped', 'position held'): return 'Defensive operation', 'type'
    return '', ''

opsrc = collections.Counter(); ops = collections.Counter(); usrc = collections.Counter(); secs = collections.Counter()
for e in E:
    old = e['unit']
    e['unit'] = canon(e['unit'])
    if e['unit'] != old: usrc['renamed to owner spelling'] += 1
    if not e['unit']:
        u, how = fill_unit(e)
        if u: e['unit'] = canon(u); usrc['filled from ' + how] += 1
        else: usrc['still unknown'] += 1
    fix_front(e)
    s = sector(e)
    if s != e['sector']: stats['sector changed'] += 1
    e['sector'] = s; secs[s] += 1
    op, how = operation(e, IN[e['_gx']]['text'])
    e['operation'] = op; ops[op or '(none)'] += 1; opsrc[how or '-'] += 1
J['fixed'] = 'GXFIX-v1 2026-12-21'
json.dump(J, open(SRC, 'w'), ensure_ascii=False, separators=(',', ':'))
print(dict(stats)); print(dict(usrc)); print(ops.most_common()); print(dict(opsrc))
print(secs.most_common(80))
