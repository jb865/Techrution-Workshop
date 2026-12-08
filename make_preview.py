"""Generate a standalone visual preview. It does not accept payment or store data."""
from pathlib import Path
import os,tempfile,base64,mimetypes
root=Path(__file__).resolve().parent
with tempfile.TemporaryDirectory() as tmp:
    os.environ['DATA_DIR']=tmp
    os.environ.pop('DATABASE_URL',None)
    os.environ.pop('VERCEL',None)
    from app import env,db,workshop_view,FEE,ACCOUNT,ACCOUNT_TITLE
    with db() as c: workshops=[workshop_view(w) for w in c.execute('SELECT * FROM workshops WHERE active=1 ORDER BY id')]
    html=env.get_template('index.html').render(csrf='',fee=FEE,account=ACCOUNT,account_title=ACCOUNT_TITLE,workshops=workshops,error='',success='',preview=True)
    html=html.replace('<link rel="stylesheet" href="/static/style.css">','<style>'+ (root/'static/style.css').read_text()+'</style>').replace('<script defer src="/static/app.js"></script>','').replace('<body>','<body data-preview="yes">').replace('</body>','<script>'+ (root/'static/app.js').read_text()+'</script></body>')
    if env.globals.get('brand_logo'):
        url=env.globals['brand_logo']; asset=root/url.lstrip('/')
        uri='data:'+ (mimetypes.guess_type(asset.name)[0] or 'image/png')+';base64,'+base64.b64encode(asset.read_bytes()).decode()
        html=html.replace(url,uri)
    (root/'preview.html').write_text(html)
