"""Publish team-visible asset metadata from the three shared library roots (Linux)."""
import argparse
import hashlib
import json
import os
import re
import stat
import tempfile
from datetime import datetime, timezone
from pathlib import Path

ROOTS = {"dataset": "datasets", "model": "models", "bench": "bench"}
TITLES = {"dataset": "数据集", "model": "模型", "bench": "评测基准"}
SCHEMA = "sounex.asset.v1"
ID = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]{0,127}\Z")
MANIFEST = "sounex-asset.json"
# These top-level names were checked on the team share on 2026-12-07. Existing
# collections such as easystore and huggingface are served by the curated catalog.
LEGACY = {
    "bench": {"adbench"},
    "dataset": set("ami-meeting-corpus androids BMD-HS Children-Heart-Sound CirCor-DigiScope Coswara COUGHVID Czech-Laryngectomy deeply-nonverbal-vocalization easycall emov-db Expresso HF-Lung-V1 HFrEF-ECG-PCG Indian-Stroke-Speech libritts MDVR-KCL MMAU-Pro nonspeech7k PhysioNet-CinC-2016 RAVDESS-Speech Saarbruecken-Voice Spanish-Phonological subesco talkbank TORGO UGAkan-ImpairedSpeech UK-COVID UltraSuite-Cleft UltraSuite-UPX UltraSuite-UX2020 UltraSuite-UXSSD VOICED wenetspeech".split()),
    "model": set("Qwen3-4B Qwen3-Omni-30B-A3B-Captioner StresSLM Qwen3-0.6B ATST-F Qwen2-Audio-7B-Instruct StutteredSpeechASR wavlm-large DuplexJev-4B-Para whisper-small Qwen3-8B-GGUF PASE speaker-diarization-community-1 emotion2vec_plus_large msclap DisfluencyDetectionAudio pe-a-frame-base Roformer-SpeechSep Qwen3-ForcedAligner-0.6B UrgentMOS emphases ProWhistress-cn Bandit-v2 beats Qwen3-ASR-1.7B Qwen3-8B Qwen2.5-Omni-7B DeepFilterNet3 MOSS-Transcribe-Diarize".split()),
}

def text_field(obj, name, maxlen=2048):
    value = obj.get(name)
    if not isinstance(value, str) or not value.strip() or len(value) > maxlen or any(ord(c) < 32 and c != "\n" for c in value):
        raise ValueError("Invalid field: " + name)
    return value.strip()


def validated(raw, kind):
    if not isinstance(raw, dict) or raw.get("schema") != SCHEMA or raw.get("kind") != kind or raw.get("visibility") != "lab":
        raise ValueError("Unpublished manifest")
    names = ["title", "version", "summary", "source", "license", "usage", "quantity"]
    if kind == "bench":
        names.extend(["task", "split", "metric"])
    return {k: text_field(raw, k, 160 if k in ("title", "version") else 2048) for k in names}


def validated_aliases(raw):
    if not isinstance(raw, dict) or "aliases" not in raw or raw["aliases"] is None:
        return []
    aliases = raw["aliases"]
    if not isinstance(aliases, list) or len(aliases) > 20:
        raise ValueError("Invalid field: aliases")
    seen, result = set(), []
    for item in aliases:
        if not isinstance(item, str) or len(item) > 160 or any(ord(c) < 32 for c in item):
            raise ValueError("Invalid field: aliases")
        cleaned = " ".join(item.split())
        if not cleaned:
            raise ValueError("Invalid field: aliases")
        if cleaned not in seen:
            seen.add(cleaned)
            result.append(cleaned)
    return result


