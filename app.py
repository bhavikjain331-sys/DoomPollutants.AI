"""DOOMPOLLUTANT. Run: python app.py  (standard library only)"""
import array, gzip, json, re, sys, webbrowser
from datetime import datetime, timedelta, timezone
from functools import lru_cache
from html import escape
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from math import exp
from pathlib import Path
from urllib.parse import parse_qs, urlencode, urlparse
from guide import GUIDE

ROOT = Path(__file__).parent
M = json.loads((ROOT/'data/meta.json').read_text())
V, E, AQI, NA = M['vars'], M['e'], 12, -2147483648
SN = {'s_'+s[0]: f'{s[1]} ({s[2]}, {s[3]})' for s in M['stations']}
TABS = ['Trend','Monthly','Yearly','Hour of day','Forecast','Compare places','Heatmap','Table']
YEARS = [str(y) for y in range(2015, 2021)]
LOG = []
ADVICE = {'Good':'Air is fine for outdoor activity.','Satisfactory':'Sensitive people may feel minor breathing discomfort.','Moderate':'People with asthma, lung or heart disease should limit long, hard exercise outdoors.','Poor':'Cut down on outdoor exertion. Children, older people and those with heart or lung disease should take extra care.','Very Poor':'Avoid outdoor exercise. Keep windows shut at peak hours and consider a well fitted N95 mask outside.','Severe':'Stay indoors where possible. Use an air purifier if you have one and an N95 mask outside.'}

def name(k): return SN.get(k) or E[k]['name']
def unit(i): return 'index' if i == AQI else 'mg/m³' if i == 6 else 'ppb' if i == 4 else 'µg/m³'
def fmt(x): return '–' if x is None else f'{x:.2f}'.rstrip('0').rstrip('.')
def avg(a): return sum(a)/len(a) if a else None
def bucket(q):
    for limit, label in zip([50,100,200,300,400,10**9], GUIDE):
        if int(q+.5) <= limit: return label

@lru_cache(maxsize=4)
def load(k, res):
    a = array.array('i', gzip.decompress((ROOT/f'data/{k}_{res}.gz').read_bytes()))
    if sys.byteorder == 'big': a.byteswap()
    n = len(a)//14
    start = datetime(1970,1,1,tzinfo=timezone.utc)
    times = [(start+timedelta(hours=h)).strftime('%Y-%m-%d %H:%M') for h in a[:n]]
    return times, [[None if x == NA else x/100 for x in a[n*(i+1):n*(i+2)]] for i in range(13)]

def group(d, i, cut, year=''):
    m = {}
    for t, x in zip(d[0], d[1][i]):
        if x is not None and t.startswith(year):
            m.setdefault(t[cut], []).append(x)
    return [(k, avg(a)) for k, a in sorted(m.items())]

def year_mean(k, i, y):
    r = [v[str(i)] for yr, v in E[k]['y'].items() if str(i) in v and y in ('', yr)]
    return sum(a[0]*a[1] for a in r)/sum(a[1] for a in r) if r else None

def peak(k, i, y):
    r = [v[str(i)] for yr, v in E[k]['y'].items() if str(i) in v and y in ('', yr)]
    return max(r, key=lambda a: a[2]) if r else None

def forecast(p, days=30):
    month = {}
    for d, v in p: month.setdefault(d[5:7], []).append(v)
    def norm(d): return avg(month.get(d[5:7]) or [v for _, v in p])
    last = datetime.fromisoformat(p[-1][0])
    since = str((last-timedelta(days=60)).date())
    recent = [x for x in p if x[0] > since]
    ratio = avg([v for _, v in recent])/(avg([norm(d) for d, _ in recent]) or 1)
    out = []
    for n in range(days):
        d = str((last+timedelta(days=n+1)).date())
        out.append((d, norm(d)*(1+(ratio-1)*exp(-n/30))))
    return out

