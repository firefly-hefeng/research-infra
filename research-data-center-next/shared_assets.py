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
STORAGE_TIERS = ("hot", "cold")
TIER_ROOTS = {"hot": "/data/share", "cold": "/data/share_cold"}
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


def validated_owner(raw):
    if not isinstance(raw, dict) or "owner" not in raw or raw["owner"] is None:
        return None
    owner = raw["owner"]
    if not isinstance(owner, str) or len(owner) > 120 or any(ord(c) < 32 for c in owner):
        raise ValueError("Invalid field: owner")
    cleaned = owner.strip()
    if not cleaned:
        raise ValueError("Invalid field: owner")
    return cleaned


def validated_storage_tier(raw, default="hot"):
    if not isinstance(raw, dict) or "storage_tier" not in raw or raw["storage_tier"] is None:
        return default
    tier = raw["storage_tier"]
    if not isinstance(tier, str) or tier not in STORAGE_TIERS:
        raise ValueError("Invalid field: storage_tier")
    return tier


def publication_digest(kind, fields, aliases=None, owner=None, storage_tier=None):
    # Hash only the short declaration, not large payloads.
    payload = dict(kind=kind, fields=fields)
    if aliases:
        payload["aliases"] = list(aliases)
    if owner:
        payload["owner"] = owner
    if storage_tier and storage_tier != "hot":
        payload["storage_tier"] = storage_tier
    data = json.dumps(payload, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(data.encode()).hexdigest()


def has_readme(fd):
    try:
        rfd = os.open("README.md", os.O_RDONLY | os.O_NONBLOCK | os.O_NOFOLLOW, dir_fd=fd)
    except OSError:
        return False
    with os.fdopen(rfd, "rb") as stream:
        info = os.fstat(stream.fileno())
        if not stat.S_ISREG(info.st_mode) or info.st_size <= 0:
            return False
        sample = stream.read(8192)
        return bool(sample.strip())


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


def _collect_tier(base_dir, tier, rows, rejected, *, optional_roots=False):
    flags = os.O_DIRECTORY | os.O_NOFOLLOW | os.O_RDONLY
    base_prefix = TIER_ROOTS[tier]
    for kind, root in ROOTS.items():
        target = base_dir / root
        try:
            rootfd = os.open(target, flags)
        except FileNotFoundError:
            if optional_roots:
                continue
            raise
        except OSError:
            if optional_roots:
                rejected[kind] += 1
                continue
            raise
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
                        readme_ok = has_readme(fd)
                        if raw is not None:
                            data = validated(raw, kind)
                            aliases = validated_aliases(raw)
                            owner = validated_owner(raw)
                            declared_tier = validated_storage_tier(raw, default="hot")
                        else:
                            data = legacy_metadata(fd, kind, slug) if tier == "hot" else None
                            aliases = []
                            owner = None
                            declared_tier = tier
                    finally:
                        os.close(fd)
                except (OSError, ValueError, RecursionError):
                    rejected[kind] += 1
                    continue
                if data is None:
                    continue
                location = f"{base_prefix}/{root}/{slug}"
                row = dict(id=f"shared-{kind}-" + hashlib.sha256(slug.encode()).hexdigest()[:24],
                           kind=kind, location=location, storage_tier=tier,
                           declared=raw is not None, has_readme=readme_ok, fields=data)
                if aliases:
                    row["aliases"] = aliases
                if owner:
                    row["owner"] = owner
                # Only completed, explicitly submitted uploads matching their physical tier enter the write queue.
                # Old declarations remain readable without creating new ledger rows.
                request = raw.get("ledger_sync") if isinstance(raw, dict) else None
                if (raw is not None and declared_tier == tier
                        and isinstance(request, dict) and request.get("ready") is True
                        and request == {"ready": True, "version": data.get("version"),
                                        "metadata_sha256": publication_digest(kind, data, aliases or None, owner, tier)}):
                    row["ledger_requested"] = True
                rows.append(row)
        finally:
            os.close(rootfd)


def collect(share, cold_share=None):
    rows, rejected = [], {kind: 0 for kind in ROOTS}
    now = datetime.now(timezone.utc).isoformat(timespec="seconds")
    share_path = Path(share)
    if share_path.is_symlink():
        for kind in ROOTS:
            rejected[kind] += 1
    else:
        _collect_tier(share_path, "hot", rows, rejected, optional_roots=False)
    if cold_share is not None:
        cold_path = Path(cold_share)
        if cold_path.exists() and not cold_path.is_symlink():
            _collect_tier(cold_path, "cold", rows, rejected, optional_roots=True)
        elif cold_path.is_symlink():
            for kind in ROOTS:
                rejected[kind] += 1
    # Disambiguate catalog IDs and fail-closed on ledger_requested when the same (kind, slug) exists in both hot and cold.
    counts = {}
    for row in rows:
        key = (row["kind"], row["location"].rsplit("/", 1)[-1])
        counts[key] = counts.get(key, 0) + 1
    for row in rows:
        key = (row["kind"], row["location"].rsplit("/", 1)[-1])
        if counts[key] > 1:
            row["tier_conflict"] = True
            row.pop("ledger_requested", None)
            if row.get("storage_tier") == "cold":
                row["id"] = row["id"] + "-cold"
    return dict(schema_version=1, observed_at=now, rejected=rejected, items=rows)


def write_snapshot(share, output, cold_share=None):
    data = collect(share, cold_share=cold_share)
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
    parser.add_argument("--cold-share", type=Path, default=None)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    result = write_snapshot(args.share, args.output, cold_share=args.cold_share)
    print(json.dumps(dict(observed_at=result["observed_at"], items=len(result["items"]), rejected=result["rejected"])))
