import json
import unittest

from tools.platform_mcp import PlatformTools
try:
    from test_platform_mcp import SyntheticSource
except ImportError:
    from tests.test_platform_mcp import SyntheticSource


class MemberEvidenceTest(unittest.TestCase):
    def setUp(self):
        self.s = SyntheticSource()
        self.a = PlatformTools(self.s)
        self.s.responses['library'] = {'items':[
            {'id':'m','kind':'model','source':'shared','shared_location':'/data/share/models/encoder',
             'title':'Encoder','card':{'metadata':{'version':'r2','model_architectures':['encoder'],
                'description':'x'*500,'usage':'python /home/alice/private.py'}}},
            {'id':'b','kind':'bench','card':{'metadata':{'splits':'participant','metric':'macro F1'}}},
            {'id':'s','kind':'dataset','shared_location':'/data/share/datasets/example',
             'card':{'metadata':{},'storage_review':{'state':'source_only','locations':[]}}},
        ]}

    def test_one_snapshot_for_batch_coverage_and_rich_metadata(self):
        r=self.a.evidence_bundle('asset',['b','m','b','missing','s'],['overview','locations','specification'],1)
        self.assertEqual(self.s.calls,[('library','',None)])
        data=r['data']; self.assertEqual((data['requested'],data['unique'],data['returned']),(5,4,3))
        b,m,n,s=data['items']
        self.assertEqual(b['sections']['specification']['fields'],{'splits':'participant','metric':'macro F1'})
        self.assertEqual(m['sections']['locations']['items'][0]['node'],'shared')
        self.assertEqual(m['sections']['locations']['items'][0]['version'],'r2')
        self.assertEqual(m['sections']['locations']['items'][0]['role'],'asset_root')
        self.assertEqual(m['sections']['specification']['clipped_or_withheld_fields'],['description','usage'])
        self.assertEqual((n['status'],s['sections']['locations']['status']),('not_found','not_published'))
        self.assertNotIn('/home/alice',json.dumps(r))
        self.s.responses['library']['items'][1]['card']['metadata']['metric']='AUC'
        q=self.a.evidence_bundle('asset',['b'],['overview','locations','specification'],1)
        self.assertNotEqual(q['data']['items'][0]['projection_revision'],b['projection_revision'])

    def test_locators_not_paths_of_convenience(self):
        row=self.s.responses['library']['items'][0]
        row.update(title='/data/share/models/forged',shared_location='/data/share/models/../private')
        rec={'state':'partial_payload','locations':[
            {'scope':'101','path':'/data/models/known','checked_from':['101']},
            {'scope':'47','path':'/home/other','checked_from':['47']},
            {'scope':'share','path':'/data/share/models/private/n','checked_from':['101']},
            {'scope':'share','path':'/data/share/datasets/wrong','checked_from':['101']}]}
        row['card']['storage_review']=rec
        self.assertEqual([v['path'] for v in self.a.evidence_bundle('asset',['m'])['data']['items'][0]['sections']['locations']['items']],
                         ['/data/models/known'])
        for state in ('restricted_located','access_limited'):
            rec['state']=state
            section=self.a.evidence_bundle('asset',['m'])['data']['items'][0]['sections']['locations']
            self.assertEqual(section['status'],'withheld')
            self.assertEqual(section['items'],[])
        row['card']['metadata']['license']='read /home/other/confidential'
        v=self.a.evidence_bundle('asset',['m'],['specification'])
        self.assertNotIn('confidential',json.dumps(v))

    def test_unavailable_and_ambiguous_are_not_missing(self):
        self.s.responses['library']['items'].append(self.s.responses['library']['items'][0])
        r=self.a.evidence_bundle('asset',['m','b','missing'])
        self.assertEqual([v['status'] for v in r['data']['items']],['unavailable','ok','not_found'])
        self.assertEqual(r['status'],'partial')
        self.s.failures={'library'}
        r=self.a.evidence_bundle('asset',['b'])
        self.assertEqual(r['data']['items'][0]['status'],'unavailable')
        self.assertEqual(r['reads'][0]['status'],'failed')

    def test_project_results_continuation_zero_and_private_text(self):
        rid='a'*32
        self.s.responses['project']={'project':{'id':'p','name':'Study','methods':['A','B'],'unsafe_root':'/home/private'},
          'revision':'v1','experiments':[{'id':'e1','protocol':'speaker split','secret_field':'no'}],
          'metrics':[],'result_evidence':[], 'counts':{'experiments':2,'metrics':0,'result_evidence':0,'mlflow_runs':1},
          'mlflow_archive_status':'ok','mlflow_revision':'v2','mlflow_runs':[{'run_id':rid,'metrics':{'val':0},
          'notebook_url':'https://rmp.wuwangwo.top/progress/api/notebooks/p/user/notebook.ipynb?run='+rid}],
          'next_offset':1}
        self.assertEqual(self.s.calls,[])
        b=self.a.evidence_bundle('project',['p','p'],['locations','specification','evidence','runs'],1)['data']['items'][0]
        self.assertEqual(len(self.s.calls),1)
        self.assertEqual(b['sections']['locations']['status'],'not_published')
        self.assertEqual(b['sections']['evidence']['groups']['experiments']['truncated'],True)
        self.assertEqual(b['sections']['runs']['items'][0]['metrics'],{'val':0})
        self.assertIn('notebook_url',b['sections']['runs']['items'][0])
        self.assertEqual(b['next_page']['arguments']['offset'],1)
        for v in ('/home/private','secret_field'): self.assertNotIn(v,json.dumps(b))
        self.s.responses['project']['mlflow_archive_status']='unavailable'
        r=self.a.evidence_bundle('project',['p'],['runs'])
        self.assertEqual((r['status'],r['data']['items'][0]['sections']['runs']['total']),('partial',None))
        self.s.responses['project']['project']['id']='other'
        self.assertEqual(self.a.evidence_bundle('project',['p'])['data']['items'][0]['status'],'unavailable')
        self.s.missing={'project'}
        self.assertEqual(self.a.evidence_bundle('project',['p'])['data']['items'][0]['status'],'not_found')

    def test_multi_id_section_size_and_expanded_fields(self):
        from tools.platform_mcp_bundle import ASSET_FIELDS, SECTION_BYTES
        meta={key:['中'*420]*10 for key in ASSET_FIELDS}
        self.s.responses['library']['items']=[{'id':'item-'+str(n),'kind':'dataset','card':{'metadata':meta}} for n in range(8)]
        r=self.a.evidence_bundle('asset',['item-'+str(n) for n in range(8)],['specification'],10)['data']
        self.assertEqual(r['returned'],8)
        for item in r['items']:
            section=item['sections']['specification']
            self.assertLessEqual(len(json.dumps(section,ensure_ascii=False,separators=(',',':')).encode()),SECTION_BYTES)
            self.assertTrue(section['size_truncated'])
            self.assertIn('detail',item)
        self.s.responses['library']['items'][0]['card']['metadata']={'usage':'clinical research only','diseases':['depression'],
                                                                   'biological_models':['human']}
        fields=self.a.evidence_bundle('asset',['item-0'],['specification'])['data']['items'][0]['sections']['specification']['fields']
        self.assertEqual(set(fields),{'usage','diseases','biological_models'})

    def test_invalid_calls_do_not_read(self):
        for kind,ids,sections,limit in [
            ('file',['ok'],None,1),('asset',['../../etc'],None,5),('asset',[],None,1),('asset',['m']*9,None,1),
            ('asset',['m'],['read_file'],3),('asset',['m'],[],5),('project',['p'],['runs'],False)]:
            with self.subTest(args=(kind,ids,sections,limit)),self.assertRaises(ValueError):
                self.a.evidence_bundle(kind,ids,sections,limit)
        self.assertEqual(self.s.calls,[])
