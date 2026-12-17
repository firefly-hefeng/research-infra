import copy
import http.server
import json
import os
import threading
import unittest
from unittest.mock import patch

from tools.platform_mcp import PlatformTools, TOOL_NAMES
from tools.platform_mcp_source import (
    LIMIT, PATHS, NotFound, PlatformSource, Unavailable, loopback, markdown_path,
)


PAPER = "a" * 64
OTHER_PAPER = "b" * 64
EXPERIMENT = "c" * 32
DIRECT_PATHS = {
    "home_updates": "/api/home/team-updates",
    "asset": "/api/platform/library/{identity}",
    "project_index": "/api/team/project-cards/context-index",
    "project": "/api/team/project-cards/{identity}/context",
    "activity": "/api/team/activity",
    "literature_digest": "/api/literature-digest",
    "framework": "/api/team/framework",
    "member_roster": "/api/public",
    "digest": "/api/progress-digest",
    "review": "/api/lab-review?format=json",
    "directions": "/api/directions",
    "methods": "/api/direction-methods",
    "library": "/api/platform/library",
    "registry": "/api/resource-mapping/{identity}",
    "servers": "/api/platform/servers",
    "reports": "/api/platform/compute-reports",
    "documents": "/api/workspace-docs",
    "catalog": "/api/catalog",
    "graph": "/api/graph",
    "experiments": "/api/research-experiments",
    "experiment": "/api/research-experiments/{identity}",
}


def public_responses():
    claims = [{"text": "完成", "source_ids": [], "evidence": []}]
    progress = {"done": claims, "results": [], "blockers": [], "next": []}
    review = {"progress": claims, "result": [], "limit": [], "next": []}
    paper = {
        "id": PAPER,
        "card": {"title": "Alpha method", "authors": ["Alice"], "tags": ["Speech"], "summary": "A summary"},
        "bibliography": {"title": "Alpha method"},
        "insight": {"abstract": {"text": "An abstract about alignment"}},
        "future_public_field": {"retained": True},
    }
    return {
        "framework": {"state": "ready", "view_name": "人工分类", "revision": "r1",
                      "observed_at": "2026-11-30T12:00:00+08:00",
                      "sections": [{"id": "s1", "label": "板块", "hidden": "ignored"}],
                      "levels": [{"id": "l2", "label": "第二阶段", "projects": [
                          {"id": "project-b", "name": "乙", "section_id": "", "private": "ignored"},
                          {"id": "project-a", "name": "甲", "section_id": "s1", "members": ["ignored"]}]},
                                 {"id": "l1", "label": "第一阶段", "projects": []}]},
        "digest": {"status": {"state": "ready"}, "document": {
            "team": progress, "members": [], "directions": [], "sources": [], "revision": 1,
        }},
        "review": {"lab": review, "members": [], "topics": [], "sources": []},
        "directions": {"items": []},
        "methods": {"status": "published", "directions": [], "sources": []},
        "library": {"items": [{"registry_id": "reg-a"}], "future_top_level": 7},
        "project_index": {"count":0, "projects":[], "revision":"r1"}, "project": {"id":"AD-S20"}, "activity": {"daily_records":[]},
        "asset": {"id":"asset-a"}, "literature_digest": {"items":[]},
        "registry": {"registry_id": "reg-a", "future_detail_field": [1, 2]},
        "servers": {"servers": [], "mode": "snapshot"},
        "reports": {"reports": [], "future_report_field": "kept"},
        "documents": {"items": [
            {"id": "guide", "title": "Guide", "url": "/docs/guide.md", "summary": "Read me"},
            {"id": "feishu", "title": "External", "source_mode": "feishu_live",
             "url": "https://wcn5kauqqbj1.feishu.cn/wiki/Example", "summary": "Catalog only"},
        ]},
        "catalog": {"papers": [paper, {"id": OTHER_PAPER, "card": {"title": "Beta"}}],
                    "access": {"can_manage": False}},
        "graph": {"schema_version": 1, "future_graph_field": 3, "nodes": [
            {"id": PAPER, "kind": "paper", "label": "Alpha method"},
            {"id": "topic:one", "kind": "topic", "label": "alignment"},
            {"id": OTHER_PAPER, "kind": "paper", "label": "Beta"},
            {"id": "topic:unrelated", "kind": "topic", "label": "other"},
        ], "edges": [
            {"source": "topic:one", "target": PAPER, "fields": ["insight.keywords"]},
            {"source": "topic:unrelated", "target": OTHER_PAPER, "fields": []},
        ]},
        "experiments": {"items": [{"id": EXPERIMENT, "status": "finished"}]},
        "experiment": {"id": EXPERIMENT, "status": "finished", "future_run_field": 11},
    }


