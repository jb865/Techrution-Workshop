"""Techrution workshop portal. Run: uvicorn app:app --host 127.0.0.1 --port 8000"""
import os, sqlite3, secrets, hmac, re, uuid, io, csv, json, time, logging
from urllib.parse import urlencode
import analytics as insights
from database import connect, POSTGRES, IntegrityError
from pathlib import Path
from datetime import datetime, date, timedelta, timezone
from zoneinfo import ZoneInfo
from contextlib import contextmanager
from fastapi import FastAPI, Request, Form, UploadFile, File, HTTPException
from fastapi.responses import HTMLResponse, RedirectResponse, Response, StreamingResponse
from fastapi.staticfiles import StaticFiles
from starlette.middleware.sessions import SessionMiddleware
from jinja2 import Environment, FileSystemLoader, select_autoescape
from PIL import Image, ImageOps, UnidentifiedImageError

ROOT = Path(__file__).resolve().parent
DATA = Path(os.environ.get('DATA_DIR', ROOT / 'data')).resolve()
ON_VERCEL = os.getenv('VERCEL') == '1'
if ON_VERCEL and not POSTGRES:
    raise RuntimeError('Set DATABASE_URL to a persistent PostgreSQL database before deploying.')
if not POSTGRES or not os.getenv('SESSION_SECRET'):
    DATA.mkdir(parents=True, exist_ok=True)
DB = DATA / 'portal.sqlite3'
TZ = ZoneInfo('Asia/Karachi')
FEE = 499
ACCOUNT = '03136024723'
ACCOUNT_TITLE = 'Muhmammad Junaid Ali Qureshi'
MAX_UPLOAD = 4 * 1024 * 1024
Image.MAX_IMAGE_PIXELS = 25_000_000
# Configure the institute's chosen admin password explicitly for public hosting.
ADMIN_PASSWORD = os.getenv('ADMIN_PASSWORD', '7322' if not ON_VERCEL else '')
if ON_VERCEL and (not ADMIN_PASSWORD or len(os.getenv('SESSION_SECRET','')) < 32):
    raise RuntimeError('Set ADMIN_PASSWORD and SESSION_SECRET (32+ characters) for public hosting.')
