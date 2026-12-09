import copy
import json
from pathlib import Path
import shutil
import tempfile
import unittest

from dataset_cards import card_readme, confirmed, finalize_cards, apply_card_editorials
from resource_library import library_payload, query_library, add_shared_assets

DATA = Path(__file__).resolve().parents[1] / 'data'


class ResourceCardContractTests(unittest.TestCase):
    def test_ledger_rename_removal_and_new_row_do_not_rewrite_cards(self):
        before = library_payload(DATA)
        item = next(i for i in before['items'] if i.get('ledger_refs'))
        feed = {'observed_at': '2099-01-01T00:00:00Z', 'rows': [
            {'id': item['id'], '数据名称': '人工台账的新名称', '一级标签': '待核对'},
            {'id': 'recNewTest', '数据名称': '新登记但未发布卡片', '一级标签': '待核对'}]}
        after = library_payload(DATA, ledger_override=feed)
        self.assertEqual(after['items'], before['items'])
        self.assertEqual(len(after['ledger']['items']), 2)
        self.assertNotIn('recNewTest', {i['id'] for i in after['items']})
        self.assertEqual(library_payload(DATA, ledger_override=dict(feed, rows=[]))['items'], before['items'])

    def test_multiple_cards_can_reference_one_ledger_row_and_drafts_stay_private(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            for name in ('resource-mapping.json', 'library-taxonomy.json', 'feishu-library.json', 'resource-card-index.json'):
                shutil.copyfile(DATA / name, root / name)
            file = root / 'resource-card-index.json'; index = json.loads(file.read_text())
            original = index['items'][0]
            child = copy.deepcopy(original); child['item']['id'] = 'card-explicit-subset'
            child['item']['title'] = '经审核的子集说明'
            draft = copy.deepcopy(child); draft['item']['id'] = 'private-draft'; draft['publication'] = 'draft'
            index['items'].extend([child, draft]); file.write_text(json.dumps(index))
            result = library_payload(root)
            found = next(i for i in result['items'] if i['id'] == 'card-explicit-subset')
            self.assertEqual(found['card']['ledger_refs'], original['ledger_refs'])
            self.assertNotIn('private-draft', json.dumps(result))
            index['items'][-2]['publication'] = 'withdrawn'; file.write_text(json.dumps(index))
            self.assertNotIn('card-explicit-subset', {i['id'] for i in library_payload(root)['items']})

    def test_model_fields_and_benchmark_contract_have_evidence_without_fake_results(self):
        payload = library_payload(DATA)
        qwen = next(i for i in payload['items'] if i['id'] == 'model-f54564863fdd7670')
        metadata = qwen['card']['metadata']
        self.assertEqual(metadata['model_architectures'], ['Qwen3ForCausalLM'])
        self.assertEqual(metadata['precision'], 'bfloat16')
        self.assertIn('文本', metadata['inputs'])
        self.assertIsNone(metadata['version'])
        readme = card_readme(qwen)
        self.assertIn('## 输入', readme)
        self.assertNotIn('## 数据划分', readme)
        bench = next(i for i in payload['items'] if i['kind'] == 'bench')
        self.assertEqual(bench['card']['metadata']['version'], '1.6.4')
        self.assertIn('未另行重跑', bench['card']['metadata']['results'])
        self.assertIn('## 运行与评分规则', card_readme(bench))
        self.assertEqual(query_library(payload, kind='bench', view='audit')['items'][0]['id'], bench['id'])

    def test_withdrawal_wins_over_discovery_of_same_card(self):
        payload = library_payload(DATA)
        bench = next(i for i in payload['items'] if i['kind'] == 'bench')
        payload['items'].remove(bench)
        add_shared_assets(payload, {'schema_version':1, 'observed_at':'2026-12-08T12:00:00Z', 'items':[
            {'id':bench['id'], 'kind':'bench', 'location':'/data/share/bench/adbench', 'declared':True,
             'fields':{'title':'ADBench', 'summary':'Fixture', 'version':'v1'}}]})
        self.assertTrue(any(i['id']==bench['id'] for i in payload['items']))
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root/'resource-card-index.json').write_text(json.dumps({'items':[
                {'publication':'withdrawn', 'item':{'id':bench['id']}}]}))
            apply_card_editorials(payload, root)
        self.assertNotIn(bench['id'], {i['id'] for i in payload['items']})

    def test_placeholders_never_count_as_complete_information(self):
        for value in (None, [], '', '待确认；需维护人核对', '2026-10-30', '已在共享盘发现的模型目录。'):
            self.assertFalse(confirmed(value))
        row = {'id': 'empty-model', 'kind': 'model', 'card': {'metadata': {}}}
        finalize_cards({'items': [row]})
        self.assertEqual(row['card']['quality']['complete_count'], 0)
        self.assertIn('precision', {i['field'] for i in row['card']['quality']['missing']})


if __name__ == '__main__':
    unittest.main()