class SyntheticSource:
    mode = "server_loopback"

    def __init__(self):
        self.responses = public_responses()
        self.calls = []
        self.markdown_calls = []
        self.missing = set()
        self.failures = set()

    def get(self, key, identity="", query=None):
        self.calls.append((key, identity, query))
        if key in self.missing:
            raise NotFound("missing")
        if key in self.failures:
            raise Unavailable("synthetic unavailable")
        path = PATHS[key].format(identity=identity)
        if query:
            from urllib.parse import urlencode
            path += "?" + urlencode(query)
        return copy.deepcopy(self.responses[key]), {
            "key": key, "path": path, "status": "ok", "mode": self.mode,
        }

    def read_markdown(self, url):
        self.markdown_calls.append(url)
        if url != "/docs/guide.md":
            raise Unavailable("unsafe document URL")
        return "# Synthetic guide\n\nSafe body.", {
            "key": "document_body", "path": url, "status": "ok", "mode": self.mode,
        }


class PlatformToolsTest(unittest.TestCase):
    def setUp(self):
        self.source = SyntheticSource()
        self.api = PlatformTools(self.source)

    def assert_envelope(self, result, status="ok"):
        self.assertEqual(set(result), {"schema_version", "mode", "status", "data", "reads", "issues"})
        self.assertEqual(result["schema_version"], "1.0")
        self.assertEqual(result["mode"], "server_loopback")
        self.assertEqual(result["status"], status)

    def test_project_discovery_uses_team_index(self):
        value = self.api.project_context(query="AD")
        self.assertEqual(value["data"]["projects"], [])
        self.assertEqual(self.source.calls[-1], ("project_index", "", {"q":"AD"}))
        self.api.project_context()
        self.assertEqual(self.source.calls[-1], ("project_index", "", None))
        self.api.project_context(offset=0)
        self.assertEqual(self.source.calls[-1], ("project_index", "", {"offset":0, "limit":20}))
        with self.assertRaises(ValueError):
            self.api.project_context("AD-S20", query="AD")

    def test_topic_discovery_pages_projects_and_uses_one_row_per_asset_id(self):
        self.source.responses["library"] = {"items": [
            {"id":"d1","title":"一","aliases":["depression"]}, {"id":"d2","title":"二","card":{"metadata":{"tasks":"抑郁"}}},
            {"id":"d1","title":"一","summary":"MDD"}, {"id":"AD","title":"认知评测","private_note":"depression"}]}
        page = self.api.asset_catalog(kind="dataset", query="MDD", limit=1, offset=1)
        self.assertEqual([row["id"] for row in page["data"]["items"]], ["d2"])
        self.assertEqual(page["data"]["total"], 2)
        self.assertIsNone(page["data"]["next_offset"])
        self.assertEqual(len(page["reads"]), 1)
        self.assertEqual(len(page["data"]["search_terms"]), 7)
        for query in ("忧郁","抑郁症","重性抑郁障碍","抑鬱症"):
            other = self.api.asset_catalog(kind="dataset", query=query)
            self.assertEqual(other["reads"], page["reads"])
            self.assertEqual(other["data"]["revision"], page["data"]["revision"])
        self.api.project_context(query="depression", offset=2, limit=1)
        params = self.source.calls[-1][2]
        self.assertEqual((params["q"], params["offset"], params["limit"]), ("depression", 2, 1))
        self.assertIn("抑郁", params["aliases"].split("|"))

    def test_multiple_topic_candidates_and_unique_account_resolution(self):
        self.source.responses["methods"]["directions"] = [
            {"id":"p1","title":"抑郁筛查","methods":[]}, {"id":"p2","title":"访谈","summary":"MDD","methods":[]}]
        methods = self.api.direction_methods("忧郁")["data"]["methods"]
        self.assertEqual([r["id"] for r in methods["candidates"]], ["p1","p2"])
        self.assertEqual(methods["directions"], [])
        self.assertEqual(self.api.direction_methods("p2")["data"]["methods"]["directions"][0]["id"], "p2")
        self.source.responses["directions"]["items"] = [{"id":"p1","title":"抑郁筛查"}]
        self.assertEqual(self.api.direction_progress("depression")["data"]["directions"]["candidates"][0]["id"], "p1")
        self.source.responses["project_index"] = {"resolved_member":{"id":"m_test","name":"甲"}}
        self.source.responses["digest"]["document"]["members"] = [
            {"id":"m_test","name":"甲","done":[],"results":[],"blockers":[],"next":[]}]
        member = self.api.member_progress("loginname")
        self.assertEqual(member["data"]["member_resolution"]["id"], "m_test")
        self.assertEqual(member["data"]["digest"]["record"]["id"], "m_test")
        self.assertIn("project_index",[r["key"] for r in member["reads"]])

    def test_asset_directory_pagination(self):
        rows = [{"id": "asset-" + str(i), "kind": "dataset"} for i in range(52)]
        self.source.responses["library"] = {"items": rows}
        head = self.api.asset_catalog(limit=50)["data"]
        tail = self.api.asset_catalog(limit=50, offset=head["next_offset"])["data"]
        self.assertEqual(head["total"], 52)
        self.assertEqual(head["items"] + tail["items"], rows)
        self.assertEqual(head["revision"], tail["revision"])
        self.assertIsNone(tail["next_offset"])
        self.assertEqual(self.api.asset_catalog(offset=60)["data"]["items"], [])
        with self.assertRaises(ValueError):
            self.api.asset_catalog(offset=-1)

    def test_research_brief_two_reads_ids_source_license_gaps_and_continuation(self):
        self.source.responses["library"] = {"items": [
            {"id":"d1","title":"Alpha data one","kind":"dataset","source":"catalog","summary":"x"*250,
             "card":{"metadata":{"license":"Restricted test use","splits":"v1"}}},
            {"id":"d2","title":"Alpha data two","kind":"dataset","source":"other"},
            {"id":"m1","title":"Encoder","kind":"model","card":{"metadata":{}}},
            {"id":"b1","title":"Unrelated bench","kind":"bench"}]}
        self.source.responses["project_index"] = {"count":2,"revision":"rev","projects":[
            {"id":"p1","name":"Team study","basis":"published_card","matched_fields":["overview"]}]}
        brief = self.api.research_brief("alpha", limit=1, model_query="encoder")
        self.assert_envelope(brief)
        self.assertEqual([r["key"] for r in brief["reads"]],["library","project_index"])
        c = brief["data"]["coverage"]
        self.assertEqual(len(self.source.calls),2)
        self.assertEqual((c["dataset"]["total"],c["dataset"]["truncated"]), (2,True))
        self.assertEqual(c["dataset"]["next"]["arguments"],{"kind":"dataset","query":"alpha","offset":1,"limit":1})
        d = c["dataset"]["items"][0]
        self.assertEqual(d["detail"],{"tool":"asset_catalog","arguments":{"asset_id":"d1"}})
        self.assertEqual(d["license"],{"status":"recorded","statement":"Restricted test use"})
        self.assertIn("summary",d["clipped_fields"])
        self.assertIn("version",d["missing_fields"])
        self.assertNotIn("splits",d["missing_fields"])
        self.assertEqual(c["model"]["items"][0]["license"]["status"],"unrecorded")
        self.assertEqual((c["bench"]["status"],c["bench"]["total"],c["bench"]["next"]),("empty",0,None))
        self.assertEqual(c["project"]["items"][0]["detail"]["arguments"]["project_id"],"p1")
        self.assertEqual(c["project"]["next"]["arguments"]["offset"],1)

    def test_research_brief_partial_sources_do_not_fabricate_absence(self):
        self.source.failures.add("project_index")
        c = self.api.research_brief("test")
        self.assert_envelope(c,"partial")
        self.assertIsNone(c["data"]["coverage"]["project"]["total"])
        self.assertIsNone(c["data"]["coverage"]["project"]["truncated"])
        self.assertEqual(c["data"]["coverage"]["dataset"]["status"],"empty")
        self.source.failures = {"library"}
        c = self.api.research_brief("test")
        self.assertEqual(c["data"]["coverage"]["project"]["status"],"empty")
        self.assertTrue(all(c["data"]["coverage"][k]["status"]=="unavailable" for k in ("dataset","model","bench")))
        self.source.failures.clear()
        self.source.responses["library"] = {"items":[{"kind":"model","title":"test","id":"INVALID/ID"}]}
        cats = self.api.research_brief("test")["data"]["coverage"]
        self.assertEqual((cats["model"]["status"],cats["dataset"]["status"]),("unavailable","empty"))
        for bad in ({"query":""},{"query":"a","limit":4},{"query":"a","model_query":False}):
            with self.assertRaises(ValueError):
                self.api.research_brief(**bad)

    def test_asset_catalog_preserves_readonly_ledger_receipt(self):
        receipt = {'state': 'synced', 'version': 'v1', 'record_id': 'recfixture', 'verified_at': '2026-12-08T12:00:00Z'}
        self.source.responses['library'] = {'items': [{'id': 'shared-fixture', 'kind': 'dataset', 'ledger_sync': receipt}]}
        self.assertEqual(self.api.asset_catalog()['data']['items'][0]['ledger_sync'], receipt)

    def test_every_tool_uses_the_envelope_and_preserves_public_expansions(self):
        results = {
            "research_brief": self.api.research_brief("unit"),
            "evidence_bundle": self.api.evidence_bundle("asset", ["absent"]),
            "platform_overview": self.api.platform_overview(), "asset_catalog": self.api.asset_catalog(kind="bench"),
            "project_context": self.api.project_context("AD-S20"), "member_reports": self.api.member_reports("2026-W50"),
            "literature_digest": self.api.literature_digest(),
            "team_progress": self.api.team_progress(),
            "member_progress": self.api.member_progress(),
            "direction_progress": self.api.direction_progress(),
            "direction_methods": self.api.direction_methods(),
            "data_storage": self.api.data_storage("reg-a"),
            "compute_resources": self.api.compute_resources("reports", "week", "2026-11-09"),
            "workspace_documents": self.api.workspace_documents("guide"),
            "paper_catalog": self.api.paper_catalog(PAPER),
            "paper_graph": self.api.paper_graph(PAPER),
            "research_experiments": self.api.research_experiments(EXPERIMENT),
        }
        self.assertEqual(set(results), TOOL_NAMES)
        self.assertEqual(PATHS, DIRECT_PATHS)
        for result in results.values():
            self.assert_envelope(result)
        expected_reads = {
            "team_progress": [("framework", DIRECT_PATHS["framework"]),
                              ("digest", DIRECT_PATHS["digest"]), ("review", DIRECT_PATHS["review"])],
            "member_progress": [("digest", DIRECT_PATHS["digest"]), ("review", DIRECT_PATHS["review"])],
            "direction_progress": [("directions", DIRECT_PATHS["directions"]),
                                   ("digest", DIRECT_PATHS["digest"]), ("review", DIRECT_PATHS["review"])],
            "direction_methods": [("methods", DIRECT_PATHS["methods"])],
            "data_storage": [("registry", "/api/resource-mapping/reg-a")],
            "compute_resources": [("reports", "/api/platform/compute-reports?kind=week&start=2026-11-09")],
            "workspace_documents": [("documents", DIRECT_PATHS["documents"]),
                                    ("document_body", "/docs/guide.md")],
            "paper_catalog": [("catalog", DIRECT_PATHS["catalog"])],
            "paper_graph": [("graph", DIRECT_PATHS["graph"]), ("catalog", DIRECT_PATHS["catalog"])],
            "research_experiments": [("experiment", "/api/research-experiments/" + EXPERIMENT)],
        }
        for name, expected in expected_reads.items():
            self.assertEqual(
                [(read["key"], read["path"]) for read in results[name]["reads"]], expected,
            )
            self.assertTrue(all(read["status"] == "ok" for read in results[name]["reads"]))
        self.assertEqual(results["data_storage"]["data"]["future_detail_field"], [1, 2])
        self.assertEqual(results["compute_resources"]["data"]["future_report_field"], "kept")
        self.assertIn(("reports", "", {"kind": "week", "start": "2026-11-09"}), self.source.calls)
        self.assertEqual(results["paper_catalog"]["data"]["papers"][0]["future_public_field"], {"retained": True})
        self.assertEqual(results["paper_graph"]["data"]["future_graph_field"], 3)
        self.assertEqual(results["research_experiments"]["data"]["future_run_field"], 11)

        # Keep this check inside the existing contract test so a legacy-module
        # deletion cannot silently reintroduce the old stdio dependency.
        import subprocess
        import sys
        from pathlib import Path
        probe = """
import builtins
original = builtins.__import__
def guarded(name, *args, **kwargs):
    if name == 'progress_mcp' or name.endswith('.progress_mcp'):
        raise AssertionError('legacy import: ' + name)
    return original(name, *args, **kwargs)
builtins.__import__ = guarded
from tools.platform_mcp import ProgressTools
assert ProgressTools.__module__ == 'tools.platform_mcp_progress'
"""
        completed = subprocess.run(
            [sys.executable, "-c", probe], cwd=Path(__file__).resolve().parents[1],
            capture_output=True, text=True, timeout=20,
        )
        self.assertEqual(completed.returncode, 0, completed.stderr)

    def test_progress_partial_reads_and_all_source_failure(self):
        self.source.failures.add("review")
        result = self.api.team_progress()
        self.assert_envelope(result, "partial")
        self.assertEqual(result["reads"][-1], {
            "key": "review", "path": PATHS["review"], "status": "failed",
        })
        self.source.failures.add("digest")
        framework_only = self.api.team_progress(limit=1)
        self.assert_envelope(framework_only, "partial")
        framework = framework_only["data"]["framework"]
        self.assertEqual([l["id"] for l in framework["levels"]], ["l2", "l1"])
        self.assertEqual(framework["levels"][0]["projects"], [
            {"id": "project-b", "name": "乙", "section_id": ""},
            {"id": "project-a", "name": "甲", "section_id": "s1"}])
        self.assertEqual(framework["sections"], [{"id": "s1", "label": "板块"}])
        self.assertNotIn("ignored", str(framework))
        self.source.failures.add("framework")
        with self.assertRaises(ValueError):
            self.api.team_progress()

    def test_experiment_binding_uses_opt_in_formal_members_only(self):
        project = self.source.responses["framework"]["levels"][0]["projects"][0]
        project.update(members=["甲"], record_id="recA", stage="立项", contributors=[{"id": "b", "name": "乙"}])
        self.source.responses["member_roster"] = {
            "members": [{"id": "a", "name": "甲", "private": "hidden"}, {"id": "b", "name": "乙"}],
            "other": "hidden",
        }
        ordinary = self.api.team_progress()["data"]
        self.assertNotIn("members", ordinary["framework"]["levels"][0]["projects"][0])
        self.assertNotIn("member_roster", ordinary)
        result = self.api.team_progress(include_project_members=True)
        self.assert_envelope(result)
        data = result["data"]
        self.assertEqual(data["framework"]["levels"][0]["projects"][0], {
            "id": "project-b", "name": "乙", "section_id": "", "members": ["甲"],
            "record_id": "recA", "stage": "立项",
        })
        self.assertEqual(data["member_roster"]["members"], [{"id": "a", "name": "甲"}, {"id": "b", "name": "乙"}])
        self.assertNotIn("hidden", str(data))
        self.assertFalse(any(call[0] == "project_index" for call in self.source.calls))
        self.source.failures.add("member_roster")
        missing = self.api.team_progress(include_project_members=True)
        self.assert_envelope(missing, "partial")
        self.assertNotIn("member_roster", missing["data"])

    def test_unsynced_framework_preserves_other_progress(self):
        self.source.responses["framework"] = {"state": "unavailable", "levels": []}
        result = self.api.team_progress()
        self.assert_envelope(result, "partial")
        self.assertEqual(set(result["data"]), {"digest", "review"})
        self.assertIn("尚未同步", result["issues"][0]["message"])

    def test_catalog_filters_title_author_tag_abstract_and_limits(self):
        for query in ("alpha", "alice", "speech", "alignment"):
            with self.subTest(query=query):
                result = self.api.paper_catalog(query=query)
                self.assertEqual([row["id"] for row in result["data"]["papers"]], [PAPER])
        empty = self.api.paper_catalog(query="does not occur")
        self.assertFalse(empty["data"]["found"])
        self.assertEqual(empty["data"]["papers"], [])
        limited = self.api.paper_catalog(limit=1)
        self.assertEqual(len(limited["data"]["papers"]), 1)

    def test_graph_selection_has_only_related_nodes_edges_and_original_record(self):
        result = self.api.paper_graph(PAPER)
        self.assertEqual({row["id"] for row in result["data"]["nodes"]}, {PAPER, "topic:one"})
        self.assertEqual(len(result["data"]["edges"]), 1)
        self.assertEqual(result["data"]["paper"]["id"], PAPER)
        self.source.failures.add("catalog")
        partial = self.api.paper_graph(PAPER)
        self.assert_envelope(partial, "partial")
        self.assertIsNone(partial["data"]["paper"])
        self.assertEqual(partial["reads"][-1]["status"], "failed")

    def test_workspace_markdown_body_and_feishu_catalog_boundary(self):
        own = self.api.workspace_documents("guide")
        self.assertIn("Safe body", own["data"]["body"])
        external = self.api.workspace_documents("feishu")
        self.assertNotIn("body", external["data"])
        self.assertEqual(external["data"]["url"], self.source.responses["documents"]["items"][1]["url"])
        self.assertEqual(self.source.markdown_calls, ["/docs/guide.md"])
        missing = self.api.workspace_documents("absent")
        self.assertFalse(missing["data"]["found"])

    def test_not_found_is_not_an_upstream_failure(self):
        self.source.missing.update(("registry", "reports", "experiment"))
        for result in (
            self.api.data_storage("reg-absent"),
            self.api.compute_resources("reports", "month", "2026-11-01"),
            self.api.research_experiments(EXPERIMENT),
        ):
            self.assert_envelope(result)
            self.assertFalse(result["data"]["found"])

    def test_parameter_id_date_and_limit_whitelists(self):
        invalid_calls = [
            lambda: self.api.data_storage("../secret"),
            lambda: self.api.data_storage("reg-a/b"),
            lambda: self.api.data_storage("reg-a?x=1"),
            lambda: self.api.compute_resources("other"),
            lambda: self.api.compute_resources("snapshot", "week", "2026-11-09"),
            lambda: self.api.compute_resources("reports", "week", ""),
            lambda: self.api.compute_resources("reports", "year", "2026-11-09"),
            lambda: self.api.compute_resources("reports", "week", "2026-02-30"),
            lambda: self.api.compute_resources("reports", "week", "2026-1-09"),
            lambda: self.api.paper_catalog("A" * 64),
            lambda: self.api.paper_catalog(PAPER, "ambiguous"),
            lambda: self.api.paper_catalog(query="x" * 181),
            lambda: self.api.paper_catalog(limit=0),
            lambda: self.api.paper_catalog(limit=51),
            lambda: self.api.paper_catalog(limit=True),
            lambda: self.api.research_experiments("C" * 32),
            lambda: self.api.workspace_documents("../guide"),
        ]
        before = len(self.source.calls)
        for call in invalid_calls:
            with self.subTest(call=call):
                with self.assertRaises(ValueError):
                    call()
        self.assertEqual(len(self.source.calls), before)


