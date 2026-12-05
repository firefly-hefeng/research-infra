import json
import hashlib
from pathlib import Path
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))
from sync_origin_wiki import TENANT, stage, synchronize
from merge_origin_index import merge
from check_origin_index import wiki_token

ROOTS = (("handbookRoot", "team-onboarding"), ("centersRoot", "research-centers-skills"))


def node(token, title, parent="", children=False):
    return {"space_id": "200", "node_token": token, "title": title, "parent_node_token": parent,
            "has_child": children, "obj_token": "ignored", "body": "private text not indexed"}


class Directory:
    def __init__(self, handbook=ROOTS[0][0], centers=ROOTS[1][0]):
        self.roots = {s: node(s, title, children=True) for s, title in ((handbook, "团队入职"), (centers, "科研中心"))}
        self.pages = {
            (None, None): ([node("research", "科研知识库", children=True)], "top-next"),
            (None, "top-next"): ([self.roots[handbook], node("outside", "空间其他资料")], None),
            ("research", None): ([node(centers, "科研中心", "research", True),
                                  node("weekly", "学术周会", "research")], None),
            (handbook, None): ([node("welcome", "参加团队", handbook, True)], "next"),
            (handbook, "next"): ([node("overview", "团队沿革", handbook)], None),
            ("welcome", None): ([node("newbie", "第一天", "welcome")], None),
            (centers, None): ([
                node("run", "成员代码运行与计算管理资源规范", centers),
                node("guide", "《科研算法管理与数据、模型入库手册》", centers),
                node("report", "《成员代码运行与计算资源管理规范》v2 修改说明报告", centers),
                node("data", "数据管理模块设计", centers),
                node("paper", "文献管理中心设计", centers),
                node("compute", "计算资源管理中心设计", centers),
                node("progress", "进度管理中心设计", centers),
            ], None),
        }

    def get(self, path, params):
        if path == "/wiki/v2/spaces/get_node":
            return {"node": self.roots[params["token"]]}
        assert path == "/wiki/v2/spaces/200/nodes" and params["page_size"] == 50
        if "parent_node_token" in params:
            assert params["parent_node_token"]
        entries, cursor = self.pages[params.get("parent_node_token"), params.get("page_token")]
        return {"items": entries, "has_more": cursor is not None, "page_token": cursor}


def fixture_index():
    rows = [
        {"id": "old-bookmark", "url": TENANT + "/wiki/welcome", "title": "旧标题", "other": True},
        {"id": "unrelated", "url": TENANT + "/wiki/unused", "title": "旧知识库"},
        {"id": "research-wiki", "url": TENANT + "/wiki/research", "title": "旧科研知识库"},
        {"id": "weekly-seminar", "url": TENANT + "/wiki/weekly", "title": "旧周会",
         "sections": [{"title": "历史关联"}]},
    ]
    rows.extend({"id": key, "title": key, "url": TENANT + "/wiki/" + token} for token, key in ROOTS)
    for key in ("run-management-guide", "research-asset-workflow-guide", "design-data-center", "design-compute-center"):
        rows.append({"id": key, "url": "/docs/" + key + ".md", "title": key, "summary": "仓库版本",
                     "shelf": "standards" if key.endswith("guide") else "centers"})
    return {"items": rows, "format": 1}


