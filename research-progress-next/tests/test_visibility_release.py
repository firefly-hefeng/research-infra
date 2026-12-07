import hashlib
import json
from pathlib import Path
import tempfile
import unittest
import zipfile

from research_weekly.visibility_release import rebuild
from test_build_results import inputs


class VisibilityRelease(unittest.TestCase):
    def test_rebuild_keeps_fully_admitted_results_and_withholds_dependent_text(self):
        old, _ = inputs()
        old['sources'][0].update(host='101', path='/var/result.json', quoted_text='legacy snippet')
        old['sources'].append({'id': 'private-id', 'host': '101', 'path': '/var/private.json'})
        old['projects'][0]['source_ids'].append('private-id')
        old['projects'][0]['conclusion'] = 'legacy private narrative'
        old['projects'][0]['results'].append({'id': 'mixed', 'source_ids': ['s','private-id'], 'title': 'legacy mixed result'})
        decisions = {'101': {hashlib.sha256(b'/var/result.json').hexdigest(): 'ok'}}
        with tempfile.TemporaryDirectory() as temporary:
            base = Path(temporary)
            (base/'summary.json').write_text(json.dumps(old))
            result = rebuild(base, decisions, base/'seed', base/'public')
            summary = json.loads((result/'summary.json').read_bytes())
            self.assertEqual([r['id'] for r in summary['projects'][0]['results']], ['p-R01'])
            self.assertEqual({s['id'] for s in summary['sources']}, {'s','source-visibility-review'})
            with zipfile.ZipFile(result/'evidence.zip') as archive:
                for name in archive.namelist():
                    value = archive.read(name)
                    self.assertNotIn(b'private-id', value)
                    self.assertNotIn(b'legacy', value)
