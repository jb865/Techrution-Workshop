import os, tempfile, io, re, unittest
from datetime import date, timedelta
from pathlib import Path
from PIL import Image
from fastapi.testclient import TestClient

class PortalTest(unittest.TestCase):
    def test_booking_and_approval(self):
        with tempfile.TemporaryDirectory() as tmp:
            os.environ['DATA_DIR']=tmp
            os.environ.pop('ADMIN_PASSWORD',None)
            os.environ.pop('GOOGLE_SHEET_ID',None)
            os.environ.pop('GOOGLE_APPLICATION_CREDENTIALS',None)
            from app import app, db, now
            client=TestClient(app)
            def token(html): return re.search(r'name="token" value="([^"]+)"',html).group(1)
            r=client.get('/'); self.assertEqual(r.status_code,200); self.assertIn('Etsy Selling Workshop',r.text); self.assertIn('WordPress Website Workshop',r.text); self.assertIn('site-footer',r.text); self.assertNotIn('VENUE / MODE',r.text); self.assertNotIn('demo',r.text.lower())
            self.assertEqual(client.get('/admin/export').status_code,403)
            self.assertEqual(client.get('/health').json(), {'service':'techrution-workshops','status':'ready'})
            self.assertIn('href="/admin"', r.text); self.assertRegex(r.text,r'id="public-portal" data-analytics-token="[A-Za-z0-9_-]{30,}"')
            self.assertEqual(client.get('/admin',follow_redirects=False).headers['location'],'/admin/login')
            login=client.get('/admin/login'); self.assertEqual(login.status_code,200)
            r=client.post('/admin/login',data={'token':token(login.text),'password':'7322'},follow_redirects=False); self.assertEqual(r.status_code,303)
            dashboard=client.get('/admin'); self.assertEqual(dashboard.status_code,200); self.assertIn('WhatsApp booking contact',dashboard.text); self.assertEqual(client.post('/admin/contact',data={'token':token(dashboard.text),'whatsapp_number':'03000000000'},follow_redirects=False).status_code,303); self.assertNotIn('name="venue"',dashboard.text); self.assertIn('id="pakistan-map"',dashboard.text); self.assertEqual(client.get('/static/pakistan-map.json').status_code,200)
            first=(now().date()+timedelta(days=1)).isoformat()
            r=client.post('/admin/workshops',data={'token':token(dashboard.text),'wid':1,'slug':'etsy','title':'Etsy Selling Workshop','category':'E-commerce','description':'Test workshop','topics':'Product research\nListings','start_date':first,'start_time':'18:00','active':1},follow_redirects=False); self.assertEqual(r.status_code,303)
            visitor=TestClient(app,headers={'user-agent':'Mozilla/5.0 Browser'}); home=visitor.get('/?utm_source=facebook'); self.assertIn('03136024723',home.text); self.assertIn(first+'|11:00',home.text); self.assertIn(first+'|18:00',home.text); self.assertIn('data-analytics-token="'+token(home.text)+'"',home.text)
            self.assertNotIn('Do not send payment', home.text)
            self.assertEqual(visitor.get('/admin/analytics/data').status_code,403)
            for kind,page in [('visit','landing'),('details','detail-1'),('booking','book-1'),('heartbeat','book-1')]:
                r=visitor.post('/analytics/event',json={'token':token(home.text),'kind':kind,'page':page}); self.assertEqual(r.status_code,200,r.text)
            self.assertEqual(visitor.post('/analytics/event',json={'token':'wrong','kind':'page','page':'landing'}).status_code,403)
            self.assertEqual(visitor.post('/analytics/event',json={'token':token(home.text),'kind':'page','page':'private-data'}).status_code,400)
            img=io.BytesIO(); Image.new('RGB',(100,100),'white').save(img,format='PNG')
            data={'token':token(home.text),'workshop_id':1,'session_slot':first+'|18:00','name':'Test Student','phone':'03001234567','email':'test@example.com','consent':'yes'}
            r=visitor.post('/book',data=data,files={'receipt':('proof.png',img.getvalue(),'image/png')},follow_redirects=False); self.assertEqual(r.status_code,303,r.text[:500]); self.assertIn('submitted=',r.headers['location']); confirmation=visitor.get(r.headers['location']); self.assertIn('Message on WhatsApp',confirmation.text); self.assertIn('https://wa.me/923000000000?',confirmation.text)
            with db() as c: b=c.execute('SELECT * FROM bookings').fetchone(); bid=b['id']; self.assertEqual(b['status'],'Pending'); self.assertEqual(b['session_time'],'18:00')
            self.assertNotIn('test@example.com',client.get('/admin/export').text)
            self.assertEqual(visitor.get('/admin/receipt/'+bid).status_code,403)
            self.assertEqual(client.get('/admin/receipt/'+bid).status_code,200)
            dash=client.get('/admin'); self.assertIn('test@example.com',dash.text)
            r=client.post('/admin/booking/'+bid+'/approve',data={'token':token(dash.text)},follow_redirects=False); self.assertEqual(r.status_code,303)
            with db() as c: b=c.execute('SELECT * FROM bookings').fetchone(); self.assertEqual(b['status'],'Approved'); self.assertEqual(b['sheet_status'],'Needs sync')
            self.assertIn('test@example.com',client.get('/admin/export').text)
            stats=client.get('/admin/analytics/data?days=30'); self.assertEqual(stats.status_code,200,stats.text)
            an=stats.json(); self.assertEqual(an['stages']['details'],1); self.assertEqual(an['stages']['booking'],1); self.assertEqual(an['stages']['submitted'],1); self.assertEqual(an['stages']['approved'],1); self.assertEqual(an['payments']['revenue'],499); self.assertEqual(an['payments']['approved'],1); self.assertTrue(any(x['name']=='facebook' for x in an['sources'])); self.assertTrue(any(x['destination'].endswith('Booking') for x in an['routes'])); self.assertGreaterEqual(an['live'],1)
            self.assertNotIn('test@example.com',stats.text)
            duplicate=visitor.post('/book',data=data,files={'receipt':('proof.png',img.getvalue(),'image/png')}); self.assertEqual(duplicate.status_code,409)
            self.assertEqual(visitor.post('/admin/booking/'+bid+'/reject',data={'token':data['token']}).status_code,403)
            print('PASS: public page, admin login, scheduling, upload, receipt access, approval, export, duplicate rejection, analytics events, referral sources, funnel, route data and admin-only access.')

if __name__=='__main__': unittest.main()