class UpstreamHandler(http.server.BaseHTTPRequestHandler):
    def do_GET(self):
        self.server.requests.append((self.command, self.path, dict(self.headers)))
        status, content_type, body = self.server.responses.get(
            self.path, (404, "application/json", b'{"error":"not returned"}'),
        )
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        if status in {301, 302, 303, 307, 308}:
            self.send_header("Location", "http://example.invalid/never-follow")
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, fmt, *args):
        pass


class PlatformSourceHttpTest(unittest.TestCase):
    def setUp(self):
        self.server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), UpstreamHandler)
        self.server.requests = []
        self.server.responses = {}
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()
        self.origin = f"http://127.0.0.1:{self.server.server_port}"
        self.source = PlatformSource(portal=self.origin, progress=self.origin, papers=self.origin)
        self.addCleanup(self._stop)

    def _stop(self):
        self.server.shutdown()
        self.server.server_close()
        self.thread.join(timeout=3)

    def respond(self, path, body, content_type="application/json", status=200):
        if isinstance(body, (dict, list)):
            body = json.dumps(body).encode()
        elif isinstance(body, str):
            body = body.encode()
        self.server.responses[path] = (status, content_type, body)

    def test_only_get_fixed_routes_without_credentials_or_environment_proxy(self):
        self.respond("/api/platform/library", {"items": [], "new_field": 1})
        with patch.dict(os.environ, {"HTTP_PROXY": "http://127.0.0.1:1", "HTTPS_PROXY": "http://127.0.0.1:1"}):
            data, origin = self.source.get("library")
        self.assertEqual(data["new_field"], 1)
        method, path, headers = self.server.requests[-1]
        self.assertEqual((method, path), ("GET", "/api/platform/library"))
        self.assertNotIn("Cookie", headers)
        self.assertNotIn("Authorization", headers)
        self.assertEqual(headers["Accept"], "application/json")
        self.assertEqual(origin["path"], "/api/platform/library")
        with self.assertRaises(ValueError):
            self.source.get("state")
        with self.assertRaises(ValueError):
            self.source.get("experiment", "not-an-id")
        self.assertEqual(len(self.server.requests), 1)

    def test_project_index_allows_only_declared_search_and_paging_fields(self):
        from urllib.parse import urlencode
        args = {"offset": 2, "limit": 1, "q": "抑郁症", "aliases": "抑郁|忧郁|抑鬱|憂鬱|depression|depressive|MDD"}
        path = "/api/team/project-cards/context-index?" + urlencode(args)
        self.respond(path, {"count": 3, "projects":[{"id":"P3"}], "next_offset":None})
        call = PlatformTools(self.source).project_context(query="抑郁症", offset=2, limit=1)
        self.assertEqual(call["data"]["projects"], [{"id":"P3"}])
        self.assertEqual(call["reads"][0]["path"], path)
        with self.assertRaises(ValueError):
            self.source.get("project_index", query={"file": "ignored"})

    def test_project_context_forwards_pages_and_current_archived_run_evidence(self):
        pid, member, rid = "auto-" + "a" * 22, "member-a", "1" * 32
        api = PlatformTools(self.source)
        path = f"/api/team/project-cards/{pid}/context"
        row = {"run_id": rid, "member_id": member, "status": "FINISHED",
               "start_time": 12000, "end_time": 17000, "metrics": {"val_loss": 0.0},
               "notebook_url": f"/progress/api/notebooks/{pid}/{member}/notebook.ipynb?run={rid}"}
        first = {"project": {"id": pid}, "mlflow_runs": [row], "counts": {"mlflow_runs": 1},
                 "experiments": [], "metrics": [], "result_evidence": [],
                 "directory_activity": [{"date": "2026-12-01"}], "offset": 0, "limit": 1, "next_offset": 1}
        second = {**first, "mlflow_runs": [], "directory_activity": [{"date": "2026-11-30"}],
                  "offset": 1, "next_offset": None}
        for expected in (first, second):
            offset = expected["offset"]
            url = f"{path}?offset={offset}&limit=1"
            self.respond(url, expected)
            page = api.project_context(pid, offset=offset, limit=1)
            self.assertEqual(page["data"], {**expected, "found": True})
            self.assertEqual(page["reads"], [{"key": "project", "path": url, "status": "ok"}])
        # The next read must reflect a change in the upstream's authorized set.
        refreshed = {**first, "counts": {"mlflow_runs": 0}, "mlflow_runs": []}
        self.respond(f"{path}?offset=0&limit=1", refreshed)
        self.assertEqual(api.project_context(pid, limit=1)["data"], {**refreshed, "found": True})
        self.assertEqual([r[1] for r in self.server.requests],
                         [f"{path}?offset={i}&limit=1" for i in (0, 1, 0)])

    def test_redirect_html_array_and_oversize_are_rejected_without_leaking_body(self):
        path = "/api/platform/library"
        for status, content_type, body, marker in (
            (302, "application/json", b'{"secret":"redirect body"}', "重定向"),
            (200, "text/html", b"<html>secret login</html>", "非 JSON"),
            (200, "application/json", b'[{"secret":"array"}]', "顶层必须是对象"),
            (200, "application/json", b" " * (LIMIT + 1), "超过 16 MiB"),
        ):
            with self.subTest(status=status, content_type=content_type, size=len(body)):
                self.respond(path, body, content_type, status)
                with self.assertRaises(Unavailable) as caught:
                    self.source.get("library")
                self.assertIn(marker, str(caught.exception))
                self.assertNotIn("secret", str(caught.exception))

    def test_safe_markdown_and_rejected_document_targets(self):
        self.respond("/docs/guide.md", "# Guide\nBody", "text/markdown; charset=utf-8")
        body, _ = self.source.read_markdown("/docs/guide.md")
        self.assertIn("Body", body)
        before = len(self.server.requests)
        for target in (
            "https://example.invalid/docs/guide.md", "/docs/../secret.md",
            "/docs/%2e%2e/secret.md", "/docs/guide.pdf", "/docs/guide.md?x=1",
        ):
            with self.subTest(target=target):
                with self.assertRaises(Unavailable):
                    self.source.read_markdown(target)
        self.assertEqual(len(self.server.requests), before)
        self.respond("/docs/guide.md", "<html>not markdown</html>", "text/plain")
        with self.assertRaises(Unavailable):
            self.source.read_markdown("/docs/guide.md")

    def test_loopback_origin_and_markdown_path_validation(self):
        for origin in (
            "https://127.0.0.1:8765", "http://example.org:8765", "http://user@127.0.0.1:8765",
            "http://127.0.0.1:8765/path", "http://127.0.0.1:8765?x=1", "http://127.0.0.1",
        ):
            with self.subTest(origin=origin):
                with self.assertRaises(ValueError):
                    loopback(origin)
        self.assertEqual(loopback(self.origin + "/"), self.origin)
        self.assertEqual(markdown_path("/docs/团队/guide.md"), "/docs/%E5%9B%A2%E9%98%9F/guide.md")