secret_path = DATA / '.session_secret'
if not os.getenv('SESSION_SECRET') and not secret_path.exists():
    try:
        fd = os.open(secret_path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        with os.fdopen(fd,'w') as f: f.write(secrets.token_hex(32))
    except FileExistsError: pass
SECRET = os.getenv('SESSION_SECRET') or secret_path.read_text().strip()
app = FastAPI(title='Techrution Workshops', docs_url=None, redoc_url=None, openapi_url=None)
app.add_middleware(SessionMiddleware, secret_key=SECRET, session_cookie='techrution_session_v2', same_site='lax', https_only=ON_VERCEL or os.getenv('HTTPS_ONLY')=='1', max_age=8*3600)
app.mount('/static', StaticFiles(directory=ROOT/'static'), name='static')
env = Environment(loader=FileSystemLoader(ROOT/'templates'), autoescape=select_autoescape(['html','xml']))
# Use the institute's actual uploaded logo when available; otherwise use plain text branding.
env.globals['brand_logo'] = next(('/static/brand-logo'+ext for ext in ('.png','.webp','.jpg','.svg') if (ROOT/'static'/('brand-logo'+ext)).is_file()), '')

SEEDS = [
 ('etsy','Etsy Selling Workshop','E-commerce','Build your foundation for selling handmade, creative and digital products.','Shop setup and policies\nProduct research and niche selection\nListings, tags and Etsy SEO\nPricing and order management'),
 ('amazon','Amazon Selling Workshop','E-commerce','Understand the essentials of selling on the Amazon marketplace.','Seller account fundamentals\nProduct and market research\nListing optimization\nFulfillment and selling costs'),
 ('ebay','eBay Selling Workshop','E-commerce','Learn how to list products and manage an eBay selling business.','Account and marketplace basics\nProduct sourcing and research\nListing creation and pricing\nOrders, shipping and customer service'),
 ('shopify', 'Shopify Store Workshop', 'E-commerce', 'Learn the essentials of building a Shopify store, from product setup to launch preparation.', 'Shopify dashboard and store settings\nProduct listings and collections\nTheme customization and navigation\nPayment eligibility, shipping and launch checklist'),
 ('tiktok-shop', 'TikTok Shop Workshop', 'E-commerce', 'Explore social commerce, product listings and short-form content for TikTok Shop.', 'Seller eligibility and market requirements\nProduct research and catalog setup\nShort-form content and affiliate basics\nOrders, performance and policy compliance'),
 ('daraz', 'Daraz Selling Workshop', 'E-commerce', 'Understand the steps involved in selling products through Daraz and managing online orders.', 'Seller Center and account requirements\nProduct sourcing and pricing\nProduct listings and promotions\nOrder fulfillment, returns and seller metrics'),
 ('digital-marketing', 'Digital Marketing Workshop', 'Digital skills', 'Explore how to plan digital campaigns and measure their performance using practical marketing fundamentals.', 'Audience research and campaign planning\nSocial media content strategy\nMeta and Google Ads fundamentals\nTracking, budgets and performance metrics'),
 ('freelancing', 'Freelancing Workshop', 'Digital skills', 'Learn to package a service, build a portfolio and approach clients professionally.', 'Choosing a service and target client\nPortfolio and profile optimization\nWriting proposals and pricing services\nClient communication and project delivery'),
 ('wordpress', 'WordPress Website Workshop', 'Web development', 'Understand how to create, customize and maintain a website using WordPress.', 'Domain, hosting and WordPress setup\nThemes, pages and navigation\nPlugins and essential website settings\nSecurity, backups and launch checklist'),
]

def db():
    return connect(DB)

def init():
    with db() as c:
        if POSTGRES: c.execute('BEGIN IMMEDIATE')
        c.executescript('''CREATE TABLE IF NOT EXISTS workshops(id INTEGER PRIMARY KEY, slug TEXT UNIQUE NOT NULL, title TEXT NOT NULL, category TEXT NOT NULL, description TEXT NOT NULL, topics TEXT NOT NULL, start_date TEXT NOT NULL DEFAULT '', start_time TEXT NOT NULL DEFAULT '', venue TEXT NOT NULL DEFAULT '', active INTEGER NOT NULL DEFAULT 1);
        CREATE TABLE IF NOT EXISTS bookings(id TEXT PRIMARY KEY, workshop_id INTEGER NOT NULL REFERENCES workshops(id), workshop_title TEXT NOT NULL, session_date TEXT NOT NULL, session_time TEXT NOT NULL, name TEXT NOT NULL, phone TEXT NOT NULL, email TEXT NOT NULL, receipt BLOB NOT NULL, receipt_hash TEXT NOT NULL UNIQUE, status TEXT NOT NULL DEFAULT 'Pending', created_at TEXT NOT NULL, approved_at TEXT, sheet_status TEXT NOT NULL DEFAULT 'Not applicable', sheet_error TEXT NOT NULL DEFAULT '');
        CREATE TABLE IF NOT EXISTS login_attempts(ip TEXT PRIMARY KEY, attempts INTEGER NOT NULL, expires REAL NOT NULL);
        CREATE UNIQUE INDEX IF NOT EXISTS unique_student_session ON bookings(workshop_id, session_date, lower(email)) WHERE status != 'Rejected';''')
        c.execute('CREATE TABLE IF NOT EXISTS portal_settings (setting_key TEXT PRIMARY KEY, setting_value TEXT NOT NULL)')
        insights.initialize(c)
        for seed in SEEDS: c.execute('INSERT INTO workshops(slug,title,category,description,topics) VALUES(?,?,?,?,?) ON CONFLICT(slug) DO NOTHING',seed)
init()

def now(): return datetime.now(TZ)
def timestamp(): return now().isoformat(timespec='seconds')
CLASS_TIMES = (('11:00','Morning · 11:00 AM'),('18:00','Evening · 6:00 PM'))

def session_options(w, current=None):
    if not w['start_date']: return []
    first=date.fromisoformat(w['start_date']); current=current or now()
    days=max(0,(current.date()-first).days)
    base=first+timedelta(days=(days//5)*5)
    result=[]
    for time_value, label in CLASS_TIMES:
        next_date=base
        if datetime.combine(next_date,datetime.strptime(time_value,'%H:%M').time(),TZ)<=current:
            next_date+=timedelta(days=5)
        result.append({'date':next_date.isoformat(),'time':time_value,'label':next_date.strftime('%d %b %Y')+' · '+label+' PKT','value':next_date.isoformat()+'|'+time_value})
    return sorted(result,key=lambda x:(x['date'],x['time']))

def session_for(w):
    slots=session_options(w)
    return slots[0]['date'] if slots else None

def workshop_view(w):
    d=dict(w); d['slots']=session_options(w)
    d['next_date']=d['slots'][0]['date'] if d['slots'] else None
    d['date_label']=date.fromisoformat(d['next_date']).strftime('%d %b %Y') if d['next_date'] else 'Date to be announced'
    d['time_label']='Morning 11 AM / Evening 6 PM'
    d['topics_list']=[x.strip() for x in d['topics'].splitlines() if x.strip()]; return d

def bookings_open():
    return not ON_VERCEL or (os.getenv('BOOKINGS_OPEN')=='1' and len(ADMIN_PASSWORD)>=12)

def csrf(req):
    if 'csrf' not in req.session: req.session['csrf']=secrets.token_urlsafe(32)
    return req.session['csrf']
def check_csrf(req,token):
    if not token or not hmac.compare_digest(str(req.session.get('csrf','')).encode('utf-8'),token.encode('utf-8')): raise HTTPException(403,'Invalid form token. Refresh the page and try again.')
def admin_only(req):
    if not req.session.get('admin') or not ADMIN_PASSWORD: raise HTTPException(403,'Admin login required.')
def render(req, template, **kwargs):
    return HTMLResponse(env.get_template(template).render(csrf=csrf(req), fee=FEE, account=ACCOUNT, account_title=ACCOUNT_TITLE, **kwargs))
def redirect(url): return RedirectResponse(url,status_code=303)
def whatsapp_contact(c):
    row=c.execute("SELECT setting_value FROM portal_settings WHERE setting_key='whatsapp_number'").fetchone()
    number=row['setting_value'] if row else os.getenv('WHATSAPP_NUMBER','')
    return number if re.fullmatch(r'[1-9][0-9]{7,14}',number or '') else ''

def home(req, error='', success='', status=200, confirmation=None):
    with db() as c:
        ws=[workshop_view(w) for w in c.execute('SELECT * FROM workshops WHERE active=1 ORDER BY id')]
        number=whatsapp_contact(c)
    whatsapp_url=''
    if confirmation and number:
        message="Hello Techrution! I have submitted my workshop booking. Reference: "+confirmation['reference']+". Workshop: "+confirmation['workshop']+". Session: "+confirmation['date']+" at "+confirmation['time']+" PKT. Please verify my registration."
        whatsapp_url="https://wa.me/"+number+"?"+urlencode({'text':message})
    r=render(req,'index.html',workshops=ws,error=error,success=success,preview=False,booking_enabled=bookings_open(),whatsapp_url=whatsapp_url); r.status_code=status; return r

@app.middleware('http')
async def secure_headers(req,call_next):
    if req.method=='POST':
        try:
            if int(req.headers.get('content-length','0'))>MAX_UPLOAD+100_000: return Response('Upload too large (4 MB maximum).',413)
        except ValueError: return Response('Invalid request.',400)
    try:
        response=await call_next(req)
    except Exception as exc:
        logging.getLogger('techrution').error('Request failed: %s %s (%s)',req.method,req.url.path,type(exc).__name__)
        raise
    response.headers['X-Content-Type-Options']='nosniff'
    response.headers['X-Frame-Options']='DENY'
    response.headers['Referrer-Policy']='same-origin'
    response.headers['Content-Security-Policy']="default-src 'self'; img-src 'self' data:; style-src 'self'; script-src 'self'; form-action 'self'; frame-ancestors 'none'; base-uri 'none'"
    if req.url.path.startswith('/admin') or req.url.path=='/': response.headers['Cache-Control']='no-store'
    return response

@app.get('/health')
def health():
    return {'service':'techrution-workshops','status':'ready'}

@app.get('/',response_class=HTMLResponse)
def index(req:Request):
    confirmation=req.session.get('booking_confirmation')
    if not isinstance(confirmation,dict) or confirmation.get('reference')!=req.query_params.get('submitted'):
        confirmation=None
    reference=confirmation['reference'] if confirmation else ''
    if req.query_params.get('analytics')=='off':
        req.session['analytics_off']=True
    if not req.session.get('analytics_source'):
        req.session['analytics_source']=insights.traffic_source(req)
    return home(req,success=f'Booking received! Reference: {reference}. Payment verification is pending.' if reference else '',confirmation=confirmation)

@app.post('/book')
def book(req:Request, token:str=Form(...), workshop_id:int=Form(...), session_slot:str=Form(...), name:str=Form(...), phone:str=Form(...), email:str=Form(...), receipt:UploadFile=File(...), consent:str=Form(...)):
    check_csrf(req,token)
    if not bookings_open(): return home(req,error='Registration is not open yet.',status=403)
    name=name.strip(); phone=re.sub(r'[\s-]','',phone); email=email.strip().lower()
    if not 2<=len(name)<=100 or not re.fullmatch(r'(?:\+92|0)3\d{9}',phone) or len(email)>254 or not re.fullmatch(r'[^\s@]+@[^\s@]+\.[^\s@]+',email) or consent!='yes':
        return home(req,error='Please enter a valid name, Pakistani mobile number, email and consent.',status=400)
    raw=receipt.file.read(MAX_UPLOAD+1)
    if len(raw)>MAX_UPLOAD or not raw: return home(req,error='Choose a payment screenshot up to 4 MB.',status=400)
    try:
        with Image.open(io.BytesIO(raw)) as image:
            if image.format not in ('PNG','JPEG','WEBP') or image.width*image.height>25_000_000: raise ValueError()
            image.load(); image=ImageOps.exif_transpose(image).convert('RGB'); image.thumbnail((1800,1800)); buf=io.BytesIO(); image.save(buf,'JPEG',quality=88); cleaned=buf.getvalue()
    except (ValueError, OSError, UnidentifiedImageError, Image.DecompressionBombError): return home(req,error='Upload a valid JPG, PNG or WEBP screenshot.',status=400)
    import hashlib
    digest=hashlib.sha256(raw).hexdigest(); bid=uuid.uuid4().hex
    with db() as c:
        w=c.execute('SELECT * FROM workshops WHERE id=? AND active=1',(workshop_id,)).fetchone()
        slot=next((s for s in session_options(w) if s['value']==session_slot),None) if w else None
        if not slot: return home(req,error='This session is no longer available. Refresh and select the current session.',status=400)
        session_date,session_time=slot['date'],slot['time']
        try:
            c.execute('INSERT INTO bookings(id,workshop_id,workshop_title,session_date,session_time,name,phone,email,receipt,receipt_hash,created_at) VALUES(?,?,?,?,?,?,?,?,?,?,?)',(bid,w['id'],w['title'],session_date,session_time,name,phone,email,cleaned,digest,timestamp()))
        except IntegrityError:
            c.rollback()
            return home(req,error='This screenshot or email is already registered for the selected session.',status=409)
        if insights.eligible(req):
            vid=insights.visitor_id(req)
            if not c.execute("SELECT 1 FROM analytics_events WHERE site=? AND vid=? AND kind='booking'",(insights.SITE,vid)).fetchone():
                insights.own_event(c,req,'booking',w['title']+' / Booking')
            vid=insights.own_event(c,req,'submitted',w['title']+' / Payment submitted')
            if vid: c.execute('INSERT INTO analytics_booking_links VALUES(?,?,?)',(bid,insights.SITE,vid))
    req.session['booking_confirmation']={'reference':bid[:12],'workshop':w['title'],'date':session_date,'time':session_time}
    return redirect('/?submitted='+bid[:12]+'#booking-notice')

@app.get('/admin/login')
def login_page(req:Request):
    if req.session.get('admin') and ADMIN_PASSWORD: return redirect('/admin')
    return render(req,'login.html',error='',configured=bool(ADMIN_PASSWORD))
@app.post('/admin/login')
def login(req:Request, token:str=Form(...), password:str=Form(...)):
    check_csrf(req,token)
    ip=(req.headers.get('x-real-ip') if ON_VERCEL else '') or (req.client.host if req.client else 'unknown')
    ip=hmac.new(SECRET.encode(),ip.encode(),'sha256').hexdigest()
    with db() as c:
        c.execute('BEGIN IMMEDIATE')
        current=time.time()
        c.execute('DELETE FROM login_attempts WHERE expires<=?',(current,))
        attempt=c.execute('SELECT * FROM login_attempts WHERE ip=?',(ip,)).fetchone()
        if attempt and attempt['attempts']>=5:
            response=render(req,'login.html',error='Too many sign-in attempts. Try again in 15 minutes.',configured=bool(ADMIN_PASSWORD)); response.status_code=429; return response
        if not ADMIN_PASSWORD or not hmac.compare_digest(password.encode('utf-8'),ADMIN_PASSWORD.encode('utf-8')):
            c.execute('INSERT INTO login_attempts(ip,attempts,expires) VALUES(?,1,?) ON CONFLICT(ip) DO UPDATE SET attempts=attempts+1',(ip,current+900))
            return render(req,'login.html',error='Invalid password.',configured=bool(ADMIN_PASSWORD))
        c.execute('DELETE FROM login_attempts WHERE ip=?',(ip,))
    req.session.clear(); req.session['admin']=True; csrf(req); return redirect('/admin')
@app.post('/admin/logout')
def logout(req:Request,token:str=Form(...)):
    check_csrf(req,token); req.session.clear(); return redirect('/')

def dashboard(req,error='',message=''):
    admin_only(req)
    with db() as c:
        ws=[workshop_view(w) for w in c.execute('SELECT * FROM workshops ORDER BY id')]
        whatsapp_number=whatsapp_contact(c)
        bookings=[dict(r) for r in c.execute("SELECT id,workshop_title,session_date,session_time,name,phone,email,status,created_at,approved_at,sheet_status,sheet_error FROM bookings ORDER BY CASE status WHEN 'Pending' THEN 0 WHEN 'Approved' THEN 1 ELSE 2 END, created_at DESC")]
    counts={s:sum(r['status']==s for r in bookings) for s in ['Pending','Approved','Rejected']}
    return render(req,'admin.html',workshops=ws,bookings=bookings,counts=counts,error=error,message=message,whatsapp_number=whatsapp_number,sheet_configured=bool(os.getenv('GOOGLE_SHEET_ID') and (os.getenv('GOOGLE_APPLICATION_CREDENTIALS') or os.getenv('GOOGLE_SERVICE_ACCOUNT_JSON'))))
@app.get('/admin')
def admin(req:Request):
    if not req.session.get('admin'): return redirect('/admin/login')
    return dashboard(req,message=req.query_params.get('message',''))
@app.post('/admin/contact')
def save_contact(req:Request,token:str=Form(...),whatsapp_number:str=Form('')):
    admin_only(req); check_csrf(req,token)
    raw=re.sub(r'[\s()+-]','',whatsapp_number)
    if raw.startswith('03') and len(raw)==11: raw='92'+raw[1:]
    if raw and not re.fullmatch(r'[1-9][0-9]{7,14}',raw):
        return dashboard(req,error='Enter a valid WhatsApp number in international format.')
    with db() as c:
        c.execute("INSERT INTO portal_settings(setting_key,setting_value) VALUES(?,?) ON CONFLICT(setting_key) DO UPDATE SET setting_value=excluded.setting_value",('whatsapp_number',raw))
    return redirect('/admin?message=WhatsApp+contact+saved')

@app.post('/admin/workshops')
def save_workshop(req:Request,token:str=Form(...),wid:int=Form(0),slug:str=Form(...),title:str=Form(...),category:str=Form(...),description:str=Form(...),topics:str=Form(...),start_date:str=Form(''),start_time:str=Form(''),active:int=Form(0)):
    admin_only(req); check_csrf(req,token)
    slug=re.sub(r'[^a-z0-9-]','',slug.lower().strip())
    if not slug or len(slug)>60 or not title.strip() or len(title)>120 or not category.strip() or len(category)>80 or not description.strip() or len(description)>1500 or not topics.strip() or len(topics)>3000: return dashboard(req,error='Complete all workshop fields with valid lengths.')
    try:
        if start_date: date.fromisoformat(start_date)
    except ValueError: return dashboard(req,error='Provide a valid first session date, or leave it blank.')
    values=(slug,title.strip(),category.strip(),description.strip(),topics.strip(),start_date,'11:00,18:00' if start_date else '','',int(bool(active)))
    try:
        with db() as c:
            if wid: c.execute('UPDATE workshops SET slug=?,title=?,category=?,description=?,topics=?,start_date=?,start_time=?,venue=?,active=? WHERE id=?',(*values,wid))
            else: c.execute('INSERT INTO workshops(slug,title,category,description,topics,start_date,start_time,venue,active) VALUES(?,?,?,?,?,?,?,?,?)',values)
    except IntegrityError: return dashboard(req,error='That workshop ID already exists.')
    return redirect('/admin?message=Workshop+saved')

@app.get('/admin/receipt/{bid}')
def get_receipt(req:Request,bid:str):
    admin_only(req)
    with db() as c: row=c.execute('SELECT receipt FROM bookings WHERE id=?',(bid,)).fetchone()
    if not row: raise HTTPException(404)
    return Response(bytes(row['receipt']),media_type='image/jpeg',headers={'Content-Disposition':'inline; filename="payment-receipt.jpg"','Cache-Control':'no-store'})

SHEET_HEADERS=['Booking ID','Name','Phone','Email','Workshop','Session Date','Session Time (PKT)','Fee PKR','Status','Approved At (PKT)']
def sheet_row(b): return [b['id'],b['name'],b['phone'],b['email'],b['workshop_title'],b['session_date'],b['session_time'],FEE,b['status'],b['approved_at']]
def sync_sheet(c,bid):
    """Called within BEGIN IMMEDIATE, serialize sync/retry and check ID before append."""
    b=c.execute("SELECT * FROM bookings WHERE id=? AND status='Approved'",(bid,)).fetchone()
    if not b: return
    if b['sheet_status']=='Synced': return
    try:
        sid=os.environ['GOOGLE_SHEET_ID']; cred=os.getenv('GOOGLE_APPLICATION_CREDENTIALS'); inline=os.getenv('GOOGLE_SERVICE_ACCOUNT_JSON')
        import google.oauth2.service_account
        from google.auth.transport.requests import AuthorizedSession
        from urllib.parse import quote
        scopes=['https://www.googleapis.com/auth/spreadsheets']
        credentials=(google.oauth2.service_account.Credentials.from_service_account_info(json.loads(inline),scopes=scopes) if inline else google.oauth2.service_account.Credentials.from_service_account_file(cred,scopes=scopes))
        session=AuthorizedSession(credentials)
        tab=os.getenv('GOOGLE_SHEET_TAB','Approved'); range_=quote("'"+tab.replace("'","''")+"'!A:A",safe=''); base=f'https://sheets.googleapis.com/v4/spreadsheets/{sid}/values/'
        response=session.get(base+range_,timeout=15); response.raise_for_status(); values=response.json().get('values',[])
        if not values:
            header_range=quote("'"+tab.replace("'","''")+"'!A1:J1",safe='')
            response=session.put(base+header_range,params={'valueInputOption':'RAW'},json={'values':[SHEET_HEADERS]},timeout=15); response.raise_for_status()
        elif not values[0] or values[0][0]!='Booking ID': raise ValueError('Expected Booking ID in cell A1. Use a dedicated empty tab.')
        if not any(r and r[0]==bid for r in values[1:]):
            append_range=quote("'"+tab.replace("'","''")+"'!A:J",safe='')
            response=session.post(base+append_range+':append',params={'valueInputOption':'RAW','insertDataOption':'INSERT_ROWS'},json={'values':[sheet_row(b)]},timeout=15); response.raise_for_status()
        c.execute("UPDATE bookings SET sheet_status='Synced',sheet_error='' WHERE id=?",(bid,))
    except Exception as e:
        error='Google Sheets not configured. Set Sheet ID and credentials.' if not os.getenv('GOOGLE_SHEET_ID') or not (os.getenv('GOOGLE_APPLICATION_CREDENTIALS') or os.getenv('GOOGLE_SERVICE_ACCOUNT_JSON')) else 'Google Sheets sync failed. Check credentials, tab name and sharing, then retry.'
        c.execute("UPDATE bookings SET sheet_status='Needs sync',sheet_error=? WHERE id=?",(error,bid))

@app.post('/admin/booking/{bid}/{action}')
def booking_action(req:Request,bid:str,action:str,token:str=Form(...)):
    admin_only(req); check_csrf(req,token)
    if action not in ('approve','reject','retry'): raise HTTPException(404)
    with db() as c:
        c.execute('BEGIN IMMEDIATE')
        b=c.execute('SELECT status FROM bookings WHERE id=?',(bid,)).fetchone()
        if not b: raise HTTPException(404)
        if action=='approve' and b['status']=='Pending': c.execute("UPDATE bookings SET status='Approved',approved_at=?,sheet_status='Needs sync' WHERE id=?",(timestamp(),bid))
        elif action=='reject' and b['status']=='Pending': c.execute("UPDATE bookings SET status='Rejected' WHERE id=?",(bid,))
        elif action=='retry' and b['status']=='Approved': pass
        else: return redirect('/admin?message=Booking+already+processed')
        if action in ('approve','retry'): sync_sheet(c,bid)
    return redirect('/admin?message=Booking+updated')

@app.get('/admin/export')
def export(req:Request):
    admin_only(req)
    with db() as c: rows=c.execute("SELECT * FROM bookings WHERE status='Approved' ORDER BY approved_at").fetchall()
    output=io.StringIO(); writer=csv.writer(output); writer.writerow(SHEET_HEADERS)
    def safe(v): return "'"+v if isinstance(v,str) and v.startswith(('=','+','-','@','\t','\r')) else v
    for row in rows: writer.writerow([safe(v) for v in sheet_row(row)])
    return Response('\ufeff'+output.getvalue(),media_type='text/csv',headers={'Content-Disposition':'attachment; filename="approved-workshops.csv"'})


@app.post('/analytics/event')
async def analytics_event(req:Request):
    if not insights.eligible(req): return {'ok':True}
    try:
        payload=await req.json()
    except Exception: raise HTTPException(400,'Invalid event')
    if not isinstance(payload,dict) or not hmac.compare_digest(str(payload.get('token','')),req.session.get('csrf','invalid')):
        raise HTTPException(403,'Invalid event token')
    kind=payload.get('kind'); raw=payload.get('page')
    if kind not in ('visit','details','booking','page','heartbeat') or not isinstance(raw,str) or len(raw)>100: raise HTTPException(400,'Invalid event')
    with db() as c:
        page={'landing':'Landing page','workshops':'Workshop catalogue','how':'How to book'}.get(raw)
        match=re.fullmatch(r'(detail|book)-(\d+)',raw)
        if match:
            w=c.execute('SELECT title FROM workshops WHERE id=? AND active=1',(int(match[2]),)).fetchone()
            if w: page=w['title']+(' / Details' if match[1]=='detail' else ' / Booking')
        if not page: raise HTTPException(400,'Unknown page')
        # Avoid repeat-click inflation in a short window.
        vid=insights.visitor_id(req)
        last=c.execute('SELECT ts FROM analytics_events WHERE site=? AND vid=? AND kind=? AND page=? ORDER BY ts DESC LIMIT 1',(insights.SITE,vid,kind,page)).fetchone()
        if kind!='heartbeat' and last and time.time()-last['ts']<1: return {'ok':True}
        if kind=='visit' and c.execute('SELECT 1 FROM analytics_visitors WHERE site=? AND vid=?',(insights.SITE,vid)).fetchone():
            kind='heartbeat'
        insights.own_event(c,req,kind,page)
    return {'ok':True}

@app.get('/admin/analytics/data')
def analytics_data(req:Request,days:int=30):
    admin_only(req)
    if days not in (1,7,30,90): raise HTTPException(400,'Invalid period')
    with db() as c: return insights.summarize(c,days=days)
