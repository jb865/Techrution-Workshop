"""First-party, pseudonymous analytics. No raw IP address is persisted."""
import ipaddress, os, re, time, uuid, math, json, hmac
from pathlib import Path
from urllib.parse import urlsplit, unquote

ROOT = Path(__file__).resolve().parent
STAGES = ('visit', 'details', 'booking', 'submitted')
# Keep pre-launch/test analytics separate without deleting any historical records.
SITE = 'workshops_live_v2'

def eligible(req):
    if req.session.get('admin') or req.session.get('analytics_off'): return False
    ua=req.headers.get('user-agent','')
    if not ua or re.search(r'bot|crawler|spider|headless|playwright|puppeteer|selenium|curl|wget|python-requests|httpx|uptime|vercel|lighthouse|preview|facebookexternalhit|slackbot|discordbot',ua,re.I): return False
    if req.headers.get('sec-fetch-site','')=='cross-site': return False
    return True

def initialize(c):
    c.executescript('''
    CREATE TABLE IF NOT EXISTS analytics_visitors(
      site TEXT NOT NULL, vid TEXT NOT NULL, source TEXT NOT NULL,
      country TEXT NOT NULL DEFAULT '', city TEXT NOT NULL DEFAULT '',
      lat REAL, lon REAL, first_seen REAL NOT NULL, last_seen REAL NOT NULL,
      page TEXT NOT NULL, PRIMARY KEY(site,vid));
    CREATE TABLE IF NOT EXISTS analytics_events(
      id INTEGER PRIMARY KEY, site TEXT NOT NULL, vid TEXT NOT NULL,
      kind TEXT NOT NULL, page TEXT NOT NULL, ts REAL NOT NULL);
    CREATE INDEX IF NOT EXISTS analytics_events_lookup ON analytics_events(site,vid,kind,ts);
    CREATE INDEX IF NOT EXISTS analytics_live ON analytics_visitors(site,last_seen);
    CREATE TABLE IF NOT EXISTS analytics_booking_links(
      booking_id TEXT PRIMARY KEY, site TEXT NOT NULL, vid TEXT NOT NULL);
    ''')

def visitor_id(req):
    if not req.session.get('visitor_id'):
        req.session['visitor_id'] = uuid.uuid4().hex
    return req.session['visitor_id']

def safe_label(s, fallback='Unknown', limit=90):
    return (re.sub(r'[^\w .:/()&+\-]', '', str(s or ''), flags=re.UNICODE).strip()[:limit] or fallback)

def traffic_source(req):
    if req.query_params.get('utm_source'):
        return safe_label(req.query_params['utm_source'], 'Direct / unknown', 60)
    try:
        host = urlsplit(req.headers.get('referer', '')).hostname or ''
        own = req.url.hostname or ''
    except ValueError:
        host = own = ''
    if not host or host == own: return 'Direct / unknown'
    return safe_label(host, 'Direct / unknown', 80)

def locate(req):
    # The proxy must be trusted explicitly by the deployment; never read arbitrary forwarded headers here.
    if os.getenv('VERCEL') == '1':
        country = req.headers.get('x-vercel-ip-country', '')[:2].upper()
        city = safe_label(unquote(req.headers.get('x-vercel-ip-city', '')), '', 70)
        try:
            lat = float(req.headers.get('x-vercel-ip-latitude', ''))
            lon = float(req.headers.get('x-vercel-ip-longitude', ''))
            if not (-90 <= lat <= 90 and -180 <= lon <= 180): lat = lon = None
        except ValueError: lat = lon = None
        return country, city, lat, lon
    ip = req.client.host if req.client else '' 
    try:
        if not ipaddress.ip_address(ip).is_global: return '', '', None, None
    except ValueError: return '', '', None, None
    dbpath = os.getenv('GEOIP_CITY_DB', '')
    if not dbpath: return '', '', None, None
    try:
        import maxminddb
        with maxminddb.open_database(dbpath) as reader:
            r = reader.get(ip) or {}
        country = r.get('country', {}).get('iso_code', '')
        city = r.get('city', {}).get('names', {}).get('en', '')
        loc = r.get('location', {})
        lat, lon = loc.get('latitude'), loc.get('longitude')
        return country, safe_label(city, '', 70), lat, lon
    except Exception:
        return '', '', None, None

def record(c, site, vid, kind, page, source='Direct / unknown', geo=('', '', None, None), ts=None):
    ts = time.time() if ts is None else ts
    country, city, lat, lon = geo
    previous = c.execute('SELECT page,last_seen FROM analytics_visitors WHERE site=? AND vid=?',(site,vid)).fetchone()
    c.execute('''INSERT INTO analytics_visitors(site,vid,source,country,city,lat,lon,first_seen,last_seen,page)
      VALUES(?,?,?,?,?,?,?,?,?,?) ON CONFLICT(site,vid) DO UPDATE SET
      last_seen=excluded.last_seen,page=excluded.page,
      country=CASE WHEN excluded.country!='' THEN excluded.country ELSE analytics_visitors.country END,
      city=CASE WHEN excluded.city!='' THEN excluded.city ELSE analytics_visitors.city END,
      lat=COALESCE(excluded.lat,analytics_visitors.lat),lon=COALESCE(excluded.lon,analytics_visitors.lon)''',
      (site,vid,source,country,city,lat,lon,ts,ts,page))
    # Heartbeats refresh activity without inflating page views. Log genuine transitions.
    if kind == 'heartbeat':
        if previous and previous['page'] != page: kind='page'
        else: return
    if kind == 'page' and previous and previous['page']==page and ts-previous['last_seen']<2: return
    c.execute('INSERT INTO analytics_events(site,vid,kind,page,ts) VALUES(?,?,?,?,?)',(site,vid,kind,page,ts))

