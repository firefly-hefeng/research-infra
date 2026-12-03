"""Build one immutable team-results edition from the reviewed catalogue and host inventory.

Run with python -m research_weekly.build_results --help. Only reviewed aggregate figures
are copied. Directory listings, per-sample records and live credentials stay outside the site.
"""
import argparse
import copy
import hashlib
import io
import json
import os
import re
import tempfile
import zipfile
from pathlib import Path

from .results_report import render


def sha(data):
    return hashlib.sha256(data).hexdigest()


def encode(obj):
    return (json.dumps(obj, ensure_ascii=False, sort_keys=True, allow_nan=False, separators=(",", ":")) + "\n").encode()


def index(rows, name):
    keyed = {}
    for row in rows:
        key = row["id"]
        if not key or key in keyed:
            raise ValueError(f"{name} identifier repeated or empty: {key}")
        keyed[key] = row
    return keyed


def check_refs(row, field, allowed):
    missing = set(row.get(field, [])) - set(allowed)
    if missing:
        raise ValueError(f"{row.get('id', row.get('title'))}: unknown {field} {sorted(missing)}")


BEST_STATUSES = {"comparable_best", "single_high", "reliable", "incomparable", "undetermined"}
EVIDENCE_STATUSES = {"controlled", "development", "engineering", "exploratory"}
REVIEW_STATUSES = {"human_reviewed", "automatic"}


def assemble(catalogue, inventory, asset_dir):
    projects = index(catalogue["projects"], "project")
    records = index(catalogue["records"], "record")
    directions = index(catalogue["directions"], "direction")
    sources = index(catalogue["sources"], "source")
    if catalogue.get("review_status", "human_reviewed") not in REVIEW_STATUSES:
        raise ValueError("Invalid review status")
    owners = {r: row["project_id"] for r, row in records.items()}
    for row in records.values():
        if row["project_id"] not in projects:
            raise ValueError(f"Unassigned record {row['id']}")
        check_refs(row, "source_ids", sources)
    check_refs(catalogue, "overview_source_ids", sources)
    for d in directions.values():
        members = [p["id"] for p in projects.values() if p["direction_id"] == d["id"]]
        if set(members) != set(d["project_ids"]) or len(d["project_ids"]) != len(set(members)):
            raise ValueError(f"Inconsistent primary assignments for {d['id']}")
        check_refs(d, "representative_ids", members)
        check_refs(d, "source_ids", sources)
        if "method_overview" in d or "method_source_ids" in d:
            method, references = d.get("method_overview"), d.get("method_source_ids")
            if (not isinstance(method, str) or not method.strip() or len(method) > 4000
                    or not isinstance(references, list) or not references
                    or any(not isinstance(source, str) or not source for source in references)
                    or len(references) != len(set(references))):
                raise ValueError(f"Invalid direction method for {d['id']}: require text and distinct sources")
            check_refs(d, "method_source_ids", sources)
            member_sources = {source for ident in members for source in projects[ident].get("source_ids", [])}
            if not set(references) <= member_sources:
                raise ValueError(f"Direction method sources must belong to associated projects for {d['id']}")
        if d.get("evidence_status", "exploratory") not in EVIDENCE_STATUSES:
            raise ValueError(f"Invalid evidence status for {d['id']}")
    for p in projects.values():
        if p["direction_id"] not in directions or p["direction_id"] in p.get("secondary_direction_ids", []):
            raise ValueError(f"Invalid direction assignment for {p['id']}")
        check_refs(p, "secondary_direction_ids", directions)
        if set(p["record_ids"]) != {r for r, owner in owners.items() if owner == p["id"]}:
            raise ValueError(f"Record assignments differ for {p['id']}")
        if p.get("best_status", "undetermined") not in BEST_STATUSES:
            raise ValueError(f"Invalid best status for {p['id']}")
        if p.get("evidence_status", "exploratory") not in EVIDENCE_STATUSES:
            raise ValueError(f"Invalid evidence status for {p['id']}")
        result_ids = [row.get("id") for row in p.get("results", []) if row.get("id")]
        if len(result_ids) != len(set(result_ids)):
            raise ValueError(f"Repeated result id for {p['id']}")
        for field in ("best_result_ids", "representative_result_ids"):
            check_refs(p, field, result_ids)
        for row in [p, *p.get("results", [])]:
            if not row.get("source_ids"):
                raise ValueError(f"Missing scientific source for {p['id']}")
            check_refs(row, "source_ids", sources)
        review = p.get("evidence_review")
        if review:
            for row in (review, *review["tables"]):
                if not row.get("source_ids"):
                    raise ValueError(f"Uncited evidence in {p['id']}")
                check_refs(row, "source_ids", sources)
            for table in review["tables"]:
                if not table["rows"] or not all(len(row) == len(table["columns"]) for row in table["rows"]):
                    raise ValueError(f"Invalid result table in {p['id']}")
        p["physical"] = []
    for row in [*catalogue.get("assets", []), *catalogue.get("conflicts", []), *catalogue.get("actions", [])]:
        check_refs(row, "source_ids", sources)
        check_refs(row, "project_ids", projects)
        check_refs(row, "related_project_ids", projects)
    assets = {}
    unmapped = []
    for key, item in index(inventory["projects"], "scan record").items():
        # A workbook row wins over an identically named consolidated project.
        p = projects.get(owners.get(key, key))
        if p is None:
            unmapped.append(item)
        else:
            p["physical"].append(item)
        for f in item.get("figures", []):
            name = Path(f["asset"]).name
            if not re.fullmatch(r"[0-9a-f]{64}\.(?:png|jpe?g)", name) or name.split(".")[0] != f["sha256"]:
                raise ValueError(f"Invalid original figure name {name}")
            raw = (asset_dir / name).read_bytes()
            signature = b"\x89PNG\r\n\x1a\n" if name.endswith(".png") else b"\xff\xd8\xff"
            if sha(raw) != f["sha256"] or not raw.startswith(signature):
                raise ValueError(f"Figure does not match source {name}")
            assets[name] = raw
    catalogue["scope"] = inventory["scope"]
    # Keep non-project roots visible without guessing a scientific assignment.
    catalogue["unassigned_inventory"] = unmapped
    return assets