def publication_digest(kind, fields, aliases=None):
    # Hash only the short declaration, not large payloads.
    payload = dict(kind=kind, fields=fields)
    if aliases:
        payload["aliases"] = list(aliases)
    data = json.dumps(payload, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(data.encode()).hexdigest()


def read_manifest(fd):
    try:
        manifest = os.open(MANIFEST, os.O_RDONLY | os.O_NONBLOCK | os.O_NOFOLLOW, dir_fd=fd)
    except FileNotFoundError:
        return None
    with os.fdopen(manifest, "rb") as stream:
        info = os.fstat(stream.fileno())
        if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1 or info.st_size > 32_768:
            raise ValueError("Invalid metadata file")
        content = stream.read(32_769)
        if len(content) > 32_768:
            raise ValueError("Oversize metadata")
        return json.loads(content)


def legacy_metadata(fd, kind, slug):
    if slug not in LEGACY[kind]:
        return None
    version = None
    versions = []
    if kind == "bench" and slug == "adbench":
        try:
            target = os.readlink("current", dir_fd=fd)
            if ID.fullmatch(target) and stat.S_ISDIR(os.stat(target, dir_fd=fd, follow_symlinks=False).st_mode):
                version = target
        except OSError:
            pass
        for name in os.listdir(fd):
            if not re.fullmatch(r"[0-9]{1,6}\.[0-9]{1,6}\.[0-9]{1,6}", name):
                continue
            info = os.stat(name, dir_fd=fd, follow_symlinks=False)
            if stat.S_ISDIR(info.st_mode) and info.st_mode & 0o005 == 0o005:
                versions.append(name)
        versions.sort(key=lambda name: tuple(int(part) for part in name.split(".")))
    return dict(title="ADBench" if kind == "bench" and slug == "adbench" else slug,
                summary="认知语音任务的评测工具和版本入口。" if kind == "bench" else "已在共享盘发现的" + TITLES[kind] + "目录。",
                version=version, versions=versions)


def collect(share):
    rows, rejected = [], {}
    now = datetime.now(timezone.utc).isoformat(timespec="seconds")
    flags = os.O_DIRECTORY | os.O_NOFOLLOW | os.O_RDONLY
    for kind, root in ROOTS.items():
        rejected[kind] = 0
        rootfd = os.open(share / root, flags)
        try:
            for slug in sorted(os.listdir(rootfd)):
                if not ID.fullmatch(slug) or slug in {".", ".."}:
                    continue
                try:
                    if not stat.S_ISDIR(os.stat(slug, dir_fd=rootfd, follow_symlinks=False).st_mode):
                        continue
                    fd = os.open(slug, flags, dir_fd=rootfd)
                    try:
                        raw = read_manifest(fd)
                        data = validated(raw, kind) if raw is not None else legacy_metadata(fd, kind, slug)
                        aliases = validated_aliases(raw) if raw is not None else []
                    finally:
                        os.close(fd)
                except (OSError, ValueError, RecursionError):
                    rejected[kind] += 1
                    continue
                if data is None:
                    continue
                location = f"/data/share/{root}/{slug}"
                row = dict(id=f"shared-{kind}-" + hashlib.sha256(slug.encode()).hexdigest()[:24],
                           kind=kind, location=location, declared=raw is not None, fields=data)
                if aliases:
                    row["aliases"] = aliases
                # Only completed, explicitly submitted uploads enter the write queue.
                # Old declarations remain readable without creating new ledger rows.
                request = raw.get("ledger_sync") if isinstance(raw, dict) else None
                if (isinstance(request, dict) and request.get("ready") is True
                        and request == {"ready": True, "version": data.get("version"),
                                        "metadata_sha256": publication_digest(kind, data, aliases or None)}):
                    row["ledger_requested"] = True
                rows.append(row)
        finally:
            os.close(rootfd)
    return dict(schema_version=1, observed_at=now, rejected=rejected, items=rows)


def write_snapshot(share, output):
    data = collect(share)
    with tempfile.NamedTemporaryFile("w", encoding="utf-8", dir=output.parent, delete=False) as stream:
        tmp = Path(stream.name)
        try:
            json.dump(data, stream, ensure_ascii=False)
            stream.flush()
            os.fsync(stream.fileno())
        except BaseException:
            tmp.unlink(missing_ok=True)
            raise
    try:
        os.replace(tmp, output)
    finally:
        tmp.unlink(missing_ok=True)
    return data


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--share", type=Path, default=Path("/data/share"))
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    result = write_snapshot(args.share, args.output)
    print(json.dumps(dict(observed_at=result["observed_at"], items=len(result["items"]), rejected=result["rejected"])))
