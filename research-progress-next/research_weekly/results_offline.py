"""Render one self-contained offline reading copy from a built results edition."""
import argparse
from base64 import b64encode
import json
from pathlib import Path
import re

from markdown_it import MarkdownIt


CSS = """
:root{color-scheme:light;--ink:#172033;--rule:#d1d9e0;--muted:#445468;--accent:#154b85}
*{box-sizing:border-box}html{scroll-behavior:smooth;scroll-padding-top:1rem}body{margin:0;background:#f6f8fa;color:var(--ink);font:16px/1.7 system-ui,'Microsoft YaHei',sans-serif}
main{max-width:1180px;margin:auto;padding:40px clamp(16px,5vw,72px) 80px;background:white;overflow-wrap:anywhere}
h1{font-size:clamp(28px,4vw,46px);letter-spacing:-.035em;margin:.2em 0}h2{font-size:clamp(22px,3vw,31px);margin-top:2em;padding-top:1em;border-top:2px solid var(--rule)}
h3{margin-top:1.65em;line-height:1.4}h4{font-size:1.07em;color:var(--accent);margin-top:1.35em}li+li{margin-top:.28rem}p{max-width:88ch}
a{color:#09539b;text-underline-offset:.16em}a:focus-visible,summary:focus-visible{outline:3px solid #bb6800;outline-offset:3px}
img{display:block;max-width:100%;height:auto;max-height:740px;object-fit:contain;margin:1em auto}
table{display:block;overflow-x:auto;border-collapse:collapse;width:100%;margin:1em 0}th,td{border:1px solid var(--rule);padding:8px 12px;vertical-align:top;text-align:left}th{background:#f0f4f7}tr:nth-child(even){background:#fafbfc}
blockquote{margin-left:0;border-left:3px solid #c3cfde;padding:.2em 1em;color:var(--muted)}
details{margin:1em 0;border:1px solid var(--rule);padding:.8em 1em;border-radius:8px}summary{cursor:pointer;font-weight:600}
.offline-note{padding:.7em 1em;border-left:3px solid #557a9d;background:#f2f6f9;color:var(--muted)}
@media print{body{background:white}main{padding:0}a{color:inherit}h2,h3,h4{break-after:avoid}img{max-height:75vh}table{display:table}details{break-inside:auto}details:not([open])>*:not(summary){display:block}}
@media(max-width:600px){main{padding-top:20px}th,td{min-width:8em}td:last-child{min-width:11em}table{font-size:.94em}}
"""


def render(edition: Path, target: Path) -> Path:
    edition = edition.resolve()
    markdown = (edition / "report.md").read_text(encoding="utf-8")
    summary = json.loads((edition / "summary.json").read_text(encoding="utf-8"))
    body = MarkdownIt("commonmark", {"html": True}).enable("table").render(markdown)

    def image(match):
        name = match.group(1)
        raw = (edition / "figures" / name).read_bytes()
        kind = "png" if name.endswith(".png") else "jpeg"
        return 'src="data:image/' + kind + ';base64,' + b64encode(raw).decode() + '"'

    body = re.sub(
        r'src="https://rmp\.wuwangwo\.top/progress/api/research-results/[0-9a-f]{64}/figures/([0-9a-f]{64}\.(?:png|jpe?g))"',
        image,
        body,
    )
    heading = "<h2>可复核的原始来源</h2>"
    if heading in body:
        first, sources = body.split(heading, 1)
        body = first + heading + "<details><summary>按来源编号定位原件、日期、摘录及校验值</summary>" + sources + "</details>"
    status = "Agent 自动整理版" if summary.get("review_status") == "automatic" else "人工审阅版"
    note = f'<p class="offline-note">{status} · 版本 <code>{summary["revision"]}</code>。图表来自对应原始文件；完整路径、日期和校验值见各图注及来源附录。</p>'
    title = "团队成果总结 · " + summary.get("as_of", "")
    document = ('<!doctype html><html lang="zh-CN"><meta charset="utf-8">'
                '<meta name="viewport" content="width=device-width,initial-scale=1">'
                f"<title>{title}</title><style>{CSS}</style><main>{note}{body}</main></html>")
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(document, encoding="utf-8")
    return target


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("edition", type=Path, help="包含 report.md、summary.json 和 figures/ 的版本目录")
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    print(render(args.edition, args.output))
