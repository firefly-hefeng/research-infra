"""Stage the visible encyclopedia space and the research-platform design branch."""
import argparse
from collections import deque
import hashlib
import json
import os
from pathlib import Path
import re
from tempfile import NamedTemporaryFile
import unicodedata
from urllib.parse import urlencode
from urllib.request import Request, urlopen

from check_origin_index import TENANT, load, wiki_token
from sync_feishu_library import API, post


HANDBOOK_ID = "team-onboarding"
CENTERS_ID = "research-centers-skills"
SPACE_HOME = "wwm-wiki"
LABELS = {"onboarding": "勿忘我百科", "centers": "科研中心与 Skill 配置", "standards": "使用规范"}
STANDARDS = {"run-management-guide", "research-asset-workflow-guide"}
CENTERS = {"design-data-center", "design-paper-center", "design-progress-center", "design-compute-center"}
TITLES = {
    "run-management-guide": ("成员代码运行与计算资源管理规范", "成员代码运行与计算管理资源规范"),
    "research-asset-workflow-guide": ("科研算法管理与数据、模型入库手册", "科研算法管理与数据和模型入库手册"),
    "design-data-center": ("数据管理中心设计", "数据管理模块设计", "数据管理中心设计文档"),
    "design-paper-center": ("文献管理中心设计", "文献管理模块设计", "文献管理中心设计文档"),
    "design-progress-center": ("进度管理中心设计", "团队进度模块设计", "团队进度中心设计文档"),
    "design-compute-center": ("计算资源管理中心设计", "服务器资源模块设计", "服务器资源中心设计文档"),
    "research-workflow-skills": ("成员科研流程与 Skill 使用规范",),
}


def normalize(title):
    return "".join(c for c in unicodedata.normalize("NFKC", title).casefold() if c.isalnum())


def api_get(access_token, path, params):
    request = Request(API + path + "?" + urlencode(params), headers={"Authorization": "Bearer " + access_token})
    with urlopen(request, timeout=20) as response:
        raw = response.read(2_000_001)
    if len(raw) > 2_000_000:
        raise ValueError("Feishu directory response is too large")
    reply = json.loads(raw)
    if reply.get("code") != 0:
        raise ValueError(f"Feishu directory request failed (code {reply.get('code')})")
    return reply["data"]


def children(get, space, parent):
    args = {"page_size": 50}
    if parent is not None:
        args["parent_node_token"] = parent
    seen_pages = set()
    while True:
        page = get(f"/wiki/v2/spaces/{space}/nodes", args)
        if not isinstance(page["items"], list) or type(page["has_more"]) is not bool:
            raise ValueError("Incomplete Feishu directory response")
        yield from page["items"]
        if not page["has_more"]:
            return
        cursor = page.get("page_token")
        if not isinstance(cursor, str) or not cursor or cursor in seen_pages:
            raise ValueError("Incomplete Feishu directory pagination")
        args["page_token"] = cursor
        seen_pages.add(cursor)


def get_root(get, token):
    root = get("/wiki/v2/spaces/get_node", {"token": token})["node"]
    if root["node_token"] != token or not re.fullmatch(r"[0-9]+", root["space_id"]):
        raise ValueError("Unexpected Feishu root or space")
    return root


def walk_nodes(get, space, roots, excluded=()):
    queue = deque((node, None) for node in roots)
    seen = set()
    while queue:
        node, parent = queue.popleft()
        token = node["node_token"]
        if not re.fullmatch(r"[a-zA-Z0-9]+", token) or not node["title"].strip() or token in seen:
            raise ValueError("Repeated or invalid Feishu node")
        if node.get("space_id", space) != space or (parent and node["parent_node_token"] != parent):
            raise ValueError("Node outside its requested Feishu directory")
        if type(node["has_child"]) is not bool:
            raise ValueError("Missing Feishu subtree metadata")
        seen.add(token)
        if token in excluded or (node.get("node_type") == "shortcut" and node.get("origin_node_token") in excluded):
            continue
        yield node, parent
        if node["has_child"]:
            subnodes = list(children(get, space, token))
            if not subnodes:
                raise ValueError("Feishu reports children but returned an empty directory")
            queue.extend((child, token) for child in subnodes)