def chart(pts, bar, title, split=None):
    if not pts: return '<p>No readings for this choice. Try another year or variable.</p>'
    top = max(v for _, v in pts) or 1
    w = 900/len(pts)
    y = lambda v: 280-v/top*240
    s = f'<p>{escape(title)}</p><svg viewBox="0 0 960 370" width="100%" fill="#8fbf9f" font-size="12">'
    for n in range(5):
        v = top*n/4
        s += f'<path d="M50 {y(v)}H950" stroke="#1d4a2d"/><text x="2" y="{y(v)}">{fmt(v)}</text>'
    step = -(-len(pts)//(30 if bar else 8))
    for j, (label, v) in enumerate(pts):
        x = 50+j*w
        if bar: s += f'<rect x="{x}" y="{y(v)}" width="{max(w-2,1)}" height="{280-y(v)}" fill="#39e079"><title>{escape(label)}: {fmt(v)}</title></rect>'
        if j % step == 0: s += f'<text transform="translate({x+4} 294) rotate(35)">{escape(label[:22])}</text>'
    if not bar:
        def line(a, b, extra):
            xy = ' '.join(f'{50+j*w:.1f},{y(pts[j][1]):.1f}' for j in range(a, b))
            return f'<polyline points="{xy}" fill="none" {extra}/>'
        s += line(0, split or len(pts), 'stroke="#39e079"')
        if split: s += line(split-1, len(pts), 'stroke="#e4ffec" stroke-dasharray="6 4"')
    return s+'</svg>'

def table(rows, head=()):
    h = ''.join(f'<th>{escape(str(c))}' for c in head)
    return '<table><tr>'+h+''.join('<tr>'+''.join(f'<td>{escape(str(c))}' for c in r) for r in rows)+'</table>'

def rows_for(d, y, hourly):
    for n, t in enumerate(d[0]):
        if t.startswith(y):
            q = d[1][AQI][n]
            yield [t if hourly else t[:10]] + ['' if c[n] is None else c[n] for c in d[1]] + ['' if q is None else bucket(q)]

def view(s):
    k, i, y, tab = s['place'], int(s['v']), s['year'], s['tab']
    res = 'h' if tab == 'Hour of day' else 'd' if tab == 'Forecast' else s['res']
    if not (ROOT/f'data/{k}_{res}.gz').exists(): return '<p>No file of this type for this place.</p>'
    d = load(k, res)
    title = f'{name(k)}: {V[i]} ({unit(i)})'
    if tab == 'Trend':
        cut = slice(0, 16) if res == 'h' and y else slice(0, 10)
        return chart(group(d, i, cut, y), False, title+(', daily mean (pick a year to see each hour)' if res == 'h' and not y else ''))
    if tab == 'Monthly': return chart(group(d, i, slice(0,7), y), True, title+', monthly mean')
    if tab == 'Yearly': return chart(group(d, i, slice(0,4)), True, title+', yearly mean (2020 is a part year)')
    if tab == 'Hour of day': return chart(group(d, i, slice(11,13), y), True, title+', mean by hour')
    if tab == 'Forecast':
        p = group(d, i, slice(0,10))
        if len(p) < 90: return '<p>Fewer than 90 days of readings, too few to forecast.</p>'
        fc, act = forecast(p), dict(p[-30:])
        err = avg([abs(v-act[t]) for t, v in forecast(p[:-30]) if t in act])
        past = p[-120:]
        test = '' if err is None else f' On a test over the last 30 recorded days it was off by {fmt(err)} on average.'
        return chart(past+fc, False, title+', 30 days after the data ends (dashed)', len(past)) + f'<p>Estimate for {fc[0][0]} to {fc[-1][0]}, averaging {fmt(avg([v for _, v in fc]))}. It uses the seasonal pattern plus the recent level.{test} This is not a live forecast.</p>'
    if tab == 'Compare places':
        r = sorted(((name(x), year_mean(x, i, y)) for x in E if x[0] == k[0] and year_mean(x, i, y) is not None), key=lambda a: -a[1])
        return chart(r, True, f'{V[i]} mean by {"city" if k[0]=="c" else "station"}, {y or "all years"} (daily data)') + table([(n+1, a, fmt(v)) for n, (a, v) in enumerate(r)])
    if tab == 'Heatmap':
        m = dict(group(d, i, slice(0,7)))
        top = max(m.values(), default=1) or 1
        h = f'<p>{escape(title)}, monthly mean</p><table><tr><th>Year'+''.join(f'<th>{n}' for n in range(1,13))
        for yr in E[k]['y']:
            h += f'<tr><th>{yr}'
            for n in range(1,13):
                x = m.get(f'{yr}-{n:02}')
                h += '<td>–' if x is None else f'<td style="background:rgba(57,224,121,{x/top*.6:.2f})">{fmt(x)}'
        return h+'</table>'
    rows = list(rows_for(d, y, res == 'h'))
    pages = max(1, -(-len(rows)//100))
    page = min(max(int(s['page']), 0), pages-1)
    link = lambda p, text: f'<a href="?{escape(urlencode({**s, "page": p}))}">{text}</a>'
    return f'<div class="bar">{link(page-1,"Previous")}<span>Page {page+1} of {pages}, {len(rows)} rows</span>{link(page+1,"Next")}<a href="/csv?{escape(urlencode(s))}">Download CSV</a></div>' + table(rows[page*100:page*100+100], ['Time',*V,'AQI bucket'])

def advise(k, y):
    q = year_mean(k, AQI, y)
    if q is None: return f'No AQI readings for {name(k)} in this period.'
    return f'{name(k)}, {y or "all years"}: mean AQI {fmt(q)} ({bucket(q)}). {ADVICE[bucket(q)]}'

def health(k, y):
    q = year_mean(k, AQI, y)
    h = f'<h2>Health advisory</h2><p>{escape(advise(k, y))}</p>'
    if q is not None:
        ad, tips, warn = GUIDE[bucket(q)]
        p = peak(k, AQI, y)
        lst = lambda a: '<ul>'+''.join(f'<li>{escape(x)}' for x in a)+'</ul>'
        h += f'<h3>Advisory</h3><p>{escape(ad)}</p><h3>Health tips</h3>{lst(tips)}<div class="warn"><h3>Warnings</h3>{lst(warn+[f"Worst recorded day in this period: AQI {fmt(p[2])} ({bucket(p[2])}) on {p[3]}. Averages hide days like this."])}</div>'
    return h+"<p><small>Based on historical readings and India's AQI bands, not today's air. This is general guidance, not medical advice.</small></p>"

def answer(q):
    s = q.lower().replace('bangalore','bengaluru').replace('bombay','mumbai').replace('pm 2.5','pm2.5').replace('pm25','pm2.5')
    words = [w.strip('.') for w in re.split(r'[^a-z0-9.]+', s)]
    i = next((n for n, v in enumerate(V) if v.lower() in words), AQI)
    m = re.search(r'20\d\d', s)
    y = m.group() if m else ''
    if y and y not in YEARS: return 'The data covers 2015 to mid 2020 only.'
    found = [k for k in E if (E[k]['name'].lower() in s if k[0]=='c' else k[2:].lower() in words)]
    def say(k):
        x = year_mean(k, i, y)
        return f'{name(k)}: no {V[i]} data' if x is None else f'{name(k)}: mean {V[i]} {fmt(x)} {unit(i)}'
    when = f' ({y or "2015 to 2020"}, daily data)'
    if not found and re.search('worst|highest|most|best|lowest|clean|least|top', s):
        low = bool(re.search('best|lowest|clean|least', s))
        r = sorted((k for k in E if k[0]=='c' and year_mean(k,i,y) is not None), key=lambda k: year_mean(k,i,y), reverse=not low)
        return ('Lowest' if low else 'Highest')+when+': '+'; '.join(map(say, r[:5]))
    if not found: return 'Name a city or station ID. You can ask for averages, peaks, trends, rankings or health advice.'
    k = found[0]
    if re.search('forecast|predict|future|tomorrow', s): return 'Choose the place above and open the Forecast tab.'
    if re.search('health|safe|advice|mask|exercise', s): return advise(k, y)
    if re.search('max|peak|highest|worst', s):
        p = peak(k, i, y)
        return f'Highest daily {V[i]} in {name(k)}: {fmt(p[2])} {unit(i)} on {p[3]}.' if p else 'No data for that.'
    if re.search('trend|year|change', s) and not y:
        return f'{name(k)} {V[i]} by year: '+', '.join(f'{yr}: {r[str(i)][0] if str(i) in r else "no data"}' for yr, r in E[k]['y'].items())
    return '; '.join(map(say, found))+when

def state(query):
    s = {'level':'c','place':'c_Delhi','v':str(AQI),'res':'d','year':'','tab':'Trend','page':'0'}
    s.update({k: v[0] for k, v in parse_qs(query).items() if k in s})
    if s['level'] not in ('c','s'): s['level'] = 'c'
    if s['place'] not in E or s['place'][0] != s['level']:
        s['place'] = next(k for k in E if k[0] == s['level'])
    if s['v'] not in map(str, range(13)): s['v'] = str(AQI)
    if s['res'] not in ('d','h'): s['res'] = 'd'
    if s['year'] not in ['',*YEARS]: s['year'] = ''
    if s['tab'] not in TABS: s['tab'] = 'Trend'
    if not s['page'].lstrip('-').isdigit(): s['page'] = '0'
    return s

def page(s):
    def select(key, label, items):
        o = ''.join(f'<option value="{escape(v)}"{" selected" if v==s[key] else ""}>{escape(t)}</option>' for v, t in items)
        return f'<label>{label}<select name="{key}" onchange="this.form.submit()">{o}</select></label>'
    form = select('level','Level',[('c','City'),('s','Station')]) + select('place','Place',[(k,name(k)) for k in E if k[0]==s['level']]) + select('v','Variable',[(str(n),v) for n,v in enumerate(V)]) + select('res','Data',[('d','Daily records'),('h','Hourly records')]) + select('year','Year',[('','All years')]+[(y,y) for y in YEARS])
    tabs = ''.join(f'<button name="tab" value="{t}" class="{"on" if t==s["tab"] else ""}">{t}</button>' for t in TABS)
    hidden = ''.join(f'<input type="hidden" name="{k}" value="{escape(v)}">' for k, v in s.items())
    log = ''.join(f'<p class="me">{escape(q)}</p><p>{escape(a)}</p>' for q, a in reversed(LOG))
    ns = sum(k[0]=='s' for k in E)
    return f'''<!doctype html><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>DOOMPOLLUTANT</title><link rel="stylesheet" href="/style.css">
<h1>DOOMPOLLUTANT</h1><p>Air quality in India, 2015 to mid 2020. {len(E)-ns} cities, {ns} stations with readings (of {len(M["stations"])} listed).</p>
<div class="wrap"><main><form><div class="bar">{form}<input type="hidden" name="tab" value="{s["tab"]}"></div></form>
<form>{"".join(f'<input type="hidden" name="{k}" value="{escape(s[k])}">' for k in ("level","place","v","res","year"))}<nav>{tabs}</nav></form>
<section>{view(s)}</section><section>{health(s["place"], s["year"])}</section></main>
<aside><h2>Ask the data agent</h2><form method="post" action="/?{escape(urlencode(s))}"><div class="bar"><input name="q" placeholder="worst city for PM2.5 in 2019" required><button>Ask</button></div></form><div id="log">{log}</div></aside></div>'''

class Handler(BaseHTTPRequestHandler):
    def send(self, body, kind='text/html', extra=None):
        self.send_response(200)
        self.send_header('Content-Type', kind+'; charset=utf-8')
        if extra: self.send_header('Content-Disposition', extra)
        self.end_headers()
        self.wfile.write(body.encode())
    def do_GET(self):
        u = urlparse(self.path)
        if u.path == '/style.css':
            return self.send((ROOT/'style.css').read_text()+'a{color:var(--g)}', 'text/css')
        s = state(u.query)
        if u.path == '/csv':
            res = s['res']
            rows = rows_for(load(s['place'], res), s['year'], res == 'h')
            text = '\n'.join(','.join(map(str, r)) for r in [['Time',*V,'AQI_Bucket'], *rows])
            return self.send(text, 'text/csv', f'attachment; filename="{s["place"]}.csv"')
        self.send(page(s))
    def do_POST(self):
        q = parse_qs(self.rfile.read(int(self.headers['Content-Length'])).decode()).get('q',[''])[0][:300]
        if q: LOG.append((q, answer(q)))
        self.send(page(state(urlparse(self.path).query)))
    def log_message(self, *a): pass

if __name__ == '__main__':
    server = ThreadingHTTPServer(('127.0.0.1', 8000), Handler)
    print('DOOMPOLLUTANT is running at http://127.0.0.1:8000  (Ctrl+C to stop)')
    webbrowser.open('http://127.0.0.1:8000')
    server.serve_forever()
