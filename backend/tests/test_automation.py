import unittest
from unittest.mock import patch
from datetime import datetime,timezone
import httpx
from tests.audit_support import Database,server
from automation import Program,parse_diyanet,effective,fetch_calendar,bounded_get
from pydantic import ValidationError

class AutomationTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.db=Database();p=patch.object(server,'db',self.db);p.start();self.addCleanup(p.stop)
        await self.db.customers.insert_one({'id':'own','active':True})
        await self.db.customers.insert_one({'id':'other','active':True})
        await self.db.branches.insert_one({'id':'branch','customer_id':'own','active':True})
        await self.db.branches.insert_one({'id':'foreign','customer_id':'other','active':True})
        async def user():return {'id':'manager','role':'manager','customer_id':'own'}
        server.app.dependency_overrides[server.get_current_user]=user;self.addCleanup(server.app.dependency_overrides.clear)
        self.http=httpx.AsyncClient(transport=httpx.ASGITransport(app=server.app),base_url='http://local');self.addAsyncCleanup(self.http.aclose)
    async def test_defaults_scope_and_branch_override(self):
        response=await self.http.get('/api/automation',params={'customer_id':'own','branch_id':'branch'})
        self.assertEqual(response.status_code,200);self.assertEqual(response.json()['program']['end'],'21:35')
        body={'customer_id':'own','branch_id':'branch','program':{'start':'10:00','end':'20:00'}}
        self.assertEqual((await self.http.put('/api/automation',json=body)).status_code,200)
        self.assertEqual((await self.http.get('/api/automation',params={'customer_id':'own','branch_id':'branch'})).json()['program']['start'],'10:00')
        self.assertEqual((await self.http.get('/api/automation',params={'customer_id':'own','branch_id':'foreign'})).status_code,403)
        self.assertEqual((await self.http.get('/api/automation',params={'customer_id':'own','branch_id':'unknown'})).status_code,403)
    async def test_manual_dates_are_retained_and_inherited_without_official_claim(self):
        await self.http.put('/api/automation',json={'customer_id':'own','program':{'provider':'manual','prayer_enabled':True}})
        days={'2026-10-26':{'fajr':'05:55','dhuhr':'13:00','asr':'16:00','maghrib':'18:00','isha':'20:00'}}
        for day in ('2026-10-26','2026-10-27'):
            r=await self.http.put('/api/automation/calendar',json={'customer_id':'own','days':{day:days['2026-10-26']}});self.assertEqual(r.status_code,200)
        data=(await self.http.get('/api/automation',params={'customer_id':'own','branch_id':'branch'})).json()
        self.assertEqual(len(data['calendar']['days']),2);self.assertFalse(data['calendar']['official_verified'])
    async def test_foreign_warning_and_invalid_window_rejected(self):
        await self.db.announcements.insert_one({'id':'foreign-ann','customer_id':'other','has_file':True})
        r=await self.http.put('/api/automation',json={'customer_id':'own','program':{'warning_announcement_id':'foreign-ann'}})
        self.assertEqual(r.status_code,403)
        with self.assertRaises(ValidationError):Program(start='21:00',end='09:00')
        with self.assertRaises(ValidationError):Program(prayer_enabled=True)
    async def test_provider_failure_keeps_cached_calendar_without_guessing(self):
        program=Program(prayer_enabled=True,location_id='9541')
        from automation import calendar_key
        await self.db.customers.update_one({'id':'own'},{'$set':{'music_program':program.model_dump()}})
        await self.db.automation_calendars.insert_one({'_id':calendar_key('own',None,program),'customer_id':'own','days':{'2026-10-26':{}},'source':'previous official','official_verified':True,'fetched_at':'2000-01-01T00:00:00+00:00'})
        with patch('automation.fetch_calendar',side_effect=RuntimeError('offline')):
            result=await effective(server.__dict__,{'customer_id':'own'})
        self.assertEqual(result['calendar']['source'],'previous official')

class SourceTests(unittest.TestCase):
    def test_calendar_fetch_rejects_untrusted_transport_before_connecting(self):
        with patch('automation.http.client.HTTPSConnection') as connection:
            for url in ('http://namazvakitleri.diyanet.gov.tr/tr-TR/9541',
                        'https://example.invalid/calendar',
                        'https://user:password@api.aladhan.com/v1/calendar'):
                with self.subTest(url=url),self.assertRaises(ValueError):bounded_get(url)
            connection.assert_not_called()

    def test_calendar_fetch_bounds_body_and_rejects_cross_host_redirect(self):
        from unittest.mock import Mock
        for status,location,body in ((302,'https://example.invalid/calendar',b''),
                                     (200,None,b'x'*(2*1024*1024+1))):
            response=Mock(status=status);response.getheader.return_value=location;response.read.return_value=body
            connection=Mock();connection.getresponse.return_value=response
            with patch('automation.http.client.HTTPSConnection',return_value=connection),self.assertRaises(ValueError):
                bounded_get('https://api.aladhan.com/v1/calendar/2026/10')
            connection.close.assert_called_once()

    def test_official_table_maps_fajr_and_excludes_sunrise(self):
        html='<table><tr>'+''.join('<td>'+v+'</td>' for v in ['26 Ekim 2026 Pazartesi','Hicri','05:55','07:21','12:53','15:47','18:16','19:36'])+'</tr></table>'
        self.assertEqual(parse_diyanet(html)['2026-10-26'],{'fajr':'05:55','dhuhr':'12:53','asr':'15:47','maghrib':'18:16','isha':'19:36'})
        with self.assertRaises(ValueError):parse_diyanet('<html>challenge or unavailable</html>')