def synchronize(index, get, centers_token=None):
    by_id = {row["id"]: dict(row) for row in index["items"]}
    originals = [row for row in index["items"] if row["id"] != SPACE_HOME]
    by_url = {row["url"]: row["id"] for row in originals}
    if len(by_id) != len(index["items"]) or len(by_url) != len(originals):
        raise ValueError("Source index contains duplicate IDs or URLs")
    home = by_id.get(SPACE_HOME, {})
    if home and (home.get("source_mode") != "wiki_space" or "url" in home):
        raise ValueError("Reserved encyclopedia overview ID belongs to another original")
    by_id[SPACE_HOME] = {**home, "id": SPACE_HOME, "title": LABELS["onboarding"],
        "shelf": "onboarding", "category": LABELS["onboarding"], "source_mode": "wiki_space"}
    by_id[SPACE_HOME].setdefault("summary", "")

    handbook_token = wiki_token(by_id.get(HANDBOOK_ID, {}).get("url", ""))
    centers_token = centers_token or wiki_token(by_id.get(CENTERS_ID, {}).get("url", ""))
    if not handbook_token or not re.fullmatch(r"[A-Za-z0-9]+", centers_token or ""):
        raise ValueError("Configure the handbook wiki URL and the research centers node token before synchronizing")
    handbook = get_root(get, handbook_token)
    centers = get_root(get, centers_token)
    roots_by_token = {handbook_token: HANDBOOK_ID, centers_token: CENTERS_ID}
    centers_nodes = list(walk_nodes(get, centers["space_id"], [centers]))
    space_roots = children(get, handbook["space_id"], None)
    space_nodes = walk_nodes(get, handbook["space_id"], space_roots, {n["node_token"] for n, _ in centers_nodes})
    aliases = {normalize(s): key for key, titles in TITLES.items() for s in titles}
    keys, assigned, roles = {}, {SPACE_HOME}, set()
    order = [SPACE_HOME]
    for root_shelf, nodes in (("onboarding", space_nodes), ("centers", centers_nodes)):
        for node, parent_token in nodes:
            token, title = node["node_token"], node["title"].strip()
            url = TENANT + "/wiki/" + token
            role = aliases.get(normalize(title)) if root_shelf == "centers" else None
            key = by_url.get(url) or roots_by_token.get(token) or role or "wiki-" + hashlib.sha256(token.encode()).hexdigest()[:24]
            role = role or (key if root_shelf == "centers" and key in TITLES else None)
            if key in assigned or (role and role in roles):
                raise ValueError(f"Conflicting original document identities for {key}")
            assigned.add(key)
            if role:
                roles.add(role)
            old = by_id.get(key, {})
            if old and old["url"] != url and ((key not in TITLES and key != CENTERS_ID) or wiki_token(old["url"])):
                raise ValueError(f"Review the changed original for {key} before synchronizing")
            keys[token] = key
            order.append(key)
            shelf = "standards" if role in STANDARDS else root_shelf
            item = dict(old) if old.get("url") == url else {}
            item.update(id=key, title=title, url=url, shelf=shelf, category=LABELS[shelf], wiki_directory=True)
            item.setdefault("summary", "")
            if item.get("source_mode") != "feishu_window":
                item["source_mode"] = "feishu_live"
            item.pop("group", None)
            item.pop("parent_id", None)
            if shelf == "onboarding":
                item["parent_id"] = keys[parent_token] if parent_token else SPACE_HOME
            elif parent_token and shelf == "centers":
                parent_id = keys[parent_token]
                item["parent_id"] = parent_id if by_id[parent_id]["shelf"] == shelf else keys[centers_token]
            by_id[key] = item
    if handbook_token not in keys:
        raise ValueError("The visible encyclopedia directory does not include its known onboarding handbook")
    missing = (STANDARDS | CENTERS).difference(roles)
    if missing:
        raise ValueError("Missing required research documents: " + ", ".join(sorted(missing)))
    for key, item in by_id.items():
        if item.get("wiki_directory") and key not in assigned:
            for field in ("shelf", "parent_id", "group", "wiki_directory"):
                item.pop(field, None)
    order.extend(key for key in by_id if key not in assigned)
    return {**index, "items": [by_id[key] for key in order]}


def stage(index_path, output, get, centers_token=None):
    if output.exists():
        raise FileExistsError("Choose a new staging file")
    result = synchronize(load(index_path), get, centers_token)
    with NamedTemporaryFile(dir=output.parent, delete=False) as tmp:
        path = Path(tmp.name)
    try:
        path.write_text(json.dumps(result, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
        os.link(path, output)
    finally:
        path.unlink(missing_ok=True)
    return len(result["items"])


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--index", type=Path, required=True, help="copy of the current portal index")
    parser.add_argument("--output", type=Path, required=True, help="new staging file")
    args = parser.parse_args()
    app_id, secret = os.getenv("RMP_FEISHU_APP_ID"), os.getenv("RMP_FEISHU_APP_SECRET")
    if not app_id or not secret:
        parser.error("Set RMP_FEISHU_APP_ID and RMP_FEISHU_APP_SECRET for the wiki reader")
    auth = post("/auth/v3/tenant_access_token/internal", {"app_id": app_id, "app_secret": secret})
    count = stage(args.index, args.output, lambda path, params: api_get(auth["tenant_access_token"], path, params),
                  os.getenv("RMP_FEISHU_CENTERS_NODE"))
    print(json.dumps({"staged_items": count}))


if __name__ == "__main__":
    main()