def build(synthesis, physical, output, discovery=None):
    data = json.loads(synthesis.read_bytes())
    scan = json.loads(physical.read_bytes())
    assets = assemble(data, scan, physical.parent / "figures")
    if discovery:
        extra = json.loads(discovery.read_bytes())
        seen = set()
        for row in extra["rows"]:
            key = (row["host"], row["path"])
            if key in seen:
                raise ValueError(f"Duplicate discovery root {key}")
            seen.add(key)
        data["discovery"] = extra
    # Include presentation changes in the edition identity as well as scholarly content.
    release = sha(encode(data) + Path(__file__).read_bytes() + Path(__file__).with_name("results_report.py").read_bytes())
    groups = [*data["unassigned_inventory"], *(g for p in data["projects"] for g in p["physical"])]
    for group in groups:
        for f in group.get("figures", []):
            f["url"] = f"api/research-results/{release}/figures/{Path(f['asset']).name}"
    data["revision"] = release
    catalog = copy.deepcopy(data)
    detail_files = {}
    if "discovery" in catalog:
        supplemental = catalog["discovery"]
        rows = supplemental.pop("rows")
        supplemental["urls"] = []
        for start in range(0, len(rows), 100):
            name = f"discovery/{start // 100 + 1}.json"
            detail_files[name] = encode({"rows": rows[start:start + 100]})
            supplemental["urls"].append(f"api/research-results/{release}/{name}")
    # The authenticated portal limits each response to 2 MB. A project detail is
    # loaded on demand, while its original figures remain visible on the overview.
    for p in catalog["projects"]:
        if not re.fullmatch(r"[A-Za-z0-9_-]{1,80}", p["id"]):
            raise ValueError(f"Unsafe project id {p['id']}")
        if not any(g.get("sources") for g in p["physical"]):
            continue
        name = "projects/" + p["id"] + ".json"
        detail_files[name] = encode({"physical": p["physical"]})
        p["detail_url"] = f"api/research-results/{release}/{name}"
        for group in p["physical"]:
            group["source_count"] = len(group.pop("sources", []))
    for group in catalog["unassigned_inventory"]:
        group["source_count"] = len(group.pop("sources", []))
    output.mkdir(exist_ok=True, parents=True)
    target = output / release
    products = {"summary.json": encode(data), "catalogue.json": encode(catalog),
                "report.md": render(data).encode(), **detail_files,
                **{"figures/" + key: value for key, value in assets.items()}}
    archive = io.BytesIO()
    with zipfile.ZipFile(archive, "w") as bundle:
        for name in ("summary.json", "report.md"):
            bundle.writestr(zipfile.ZipInfo(name), products[name], compress_type=zipfile.ZIP_DEFLATED)
    products["evidence.zip"] = archive.getvalue()
    for name, blob in products.items():
        if name != "summary.json" and len(blob) > 2_000_000:
            raise ValueError(f"{name} exceeds the authenticated portal response limit")
    if not target.exists():
        with tempfile.TemporaryDirectory(dir=output) as tmp:
            stage = Path(tmp) / "bundle"
            (stage / "figures").mkdir(parents=True)
            (stage / "projects").mkdir()
            (stage / "discovery").mkdir()
            for name, value in products.items():
                (stage / name).write_bytes(value)
            try:
                stage.rename(target)
            except OSError:
                if not target.is_dir():
                    raise
    for name, value in products.items():
        if (target / name).read_bytes() != value:
            raise ValueError(f"Incomplete edition {target}: {name}")
    with tempfile.NamedTemporaryFile(dir=output, delete=False) as ptr:
        ptr.write((release + "\n").encode())
        pointer = ptr.name
    os.replace(pointer, output / "current")
    return target


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    for arg in ("synthesis", "physical", "output"):
        parser.add_argument(arg, type=Path)
    parser.add_argument("--discovery", type=Path, help="Reviewed supplementary workbook directory index")
    args = parser.parse_args()
    print(build(args.synthesis, args.physical, args.output, args.discovery))

