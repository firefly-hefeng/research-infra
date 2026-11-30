"""Read the reviewed team result edition under the existing team-sharing policy."""
import re

from flask import Blueprint, abort, current_app, send_file

from .core import child, read_text
from .daily_reports import team_sharing_enabled

blueprint = Blueprint("research_results", __name__)
EDITION = re.compile(r"[0-9a-f]{64}")
IMAGE = re.compile(r"[0-9a-f]{64}\.(?:png|jpe?g)")


def edition_dir(revision=None):
    cfg = current_app.config["RESEARCH"]
    if not team_sharing_enabled(cfg):
        abort(403)
    root = child(cfg["roots"]["state"], "research-results")
    if revision is None:
        revision = read_text(child(root, "current"), 80).strip()
    if not EDITION.fullmatch(revision):
        abort(404)
    return child(root, revision)


@blueprint.get("/api/research-results")
def summary():
    return send_file(child(edition_dir(), "catalogue.json"), mimetype="application/json")


@blueprint.get("/api/research-results/<revision>/projects/<name>.json")
def project(revision, name):
    directory = edition_dir(revision)
    if not re.fullmatch(r"[A-Za-z0-9_-]{1,80}", name):
        abort(404)
    return send_file(child(directory, "projects", name + ".json"), mimetype="application/json")


@blueprint.get("/api/research-results/<revision>/discovery/<int:page>.json")
def discovery(revision, page):
    return send_file(child(edition_dir(revision), "discovery", f"{page}.json"), mimetype="application/json")


@blueprint.get("/api/research-results/report.md")
def report():
    return send_file(child(edition_dir(), "report.md"), mimetype="text/markdown",
                     as_attachment=True, download_name="团队成果总结.md")


@blueprint.get("/api/research-results/evidence.zip")
def evidence_index():
    return send_file(child(edition_dir(), "evidence.zip"), mimetype="application/zip",
                     as_attachment=True, download_name="团队成果证据索引.zip")


@blueprint.get("/api/research-results/<revision>/figures/<name>")
def figure(revision, name):
    directory = edition_dir(revision)
    if not IMAGE.fullmatch(name):
        abort(404)
    return send_file(child(directory, "figures", name),
                     mimetype="image/png" if name.endswith(".png") else "image/jpeg")
