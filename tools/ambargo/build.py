import json, re, sys
sys.path.insert(0, '/tmp/fire')
from recs_a import R as RA
from recs_b import R as RB, LOCFIX
T = json.load(open('todo.json')); RM = json.load(open('regmap.json'))
R = dict(RA); R.update(RB)
assert sorted(R) == list(range(len(T))), (len(R), len(T), sorted(set(range(len(T))) - set(R)))
TITLE = [('Москва', 'Moskova (shehir)'), ('Московськ', 'Moskova'), ('Санкт-Петербург', 'Leningrad'), ('Ленінградськ', 'Leningrad'),
 ('Самар', 'Samara'), ('Орловськ', 'Oryol'), ('Орел', 'Oryol'), ('Калуг', 'Kaluga'), ('Калузьк', 'Kaluga'), ('Адиге', 'Adige'),
 ('Воронез', 'Voronej'), ('Воронеж', 'Voronej'), ('Бєлгород', 'Belgorod'), ('Брянськ', 'Bryansk'), ('Рязан', 'Ryazan'),
 ('Башкортостан', 'Bashkurdistan'), ('Омськ', 'Omsk'), ('Тверськ', 'Tver'), ('Нижньогородськ', 'Nijniy Novgorod'), ('Комі', 'Komi'),
 ('Тульськ', 'Tula'), ('Тула', 'Tula'), ('Тюмень', 'Tumen'), ('Ростов', 'Rostov'), ('Краснодар', 'Krasnodar'), ('Владимир', 'Vladimir'),
 ('Тамбовськ', 'Tambov'), ('Саратов', 'Saratov'), ('Пензенськ', 'Penza'), ('Ставропольськ', 'Stavropol'), ('ХМАО', 'Hanti-Mansi'),
 ('Калінінградськ', 'Kaliningrad'), ('Пермськ', 'Perm'), ('Перм', 'Perm'), ('Новосибірськ', 'Novosibirsk'), ('Липецьк', 'Lipetsk'),
 ('Свердловськ', 'Sverdlovsk'), ('Алтайськ', 'Altai'), ('Волгоград', 'Volgograd'), ('Астраханськ', 'Astrakhan'), ('Ярославль', 'Yaroslavl'),
 ('Новгород', 'Novgorod'), ('Смоленськ', 'Smolensk'), ('Архангельськ', 'Arkhangelsk'), ('Мурманськ', 'Murmansk'), ('Іркутськ', 'Irkutsk'),
 ('Татарстан', 'Tataristan'), ('Кемеровськ', 'Kemerovo'), ('Курськ', 'Kursk'), ('Приморськ', 'Primorsky'), ('Томськ', 'Tomsk'),
 ('Карачаєво-Черкесія', 'Karachay-Cherkesya'), ('Челябінськ', 'Chelyabinsk'), ('Rязанськ', 'Ryazan')]
def oblast(x):
    t = x['title']
    if t.startswith('а\\е "Дягилево"') or 'Рязанська' in x['city']: return 'Ryazan'
    if t.startswith('а\\е "Липецьк'): return 'Lipetsk'
    for k, v in TITLE:
        if t.startswith(k) or t.split('.')[0].strip().startswith(k): return v
    return RM.get(x['ne'], x['ne'])
out = []
for x in T:
    ty, me, un, op, we, loc, name, note = R[x['i']]
    srcs = []
    for u in x['urls']:
        u = u.strip().rstrip('.,;)')
        if u and u not in srcs: srcs.append(u)
    rec = {'name': name, 'type': ty, 'oblast': oblast(x), 'loc': LOCFIX.get(x['i'], loc), 'date': x['date'],
           'coords': [round(x['lat'], 6), round(x['lon'], 6)], 'unit': un, 'method': me, 'weapon': we, 'operation': op,
           'note': note, 'media': [], 'sources': srcs, '_user': True}
    if x['i'] in (14, 142, 159, 163, 169, 178, 185, 204): rec['coUnits'] = ['SOF']
    out.append(rec)
json.dump(out, open('new_records.json', 'w'), ensure_ascii=False, indent=1)
import collections
print(len(out)); print(collections.Counter(r['oblast'] for r in out).most_common(60))
print(collections.Counter(r['unit'] for r in out), collections.Counter(r['method'] for r in out), collections.Counter(r['type'] for r in out))
print(collections.Counter(r['date'][:7] for r in out))
print([ (i,r['name']) for i,r in enumerate(out) if not r['sources']])