def own_event(c, req, kind, page):
    if not eligible(req): return None
    vid=visitor_id(req)
    existing=c.execute('SELECT 1 FROM analytics_visitors WHERE site=? AND vid=?',(SITE,vid)).fetchone()
    geo=('', '', None, None) if existing else locate(req)
    record(c,SITE,vid,kind,page,req.session.get('analytics_source') or traffic_source(req),geo)
    return vid

def summarize(c, site=SITE, days=30):
    now=time.time(); start=now-days*86400; live=now-90
    # Cohort: first seen in period, so funnel stages share a denominator.
    visitors=c.execute('SELECT * FROM analytics_visitors WHERE site=? AND first_seen>=?',(site,start)).fetchall()
    total=len(visitors)
    stages={k:0 for k in STAGES}; stages['visit']=total
    for k in STAGES[1:]:
        stages[k]=c.execute('''SELECT count(DISTINCT e.vid) AS n FROM analytics_events e JOIN analytics_visitors v ON e.site=v.site AND e.vid=v.vid WHERE e.site=? AND e.kind=? AND v.first_seen>=?''',(site,k,start)).fetchone()['n']
    stages['approved']=c.execute('''SELECT count(DISTINCT l.vid) AS n FROM analytics_booking_links l JOIN bookings b ON b.id=l.booking_id JOIN analytics_visitors v ON v.site=l.site AND v.vid=l.vid WHERE l.site=? AND v.first_seen>=? AND b.status='Approved' ''',(site,start)).fetchone()['n']
    def rows(sql, params): return [dict(x) for x in c.execute(sql,params)]
    cities=rows('''SELECT city, country, avg(lat) AS lat,avg(lon) AS lon,count(*) AS count FROM analytics_visitors WHERE site=? AND first_seen>=? GROUP BY country,city ORDER BY count DESC,city''',(site,start))
    sources=rows('SELECT source AS name,count(*) AS count FROM analytics_visitors WHERE site=? AND first_seen>=? GROUP BY source ORDER BY count DESC LIMIT 30',(site,start))
    pages=rows('SELECT page AS name,count(*) AS count FROM analytics_visitors WHERE site=? AND last_seen>=? GROUP BY page ORDER BY count DESC',(site,live))
    views=rows('SELECT page AS name,count(*) AS count FROM analytics_events WHERE site=? AND ts>=? AND kind IN (\'visit\',\'page\',\'details\',\'booking\') GROUP BY page ORDER BY count DESC LIMIT 30',(site,start))
    # Session transitions (observed chronological steps, not geographic travel routes).
    routes=rows('''WITH seq AS (SELECT page,lag(page) OVER(PARTITION BY vid ORDER BY ts,id) AS previous FROM analytics_events WHERE site=? AND ts>=? AND kind IN ('visit','page','details','booking','submitted')) SELECT previous AS source,page AS destination,count(*) AS count FROM seq WHERE previous IS NOT NULL AND previous!=page GROUP BY previous,page ORDER BY count DESC LIMIT 30''',(site,start))
    counts={'submitted':0,'approved':0,'pending':0,'rejected':0,'revenue':0}
    if site==SITE:
        from datetime import datetime
        from zoneinfo import ZoneInfo
        cutoff=datetime.fromtimestamp(start,ZoneInfo('Asia/Karachi')).isoformat(timespec='seconds')
        # ISO timestamps stored in PKT; SQLite julianday normalizes offsets.
        counts=dict(c.execute('''SELECT count(*) AS submitted,coalesce(sum(CASE WHEN status='Approved' THEN 1 ELSE 0 END),0) AS approved,coalesce(sum(CASE WHEN status='Pending' THEN 1 ELSE 0 END),0) AS pending,coalesce(sum(CASE WHEN status='Rejected' THEN 1 ELSE 0 END),0) AS rejected,coalesce(sum(CASE WHEN status='Approved' THEN 499 ELSE 0 END),0) AS revenue FROM bookings WHERE created_at>=?''',(cutoff,)).fetchone())
    return {'site':site,'days':days,'visitors':total,'live':sum(x['count'] for x in pages),'stages':stages,'cities':cities,'sources':sources,'pages':pages,'views':views,'routes':routes,'payments':counts,'geo_configured':os.getenv('VERCEL')=='1' or bool(os.getenv('GEOIP_CITY_DB') and Path(os.environ['GEOIP_CITY_DB']).is_file()),'generated_at':now}
