"""Browser regression for the origin-document reader. Feishu responses are fixtures."""
import json
import os
from datetime import date
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
from threading import Thread
from urllib.request import urlopen

from playwright.sync_api import expect, sync_playwright

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from catalog import import_catalog
from server import create_server
from test_catalog import sample_document


def verify(browser, base, width, items):
    context = browser.new_context(viewport={"width": width, "height": 900},
                                  is_mobile=width <= 800, has_touch=width <= 800)
    state = {"text": "源版本一", "denied": False}
    context.route("**/progress/**", lambda route: route.abort())

    def source(route):
        # The provider decides whether this reader may see the source.
        route.fulfill(status=403 if state["denied"] else 200, content_type="text/html; charset=utf-8",
                      body=f"<h1>{'请在飞书申请访问权限' if state['denied'] else state['text']}</h1>")

    context.route("https://wcn5kauqqbj1.feishu.cn/**", source)
    page = context.new_page()
    lookup = {item["id"]: item for item in items}
    page.goto(base + "/#documents")
    tabs = page.get_by_role("navigation", name="文档中心栏目")
    expect(tabs.get_by_role("link")).to_have_count(3)
    article = page.locator(".document-reading")
    expect(article.get_by_role("heading", level=2)).to_have_text(lookup["wwm-wiki"]["title"])
    assert page.url.endswith("#documents/wwm-wiki")
    for shelf, root in (("onboarding", "wwm-wiki"), ("centers", "research-centers-skills"), ("standards", "run-management-guide")):
        tab = tabs.locator(f'[data-shelf="{shelf}"]')
        tab.focus()
        page.keyboard.press("Enter")
        expect(tab).to_have_attribute("aria-current", "page")
        expect(article.get_by_role("heading", level=2)).to_have_text(lookup[root]["title"])
        members = [entry for entry in items if entry.get("shelf") == shelf]
        directory = page.locator(".document-index")
        expect(directory.locator(".document-index-groups a")).to_have_count(len(members))
        if shelf == "onboarding":
            children = {entry["id"]: entry for entry in members if entry["id"] != root}
            roots = {entry["id"] for entry in children.values() if entry.get("parent_id") not in children}
            overview = article.get_by_role("navigation", name="百科一级目录")
            urls = overview.locator("a").evaluate_all("links => links.map(a => a.hash)")
            assert set(urls) == {"#documents/" + doc_id for doc_id in roots}
            expect(article.locator("iframe, header a[target='_blank'], .document-kicker")).to_have_count(0)
            assert page.evaluate("document.documentElement.scrollWidth <= innerWidth"), width
            open_mobile = directory.get_by_role("button", name="浏览百科目录")
            if width <= 800:
                open_mobile.click()
            expect(directory.locator("[data-document-branch][aria-expanded=true]")).to_have_count(0)
            first = directory.locator("[data-document-branch]:visible").first
            branch_id = first.get_attribute("aria-controls")
            first.focus()
            page.keyboard.press("Enter")
            expect(directory.locator(f"#{branch_id}")).to_be_visible()
            page.keyboard.press("Space")
            expect(directory.locator(f"#{branch_id}")).to_be_hidden()
            def depth(item):
                ancestors = set()
                while item.get("parent_id") in children and item["parent_id"] not in ancestors:
                    ancestors.add(item["parent_id"])
                    item = children[item["parent_id"]]
                return len(ancestors)

            entry = max(children.values(), key=lambda item: (depth(item), len(item["title"])))
            page.evaluate("(id) => location.hash = '#documents/' + id", entry["id"])
            expect(article.get_by_role("heading", level=2)).to_have_text(entry["title"])
            if width <= 800:
                open_mobile.click()
            active = directory.locator("a[aria-current=page]")
            expect(active).to_be_visible()
            assert active.evaluate("""a => {
                const entry = a.getBoundingClientRect(), box = a.closest('.document-index-groups').getBoundingClientRect();
                return entry.width > 100 && entry.bottom <= box.bottom + 1 && entry.top >= box.top - 1;
            }"""), width
            expect(directory.locator(f'[data-document-branch="{entry["parent_id"]}"]')).to_have_attribute("aria-expanded", "true")
            page.goto(base + "/#documents/team-onboarding")
            expect(article.get_by_role("heading", level=2)).to_have_text(lookup["team-onboarding"]["title"])
            expect(tab).to_have_attribute("aria-current", "page")
            tab.click()
            expect(article.get_by_role("heading", level=2)).to_have_text(lookup[root]["title"])
            handbook = overview.locator('a[href="#documents/team-onboarding"]')
            handbook.focus()
            page.keyboard.press("Enter")
            expect(article.get_by_role("heading", level=2)).to_have_text(lookup["team-onboarding"]["title"])
            original = article.get_by_role("link", name="在飞书打开原件", exact=True)
            expect(original).to_be_focused()
            expect(original).to_have_accessible_description(lookup["team-onboarding"]["title"])
            page.go_back()
            expect(article.get_by_role("heading", level=2)).to_have_text(lookup[root]["title"])
            continue
        menu = directory.get_by_role("combobox", name="选择文档", include_hidden=True)
        assert menu.locator("option").count() == len(members)
        assert page.evaluate("document.documentElement.scrollWidth <= innerWidth"), width
        member_ids = {entry["id"] for entry in members}
        for child in (entry for entry in members if entry.get("parent_id") in member_ids):
            parent_link = directory.locator(f'li:has(> a[href="#documents/{child["parent_id"]}"])')
            expect(parent_link.locator(f'ul a[href="#documents/{child["id"]}"]')).to_have_count(1)
        other = next((item for item in reversed(members) if item["id"] != root), None)
        if other:
            if width <= 800:
                expect(menu).to_be_visible()
                menu.select_option(other["id"])
            else:
                directory.locator(f'a[href="#documents/{other["id"]}"]').click()
            expect(article.get_by_role("heading", level=2)).to_have_text(other["title"])
            expect(tab).to_have_attribute("aria-current", "page")
            if width > 800:
                assert directory.locator(".document-index-groups").evaluate("""el => {
                    const active = el.querySelector('[aria-current="page"]').getBoundingClientRect();
                    const list = el.getBoundingClientRect();
                    return active.top >= list.top - 1 && active.bottom <= list.bottom + 1;
                }""")
            page.go_back()
            expect(article.get_by_role("heading", level=2)).to_have_text(lookup[root]["title"])

    page.goto(base + "/#documents/layered-metrics")
    expect(article.get_by_role("heading", level=2)).to_have_text(lookup["layered-metrics"]["title"])
    expect(article.locator("section h3")).to_have_text([s["title"] for s in lookup["layered-metrics"]["sections"]])
    expect(article.locator("header a")).to_have_count(1)
    expect(article.locator(".document-return")).to_be_visible()
    assert article.locator(".document-live").evaluate(
        "el => !!(el.compareDocumentPosition(el.parentNode.querySelector('section')) & Node.DOCUMENT_POSITION_FOLLOWING)")
    page.goto(base + "/#documents/research-wiki")
    expect(page.locator("#documents-title")).to_have_text("文档中心")
    article, frame = page.locator(".document-reading"), page.frame_locator(".document-live iframe")
    expect(frame.get_by_role("heading")).to_have_text("源版本一")
    original = article.get_by_role("link", name="在飞书打开原件", exact=True)
    expect(original).to_have_attribute("rel", "noopener noreferrer")
    expect(original).to_have_attribute("href", lookup["research-wiki"]["url"])
    expect(article.locator("header > :not(.sr-only), .document-live > :not(iframe)")).to_have_count(1)
    assert article.evaluate("""el => {
        const title = el.querySelector('header h2').getBoundingClientRect();
        const offset = el.querySelector('iframe').getBoundingClientRect().top - el.getBoundingClientRect().top;
        return title.height <= 1 && title.width <= 1 && offset <= 64;
    }"""), width
    assert page.evaluate("document.documentElement.scrollWidth <= innerWidth"), width
    page.evaluate("location.hash = '#documents/agent-handbook'")
    expect(article.get_by_role("heading", level=2)).to_have_text("Agent 协作与接入指南")
    assert page.locator(".document-live iframe").count() == 0
    article.get_by_text("阅读平台原文", exact=True).click()
    expect(article.locator("pre")).to_have_attribute("data-state", "ready")
    assert article.locator("pre").text_content().replace("\r\n", "\n") == (ROOT / "docs/agent-guide.md").read_text(encoding="utf-8")
    state["text"] = "源版本二"
    page.go_back()
    expect(frame.get_by_role("heading")).to_have_text("源版本二")
    state["denied"] = True
    page.reload()
    expect(frame.get_by_role("heading")).to_have_text("请在飞书申请访问权限")
    expect(original).to_be_visible()
    assert "源版本二" not in article.text_content()
    long_id = "speech-state-context"
    page.evaluate("(id) => location.hash = '#documents/' + id", long_id)
    expect(article.get_by_role("heading", level=2)).to_contain_text("语音特质")
    assert page.evaluate("document.documentElement.scrollWidth <= innerWidth"), width
    page.evaluate("location.hash = '#documents/nonexistent'")
    expect(page.locator("#documents-status")).to_contain_text("未找到")
    assert page.locator(".document-live iframe").count() == 0

    for item in items:
        if item.get("source_mode") != "feishu_window":
            continue
        page.evaluate("(id) => location.hash = '#documents/' + id", item["id"])
        expect(article.get_by_role("heading", level=2)).to_have_text(item["title"])
        original = article.get_by_role("link", name="查看原文")
        expect(original).to_have_attribute("href", item["url"])
        expect(original).to_have_attribute("target", "_blank")
        expect(original).to_have_attribute("rel", "noopener noreferrer")
        expect(page.locator(".document-live iframe")).to_have_count(0)

    invalid = {"id": "wrong-host", "title": "其他来源", "source_mode": "feishu_live",
               "url": "https://example.invalid/wiki/untrusted", "summary": ""}
    context.route("**/api/workspace-docs", lambda r: r.fulfill(json={"items": [invalid]}))
    page.goto(base + "/#documents/wrong-host")
    page.reload()
    expect(article.get_by_role("heading", level=2)).to_have_text("其他来源")
    assert page.locator(".document-live iframe").count() == 0
    context.close()


