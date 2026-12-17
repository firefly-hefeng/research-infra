"""Synthetic read-only preflight with no requests to Feishu."""
import json
import os
from pathlib import Path
import stat
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from asset_ledger import INFO_FIELD, KEY_FIELD, LedgerError, load_config
from tools import prepare_asset_ledger as prep


class PrepareLedger(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.target = Path(tmp.name) / "candidate.json"
        self.template = prep.ROOT / "deploy" / "asset-ledger.example.json"
        self.tables = json.loads(self.template.read_text(encoding="utf-8"))["tables"]
        fake = patch.object(prep, "Feishu", autospec=True)
        self.api = fake.start().return_value
        self.addCleanup(fake.stop)
        self.api.request.return_value = {"data": {"node": {
            "obj_type": "bitable", "node_token": prep.WIKI, "obj_token": "FakeBaseID"}}}
        self.api.fields.side_effect = self.fields
        self.api.find.return_value = []

    def fields(self, table_id):
        key = next(t["name_field"] for t in self.tables.values() if t["table_id"] == table_id)
        return [{"field_name": name, "type": 1, "is_primary": name == key} for name in (key, KEY_FIELD, INFO_FIELD)]

    def tearDown(self):
        self.api.create.assert_not_called()
        self.api.update.assert_not_called()

    def test_wiki_and_private_candidate(self):
        result = prep.prepare(self.template, self.target)
        self.assertTrue(result["ok"])
        self.assertFalse(result["write_verified"])
        self.assertNotIn("FakeBaseID", str(result))
        self.assertEqual(self.api.find.call_count, 3)
        if os.name == "posix":
            self.assertEqual(stat.S_IMODE(self.target.stat().st_mode), 0o600)
        cfg = load_config(self.target)
        self.assertEqual(cfg["base_token"], "FakeBaseID")
        self.assertFalse(cfg["auto_claim_unique_title"])
        with self.assertRaises(FileExistsError):
            prep.prepare(self.template, self.target)

    def test_direct_url_no_wiki_or_output(self):
        self.assertTrue(prep.prepare(self.template, url=f"https://{prep.HOST}/base/FakeBaseID?table=tbl1")["ok"])
        self.api.request.assert_not_called()
        self.assertFalse(self.target.exists())
        for url in ("https://example.com/base/id", f"https://{prep.HOST}/wiki/{prep.WIKI}",
                    f"https://{prep.HOST}/base/{prep.WIKI}", ""):
            with self.assertRaises(LedgerError):
                prep.prepare(self.template, self.target, url)
        self.assertFalse(self.target.exists())

    def test_partial_access_and_missing_column(self):
        self.api.fields.side_effect = [LedgerError(99991672), [],
                                       self.fields(self.tables["bench"]["table_id"])]
        report = prep.prepare(self.template, self.target)
        self.assertFalse(report["ok"])
        self.assertEqual(report["tables"]["dataset"]["error"], "99991672")
        self.assertIn("text_columns_missing", report["tables"]["model"]["error"])
        self.assertTrue(report["tables"]["bench"]["ok"])
        self.assertFalse(self.target.exists())

    def test_wrong_wiki_object(self):
        self.api.request.return_value["data"]["node"]["obj_type"] = "docx"
        with self.assertRaisesRegex(LedgerError, "wiki_target_mismatch"):
            prep.prepare(self.template, self.target)
        self.api.fields.assert_not_called()
        self.assertFalse(self.target.exists())