class OriginWikiSync(unittest.TestCase):
    def test_public_seed_can_stage_private_directory_without_live_feishu(self):
        seed_path = Path(__file__).resolve().parents[1] / "data/workspace-docs.json"
        seed = json.loads(seed_path.read_text(encoding="utf-8"))
        original = {item["id"]: item for item in seed["items"]}
        handbook = wiki_token(original["team-onboarding"]["url"])
        directory = Directory(handbook=handbook)
        with tempfile.TemporaryDirectory() as tmp:
            output = Path(tmp) / "staged.json"
            with self.assertRaisesRegex(ValueError, "research centers node token"):
                stage(seed_path, output, lambda *_: self.fail("Missing configuration should not call Feishu"))
            self.assertFalse(output.exists())
            stage(seed_path, output, directory.get, centers_token=ROOTS[1][0])
            staged = json.loads(output.read_text(encoding="utf-8"))
        items = {item["id"]: item for item in staged["items"]}
        self.assertTrue(original.keys() <= items.keys())
        self.assertEqual(items["research-centers-skills"]["url"], TENANT + "/wiki/" + ROOTS[1][0])
        self.assertEqual(items["research-workflow-install"], original["research-workflow-install"])
        for doc_id in ("design-paper-center", "design-data-center", "design-progress-center", "design-compute-center"):
            self.assertEqual(items[doc_id]["parent_id"], "research-centers-skills")
        for doc_id in ("run-management-guide", "research-asset-workflow-guide"):
            self.assertEqual(items[doc_id]["shelf"], "standards")
        self.assertEqual(staged, synchronize(staged, directory.get))

    def test_complete_branch_tree_and_exact_classification(self):
        directory = Directory()
        original = fixture_index()
        updated = synchronize(original, directory.get)
        by_id = {row["id"]: row for row in updated["items"]}
        by_url = {row["url"]: row for row in by_id.values() if "url" in row}
        self.assertEqual(updated["format"], 1)
        home = updated["items"][0]
        self.assertEqual(home["id"], "wwm-wiki")
        self.assertEqual(home["source_mode"], "wiki_space")
        self.assertNotIn("url", home)
        self.assertNotIn("wiki_directory", home)
        self.assertEqual(by_id["team-onboarding"]["parent_id"], home["id"])
        self.assertEqual(by_id["research-wiki"]["parent_id"], home["id"])
        self.assertEqual(by_id["weekly-seminar"]["parent_id"], "research-wiki")
        self.assertEqual(by_id["weekly-seminar"]["sections"], [{"title": "历史关联"}])
        self.assertEqual(by_url[TENANT + "/wiki/outside"]["parent_id"], home["id"])
        self.assertEqual(len(by_url), len(updated["items"]) - 1)
        self.assertNotIn("parent_id", by_id["research-centers-skills"])
        self.assertEqual(by_id["old-bookmark"]["parent_id"], "team-onboarding")
        self.assertEqual(by_id["old-bookmark"]["title"], "参加团队")
        self.assertTrue(by_id["old-bookmark"]["other"])
        self.assertEqual(by_url[TENANT + "/wiki/newbie"]["parent_id"], "old-bookmark")
        self.assertEqual(by_url[TENANT + "/wiki/overview"]["shelf"], "onboarding")
        self.assertNotIn("shelf", by_id["unrelated"])
        self.assertEqual(by_id["research-centers-skills"]["shelf"], "centers")
        for key, token in (("run-management-guide", "run"), ("research-asset-workflow-guide", "guide")):
            self.assertEqual(by_id[key]["shelf"], "standards")
            self.assertEqual(by_id[key]["url"], TENANT + "/wiki/" + token)
        self.assertEqual(by_url[TENANT + "/wiki/report"]["shelf"], "centers")
        self.assertEqual(by_id["design-data-center"]["parent_id"], "research-centers-skills")
        self.assertEqual(by_id["design-compute-center"]["url"], TENANT + "/wiki/compute")
        self.assertNotIn("private text", json.dumps(updated))
        self.assertEqual(synchronize(updated, directory.get), updated)

        raw = json.dumps(updated).encode()
        decision = {"index_sha256": hashlib.sha256(raw).hexdigest(), "items": []}
        self.assertEqual(merge(raw, decision, {"sections": {}}), updated)
        decision["items"] = [{"id": "wwm-wiki", "url": TENANT + "/wiki/weekly",
                              "title": "旧周会", "category": "勿忘我百科", "summary": "旧周会"}]
        with self.assertRaises(ValueError):
            merge(raw, decision, {"sections": {"weekly": {"status": "observed", "children": {}}}})

    def test_branch_in_another_space_and_shortcut_to_specialized_document(self):
        directory = Directory()
        centers = ROOTS[1][0]
        directory.roots[centers]["space_id"] = "201"
        for item in directory.pages[centers, None][0]:
            item["space_id"] = "201"
        directory.pages["research", None] = ([node("weekly", "学术周会", "research"),
            {**node("shortcut", "中心资料快捷方式", "research"), "node_type": "shortcut",
             "origin_node_token": "data"}], None)
        calls = []

        def get(path, params):
            if path.endswith("/nodes"):
                parent = params.get("parent_node_token")
                calls.append((path, parent))
                expected_space = "201" if parent == centers else "200"
                self.assertEqual(path, f"/wiki/v2/spaces/{expected_space}/nodes")
                entries, cursor = directory.pages[parent, params.get("page_token")]
                return {"items": entries, "has_more": cursor is not None, "page_token": cursor}
            return directory.get(path, params)

        items = synchronize(fixture_index(), get)["items"]
        self.assertEqual(sum(path.endswith("/200/nodes") and parent is None for path, parent in calls), 2)
        self.assertFalse(any(row.get("url", "").endswith("/shortcut") for row in items))
        self.assertEqual(next(row["shelf"] for row in items if row["id"] == "design-data-center"), "centers")

    def test_incomplete_space_or_duplicate_index_is_not_accepted(self):
        for pages in ([], [node("outside", "其他资料")]):
            directory = Directory()
            directory.pages[None, None] = (pages, None)
            with self.assertRaisesRegex(ValueError, "handbook"):
                synchronize(fixture_index(), directory.get)
        source = fixture_index()
        source["items"].append({**source["items"][0], "id": "duplicate-link"})
        with self.assertRaisesRegex(ValueError, "duplicate"):
            synchronize(source, Directory().get)

    def test_bad_or_missing_page_cannot_replace_previous_index(self):
        directory = Directory()
        directory.pages.pop(("welcome", None))
        with tempfile.TemporaryDirectory() as tmp:
            source, candidate = (Path(tmp) / name for name in ("live.json", "candidate.json"))
            source.write_text(json.dumps(fixture_index()), encoding="utf-8")
            before = source.read_bytes()
            with self.assertRaises(KeyError):
                stage(source, candidate, directory.get)
            self.assertFalse(candidate.exists())
            self.assertEqual(source.read_bytes(), before)
            self.assertGreater(stage(source, candidate, Directory().get), 0)
            staged = candidate.read_bytes()
            with self.assertRaises(FileExistsError):
                stage(source, candidate, Directory().get)
            self.assertEqual(candidate.read_bytes(), staged)

    def test_refuses_loop_or_bad_parent_or_ambiguous_title(self):
        handbook, centers = (row[0] for row in ROOTS)
        for address, reply in (
            ((handbook, "next"), ([], "next")),
            (("welcome", None), ([], None)),
            (("welcome", None), ([node("wrong", "越界", centers)], None)),
            ((centers, None), ([node("guide1", "科研算法管理与数据模型入库手册", centers),
                               node("guide2", "科研算法管理与数据模型入库手册", centers)], None)),
        ):
            with self.subTest(address=address):
                directory = Directory()
                directory.pages[address] = reply
                with self.assertRaises(ValueError):
                    synchronize(fixture_index(), directory.get)

    def test_disappearing_original_preserves_bookmark_and_protects_standards(self):
        directory = Directory()
        previous = synchronize(fixture_index(), directory.get)
        onboard, centers = (row[0] for row in ROOTS)
        directory.pages[onboard, "next"] = ([], None)
        updated = synchronize(previous, directory.get)
        old_link = next(row for row in updated["items"] if row.get("url", "").endswith("/overview"))
        self.assertNotIn("shelf", old_link)
        nodes, cursor = directory.pages[centers, None]
        directory.pages[centers, None] = ([n for n in nodes if n["node_token"] != "run"], cursor)
        with self.assertRaisesRegex(ValueError, "run-management-guide"):
            synchronize(previous, directory.get)


if __name__ == "__main__":
    unittest.main()