class PlatformMcpHttpInternalSyncTest(unittest.TestCase):
    def setUp(self):
        class SyncUpstreamHandler(http.server.BaseHTTPRequestHandler):
            def do_POST(self):
                length = int(self.headers.get("Content-Length", "0"))
                raw = self.rfile.read(length) if length > 0 else b""
                self.server.calls.append((self.path, dict(self.headers), raw))
                status, body = self.server.reply
                if status in {301, 302, 307, 308}:
                    self.send_response(status)
                    self.send_header("Location", "http://example.invalid/redirect")
                    self.send_header("Content-Length", "0")
                    self.end_headers()
                    return
                payload = json.dumps(body, ensure_ascii=False).encode("utf-8") if isinstance(body, dict) else body
                self.send_response(status)
                self.send_header("Content-Type", "application/json; charset=utf-8")
                self.send_header("Content-Length", str(len(payload)))
                self.end_headers()
                self.wfile.write(payload)

            def log_message(self, fmt, *args):
                pass

        self.portal = http.server.ThreadingHTTPServer(("127.0.0.1", 0), SyncUpstreamHandler)
        self.portal.calls = []
        self.portal.reply = (200, {
            "ok": True, "state": "synced", "asset": "sounex:dataset:demo",
            "kind": "dataset", "slug": "demo", "record_id": "rec8772ok",
            "verified_at": "2026-12-16T22:45:00+00:00", "error": None,
        })
        self.thread = threading.Thread(target=self.portal.serve_forever, daemon=True)
        self.thread.start()
        self.addCleanup(self._stop)
        self.portal_origin = f"http://127.0.0.1:{self.portal.server_port}"

    def _stop(self):
        self.portal.shutdown()
        self.portal.server_close()
        self.thread.join(timeout=3)

    def test_internal_ledger_sync_forwarding_security_boundaries_and_mcp_tools_unchanged(self):
        from starlette.testclient import TestClient
        from tools.platform_mcp_http import build_app

        source = PlatformSource(portal=self.portal_origin, progress=self.portal_origin, papers=self.portal_origin)
        app = build_app(source)
        cli_headers = {
            "Host": "127.0.0.1:8772",
            "Content-Type": "application/json",
            "X-Requested-With": "SounexAssetCLI",
        }
        with TestClient(app, base_url="http://127.0.0.1:8772") as client:
            # 1) Normal loopback CLI forward -> 200 and clean upstream headers (ignoring HTTP_PROXY env)
            with patch.dict(os.environ, {"HTTP_PROXY": "http://127.0.0.1:1", "HTTPS_PROXY": "http://127.0.0.1:1"}):
                resp = client.post(
                    "/internal/asset-ledger/sync",
                    json={"kind": "dataset", "slug": "demo", "owner": "研发甲"},
                    headers=cli_headers,
                )
            self.assertEqual(resp.status_code, 200)
            self.assertEqual(resp.json()["record_id"], "rec8772ok")
            self.assertEqual(len(self.portal.calls), 1)
            up_path, up_headers, up_body = self.portal.calls[-1]
            self.assertEqual(up_path, "/internal/asset-ledger/sync")
            self.assertEqual(up_headers.get("X-Requested-With"), "SounexAssetCLI")
            self.assertNotIn("Origin", up_headers)
            self.assertNotIn("X-Forwarded-For", up_headers)
            self.assertEqual(json.loads(up_body.decode("utf-8"))["slug"], "demo")

            # 2) Pass through 409 / 400 / 502 JSON responses cleanly
            for status, payload in (
                (409, {"ok": False, "state": "sync_failed", "error": "worker_already_running"}),
                (400, {"error": {"code": "invalid_asset_manifest", "message": "bad manifest"}}),
                (502, {"ok": False, "state": "sync_failed", "error": "credentials_missing"}),
            ):
                self.portal.reply = (status, payload)
                r = client.post("/internal/asset-ledger/sync", json={"kind": "dataset", "slug": "demo"}, headers=cli_headers)
                self.assertEqual(r.status_code, status)
                self.assertEqual(r.json(), payload)

            # Non-JSON upstream error or redirect -> safe 502 without leaking upstream body
            self.portal.reply = (500, b"<html>secret-upstream-token-leak</html>")
            r_html = client.post("/internal/asset-ledger/sync", json={"kind": "dataset", "slug": "demo"}, headers=cli_headers)
            self.assertEqual(r_html.status_code, 502)
            self.assertEqual(r_html.json(), {"ok": False, "error": "portal_sync_unavailable"})
            self.assertNotIn("secret-upstream-token-leak", r_html.text)

            self.portal.reply = (302, b"")
            r_redir = client.post("/internal/asset-ledger/sync", json={"kind": "dataset", "slug": "demo"}, headers=cli_headers)
            self.assertEqual(r_redir.status_code, 502)
            self.assertEqual(r_redir.json()["error"], "portal_sync_redirect_refused")

            # 3) Proxy / gateway / browser headers MUST be rejected with 403 before reaching portal
            before_calls = len(self.portal.calls)
            for forbidden in (
                {"X-Forwarded-For": "203.0.113.5"},
                {"X-Real-IP": "198.51.100.7"},
                {"Forwarded": "for=192.0.2.1"},
                {"Via": "1.1 proxy"},
                {"X-Forwarded-Host": "rmp.example"},
                {"X-Forwarded-Proto": "https"},
                {"Origin": "http://127.0.0.1:8772"},
                {"Origin": "https://evil.example"},
                {"Referer": "http://127.0.0.1:8772/"},
                {"Sec-Fetch-Site": "same-origin"},
                {"Sec-Fetch-Mode": "cors"},
                {"Sec-Fetch-Dest": "document"},
                {"Sec-Fetch-User": "?1"},
            ):
                r = client.post(
                    "/internal/asset-ledger/sync",
                    json={"kind": "dataset", "slug": "demo"},
                    headers={**cli_headers, **forbidden},
                )
                self.assertEqual(r.status_code, 403, forbidden)

            # 4) Missing / wrong / duplicate X-Requested-With -> 403
            r_no_cli = client.post(
                "/internal/asset-ledger/sync",
                json={"kind": "dataset", "slug": "demo"},
                headers={"Host": "127.0.0.1:8772", "Content-Type": "application/json"},
            )
            self.assertEqual(r_no_cli.status_code, 403)
            self.assertEqual(r_no_cli.json()["error"]["code"], "missing_cli_header")
            r_dup_cli = client.post(
                "/internal/asset-ledger/sync",
                json={"kind": "dataset", "slug": "demo"},
                headers=[
                    ("Host", "127.0.0.1:8772"),
                    ("Content-Type", "application/json"),
                    ("X-Requested-With", "SounexAssetCLI"),
                    ("X-Requested-With", "invalid"),
                ],
            )
            self.assertEqual(r_dup_cli.status_code, 403)
            self.assertEqual(r_dup_cli.json()["error"]["code"], "missing_cli_header")

            # 5) Non-loopback Host or port 0 -> 400 (LoopbackBoundary)
            for bad_host in ("evil.example:8772", "127.0.0.1:0", "127.0.0.1:"):
                r_host = client.post(
                    "/internal/asset-ledger/sync",
                    json={"kind": "dataset", "slug": "demo"},
                    headers={**cli_headers, "Host": bad_host},
                )
                self.assertEqual(r_host.status_code, 400, bad_host)
            from tools.platform_mcp_http import _valid_origin
            self.assertFalse(_valid_origin("http://127.0.0.1:0"))

            # 6) Wrong Content-Type -> 415; oversize body > 8192 -> 413; GET -> 405
            r_ct = client.post(
                "/internal/asset-ledger/sync",
                content=b'{"kind":"dataset","slug":"demo"}',
                headers={**cli_headers, "Content-Type": "text/plain"},
            )
            self.assertEqual(r_ct.status_code, 415)
            r_big = client.post(
                "/internal/asset-ledger/sync",
                content=b" " * 8193,
                headers=cli_headers,
            )
            self.assertEqual(r_big.status_code, 413)
            r_get = client.get("/internal/asset-ledger/sync", headers={"Host": "127.0.0.1:8772"})
            self.assertEqual(r_get.status_code, 405)
            # Zero rejected requests reached upstream portal
            self.assertEqual(len(self.portal.calls), before_calls)

            # 7) 17 read-only /mcp tools MUST remain completely unchanged
            mcp_resp = client.post(
                "/mcp",
                json={"jsonrpc": "2.0", "id": 1, "method": "tools/list", "params": {}},
                headers={
                    "Host": "127.0.0.1:8772",
                    "Content-Type": "application/json",
                    "Accept": "application/json, text/event-stream",
                },
            )
            self.assertEqual(mcp_resp.status_code, 200)
            listed_tools = {t["name"] for t in mcp_resp.json()["result"]["tools"]}
            self.assertEqual(listed_tools, TOOL_NAMES)
            self.assertEqual(len(listed_tools), 17)

        # 8) Unreachable portal origin -> honest 502 {"ok": False, "error": "portal_sync_unavailable"}
        dead_source = PlatformSource(portal="http://127.0.0.1:1", progress="http://127.0.0.1:1", papers="http://127.0.0.1:1")
        with TestClient(build_app(dead_source), base_url="http://127.0.0.1:8772") as dead_client:
            r_dead = dead_client.post(
                "/internal/asset-ledger/sync",
                json={"kind": "dataset", "slug": "demo"},
                headers=cli_headers,
            )
            self.assertEqual(r_dead.status_code, 502)
            self.assertEqual(r_dead.json(), {"ok": False, "error": "portal_sync_unavailable"})


if __name__ == "__main__":
    unittest.main()
