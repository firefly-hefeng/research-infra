import copy
import json
from pathlib import Path
import tempfile
import unittest
from dataset_cards import enrich_cards, card_readme
from resource_library import library_payload, recent_library

ROOT = Path(__file__).resolve().parents[1]

class DatasetCardTests(unittest.TestCase):
    def test_recent_resource_dates_kinds_and_ties(self):
        def item(identity, reviewed=None, observed=None, kind='dataset'):
            return {'id':identity, 'title':identity, 'kind':kind, 'card':{'reviewed_at':reviewed},
                    'observed_at':observed, 'upload_date':'2090-01-01'}
        rows = [item('z', '2026-11-02', '2026-11-01'), item('b', '2026-10-20', '2026-11-02T00:00:00Z', 'model'),
                item('a', '2026-11-02', '2026-11-02T08:00:00+08:00'), item('x', '2026-11-31', '未知'),
                item('other', '2030-01-01', kind='paper')]
        expected = [{'id':'a','title':'a','when':'2026-11-02','date_kind':'reviewed'},
                    {'id':'b','title':'b','when':'2026-11-02T00:00:00Z','date_kind':'observed'}]
        for ordered in (rows, list(reversed(rows))):
            self.assertEqual(recent_library({'items':ordered}), {'items':expected})
        self.assertEqual(recent_library({'items':[item('undated'), item('invalid','2026-11-31')]}), {'items':[]})

    def test_all_records_have_cards_and_unknowns_remain_unknown(self):
        data = library_payload(ROOT/'data')
        self.assertEqual(len(data['items']),318)
        self.assertEqual(sum(item['kind']=='model' and item['source']=='inventory' for item in data['items']),9)
        coswara = next(i for i in data['items'] if i['title']=='Coswara')
        self.assertNotIn('153',coswara['summary'])
        self.assertIn('153',coswara['card']['size'])
        for item in data['items']:
            self.assertIn('metadata',item['card'])
            if item['card']['location']:
                self.assertTrue(item['card']['location'].startswith(('/data/share/datasets/', '/data/share/models/')))
        self.assertEqual(sum(bool(i['card']['files']) for i in data['items']),35)
        self.assertEqual(sum(i['card']['preview']['available'] for i in data['items']),7)
        readme=card_readme(coswara)
        self.assertTrue(readme.startswith('---\n'))
        self.assertIn('resource_id:',readme)
        self.assertIn('## 标注与字段',readme)

    def test_invalid_metadata_rejected_and_invisible_rows_not_published(self):
        with tempfile.TemporaryDirectory() as t:
            root=Path(t)
            item={'id':'a','title':'Example','summary':'A summary','source':'feishu'}
            override={'schema_version':'1.0','cards':{'a':{'languages':'invalid'}}}
            (root/'dataset-card-overrides.json').write_text(json.dumps(override))
            with self.assertRaises(ValueError): enrich_cards(root,[copy.deepcopy(item)],{'items':[]})
            override['cards']={'invisible':{'description':'private editorial text'}}
            (root/'dataset-card-overrides.json').write_text(json.dumps(override))
            result=enrich_cards(root,[copy.deepcopy(item)],{'items':[]})
            self.assertNotIn('private editorial text',json.dumps(result))

    def test_observations_have_no_patient_ids_and_preview_paths_are_bounded(self):
        from dataset_cards import validate_observation
        payload=library_payload(ROOT/'data')
        heart=next(i for i in payload['items'] if i['title']=='HFrEF-ECG-PCG')
        self.assertNotIn('1005263204', json.dumps(heart))
        self.assertIn('无表头',json.dumps(heart,ensure_ascii=False))
        for path in ('../secret.wav', '/etc/secret.wav', '.hidden.wav'):
            with self.assertRaises(ValueError):
                validate_observation({'preview': {'available':True,'rows':[{'audio_file':path}],'schemas':[]}})
        self.assertEqual(sum(source['count'] for source in payload['sources']),len(payload['items']))

    def test_exports_do_not_interpret_descriptive_text(self):
        data=library_payload(ROOT/'data')['items'][0]
        data['card']['metadata']['description']='<script>alert(1)</script>\n# fake heading'
        self.assertIn('    <script>',card_readme(data))
        self.assertIn('    # fake heading',card_readme(data))

class DatasetCardHTTPTests(unittest.TestCase):
    def test_detail_and_readme_keep_auth_and_missing_record_contract(self):
        import http.client
        import threading
        from catalog import import_catalog
        from server import create_server
        with tempfile.TemporaryDirectory() as t:
            db=Path(t)/'catalog.db'
            import_catalog({'schema_version':'1.0','assets':[{'id':'example','name':'Example','kind':'dataset','status':'documented'}]},db)
            token='test-resource-card-token-long-enough'
            server=create_server(db,port=0,root=ROOT,token=token)
            thread=threading.Thread(target=server.serve_forever,daemon=True);thread.start()
            def request(path,auth=True):
                conn=http.client.HTTPConnection('127.0.0.1',server.server_port,timeout=5)
                conn.request('GET',path,headers={'Authorization':'Bearer '+token} if auth else {})
                response=conn.getresponse();result=(response.status,response.read());conn.close();return result
            try:
                path='/api/platform/library/reczz28S4ElbQRQt'
                listing='/api/platform/library'
                recent=listing+'?view=recent'
                self.assertEqual(request(recent,False)[0],401)
                self.assertEqual(request(recent+'&view=recent')[0],400)
                self.assertEqual(request(path+'?view=recent')[0],400)
                code,full=request(listing);self.assertEqual(code,200)
                code,short=request(recent);self.assertEqual(code,200)
                self.assertEqual(json.loads(short),recent_library(json.loads(full)))
                self.assertEqual(len(json.loads(short)['items']),2)
                self.assertLess(len(short),len(full)//10)
                self.assertEqual(request(path,False)[0],401)
                self.assertEqual(request(path+'/README.md',False)[0],401)
                code,body=request(path);self.assertEqual(code,200)
                self.assertIn('metadata',json.loads(body)['card'])
                code,body=request(path+'/README.md');self.assertEqual(code,200);self.assertTrue(body.startswith(b'---\n'))
                self.assertEqual(request('/api/platform/library/not-found')[0],404)
                self.assertEqual(request(path+'?file=/etc/passwd')[0],400)
                audio=path+'/preview/coswara-cough.wav'
                self.assertEqual(request(audio,False)[0],401)
                code,body=request(audio);self.assertEqual(code,200);self.assertEqual(body[:4],b'RIFF')
                self.assertEqual(request(path+'/preview/unlisted.wav')[0],404)
                self.assertEqual(request('/api/platform/library/reczz28SNU3oTVRG/preview/coswara-cough.wav')[0],404)
            finally:
                server.shutdown();server.server_close();thread.join(timeout=3)