def main():
    with TemporaryDirectory() as tmp:
        db = Path(tmp) / "catalog.sqlite3"
        import_catalog(sample_document(), db)
        state_dir = Path(tmp) / "state"
        state_dir.mkdir()
        index = json.loads((ROOT / "data/workspace-docs.json").read_text(encoding="utf-8"))
        for doc_id, parent in (("test-branch", "team-onboarding"), ("test-deep-entry", "test-branch")):
            index["items"].append({"id": doc_id, "parent_id": parent, "shelf": "onboarding",
                                   "title": "虚构浏览器测试文档 " + doc_id, "source_mode": "feishu_live",
                                   "url": "https://wcn5kauqqbj1.feishu.cn/wiki/" + doc_id})
        (state_dir / "workspace-docs.json").write_text(json.dumps(index), encoding="utf-8")
        http = create_server(db, port=0, state_dir=state_dir)
        thread = Thread(target=http.serve_forever, daemon=True)
        thread.start()
        try:
            base = f"http://127.0.0.1:{http.server_port}"
            with urlopen(base + "/api/workspace-docs") as response:
                items = json.load(response)["items"]
                assert any(item["id"] == "test-deep-entry" for item in items)
                assert "frame-src" not in response.headers["Content-Security-Policy"]
            with urlopen(base + "/") as response:
                policy = response.headers["Content-Security-Policy"]
            assert "frame-src 'self' https://wcn5kauqqbj1.feishu.cn;" in policy
            assert "frame-ancestors 'none'" in policy
            assert len(items) == len({item["id"] for item in items})
            assert all("body" not in item and "markdown" not in item for item in items)
            for item in items:
                if item["id"].startswith("seminar-"):
                    day = date.fromisoformat(item["id"].removeprefix("seminar-"))
                    year, week, _ = day.isocalendar()
                    urls = {link["url"] for section in item["sections"] for link in section.get("links", [])}
                    assert f"/progress/#team?week={year}-W{week:02}" in urls
            with sync_playwright() as runtime:
                browser = runtime.chromium.launch(executable_path=os.environ.get("RESEARCH_BROWSER_EXECUTABLE"))
                for width in (1440, 390, 320):
                    verify(browser, base, width, items)
                    print(f"PASS {width}px")
                browser.close()
        finally:
            http.shutdown()
            http.server_close()
            thread.join()


if __name__ == "__main__":
    main()
