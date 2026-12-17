"""Read-only browsing view of the server catalog and the supplemental Feishu ledger."""

import json
import hashlib
from dataset_cards import enrich_cards, finalize_cards, apply_card_editorials
from shared_assets import ROOTS, TITLES
import re
from datetime import datetime, timezone
from pathlib import Path, PurePosixPath
from urllib.parse import parse_qsl, urlencode, urlsplit


TALKBANK_CLASS = {
    "asd": "autism", "biling": "conversation", "ca": "conversation",
    "childes": "child-language", "class": "language-learning", "fluency": "fluency",
    "homebank": "child-language", "open": "linguistics-material", "phon": "speech-sound",
    "psyling": "linguistics-material", "samtale": "conversation", "slabank": "language-learning",
}
TALKBANK_LABEL = {
    "asd": "ASDBank", "biling": "双语语料", "ca": "CABank", "childes": "CHILDES",
    "class": "ClassBank", "fluency": "FluencyBank", "homebank": "HomeBank",
    "open": "开放材料", "phon": "PhonBank", "psyling": "PsyLing",
    "samtale": "丹麦口语资料", "slabank": "SLABank",
}
TALKBANK_NON_CORPUS = {"ca/Examples", "fluency/Examples", "open/APROCSA-training", "open/general"}
LANGUAGE_LABEL = {
    "Chinese": "中文", "Clinical": "临床资料", "Clinical-Eng": "英语临床资料",
    "Clinical-Other": "其他临床资料", "Dutch": "荷兰语", "EastAsian": "东亚语种",
    "Eng-AAE": "非裔美国英语", "Eng-NA": "北美英语", "Eng-UK": "英国英语",
    "English": "英语", "French": "法语", "German": "德语", "Greek": "希腊语",
    "Italian": "意大利语", "Japanese": "日语", "Mandarin": "普通话",
    "Spanish": "西班牙语", "Biling": "双语", "Other": "其他语言",
}
LOCAL_TITLES = {
    "clinical_audio_date_label_lexical_20260929_r360": "临床录音日期与标签词汇核对",
    "clinical_audio_date_lead_20260929_r357": "临床录音日期线索",
    "clinical_audio_date_lead_catalog_20260929_r359": "临床录音日期线索目录",
    "clinical_audio_date_lead_overlap_20260929_r358": "临床录音日期线索交叉核对",
    "clinical_audio_date_lead_semantics_20260929_r361": "临床录音日期字段释义",
    "clinical_candidate_context_20260929_r356": "临床语音候选来源说明",
    "clinical_other_roots_20260929_r362": "其他临床语音目录排查",
    "clinical_other_roots_db_20260929_r363": "其他临床语音索引",
    "clinical_sheet_full_20260929_r355": "临床语音清点表",
    "clinical_voice_agent_candidate_20260929_r364": "临床语音候选条目",
    "cross_language_task_moe_v1_sources": "跨语言认知语音研究的公开来源包",
    "BedeSpeech公开原始ZIP": "BedeSpeech 孟加拉语认知语音原始包",
    "parlo_campplus_cross_task_20260929_r353": "PARLO 跨任务说话人分析",
    "parlo_campplus_role_reference_20260929_r354": "PARLO 说话人角色参考资料",
    "parlo_target_turns_r337_code": "PARLO 目标话轮整理代码",
    "parlo_target_turns_r337_private": "PARLO 目标话轮音频",
    "parlo_target_turns_r337_receipts": "PARLO 目标话轮整理回执",
    "picture_audio_gateway_v1_20260918": "看图语音质检与说话人复核",
    "picture_feature_bundle_v1_staging_20260919": "看图语音特征整理记录",
    "research_platform": "科研共享数据与特征总入口",
    "feature_library/common": "统一特征库的公共输入",
    "ad_speech_full_feature_benchmark_20260622_v1": "认知语音多组特征对照实验",
    "ad_speech_interpretable_8group_first_result_20260628_v2_progress": "认知语音八组可解释特征实验进展",
    "ad_speech_interpretable_8group_mingfan_full_strict_schema_20260627_v1": "认知语音八组可解释特征实验（严格字段版）",
    "ad_speech_multilingual_benchmark_20260623_v6_pitt_cookie_interpretable_qwen": "Pitt Cookie Theft 多语言认知实验工件",
    "costa-reproduction-20260906": "COSTA 复现实验记录",
    "hc_mci_ad_temporal_v15_20260810": "认知分组的时序建模实验",
    "stateful-cognitive-gate1": "认知状态建模第一阶段实验",
    "stateful-cognitive-real-r24-20260907": "认知状态建模 R24 实验",
    "voice-health-encoder-20260908": "声音健康编码器早期实验",
    "chinese_dementia_audio_pilot": "中文认知相关公开音频试点",
    "topic_patient_audio": "病理主题公开素材的检索与审阅入口",
    "topic_precision_review_20260717_v2": "公开语音主题筛选复核",
}
FEATURE_TITLES = {
    "egemaps_voice_quality": "eGeMAPS 声学特征", "emotion2vec_plus_large_20s": "emotion2vec+ 情绪语音表示",
    "qwen3_embedding_06b_s4_text": "Qwen3-Embedding 文本向量", "time-frequency": "时频特征",
    "wav2vec2_large_lv60": "Wav2Vec2 Large LV60 语音表示", "wavlm_large": "WavLM Large 语音表示",
    "whisper_large_v3_encoder": "Whisper Large v3 编码器表示", "xlm_roberta_asr": "XLM-RoBERTa 文本表示",
}
PUBLIC_STATUS = {
    "verified": "已登记", "documented": "有来源记录", "discovered": "目录已发现",
    "missing": "待定位", "partial": "已核对部分", "restricted": "访问受限",
}
COUNT_SUFFIX = {
    "全部可见文件（不等于数据样本）": "个可见文件",
    "音频文件/候选文件（非独立录音或人数）": "个音频或候选文件",
    "已识别特征文件（非独立录音或人数）": "个特征文件",
    "压缩包文件（包内音频数量未据此推定）": "个压缩包",
    "目录直接文件数（不是权重数或样本数）": "个模型目录文件",
}
FEISHU_RECORD_ID = re.compile(r"rec[A-Za-z0-9]{4,60}\Z")
CARD_URL = re.compile(r"/docs/cards/reg-[a-zA-Z0-9-]+\.html\Z")
SECRET_PARAMS = {"access_token", "api_key", "app_secret", "key", "password", "signature", "token"}


def read_document(root, filename):
    return json.loads((root / filename).read_text(encoding="utf-8"))


def load_library(data_root, state_dir=None):
    """Use the same cached sources for browsing and draft conflict checks."""
    payload = None
    if state_dir:
        try:
            payload = library_payload(data_root, ledger_override=read_document(state_dir, 'feishu-library-sync.json'))
        except (ValueError, OSError, TypeError, KeyError):
            pass
    payload = payload or library_payload(data_root)
    if state_dir:
        try:
            shared = read_document(state_dir, 'shared-assets.json')
        except FileNotFoundError:
            pass
        else:
            try:
                ledger = read_document(state_dir, 'asset-ledger/status.json')
                if not isinstance(ledger, dict) or ledger.get('schema') != 'sounex.ledger-status.v1':
                    ledger = None
            except (OSError, ValueError):
                ledger = None
            add_shared_assets(payload, shared, ledger)
        try:
            ledger_snapshot = read_document(state_dir, 'asset-ledger/snapshot.json')
            if isinstance(ledger_snapshot, dict) and ledger_snapshot.get('schema') == 'sounex.ledger-snapshot.v1':
                apply_ledger_snapshot(payload, ledger_snapshot)
        except (OSError, ValueError, TypeError, KeyError):
            pass
    apply_card_editorials(payload, data_root)
    apply_storage_review(payload, data_root)
    deduplicate_library_cards(payload)
    finalize_cards(payload)
    return payload


def taxonomy_index(categories):
    return {child["id"]: (category, child) for category in categories for child in category["children"]}


def safe_url(value):
    if not isinstance(value, str) or not value:
        return None
    try:
        parsed = urlsplit(value)
        query = {key.lower() for key, _ in parse_qsl(parsed.query, keep_blank_values=True)}
    except ValueError:
        return None
    if parsed.scheme == "https" and parsed.hostname and not (parsed.username or parsed.password) and not (query & SECRET_PARAMS):
        return value
    return None


def first_source(research):
    for source in research.get("sources", []):
        url = safe_url(source.get("url"))
        if url:
            return url
    return None


def model_subcategory(name):
    lowered = name.lower()
    if "midasheng" in lowered:
        return "spatial-audio"
    if any(part in lowered for part in ("asr", "whisper", "forcedaligner")):
        return "speech-recognition"
    if any(part in lowered for part in ("wav2vec", "wavlm")):
        return "audio-representation"
    if any(part in lowered for part in ("qwen", "bge", "roberta")):
        return "language-models"
    return "directory-only"


def catalog_subcategory(entry, group, legacy_name):
    if entry["kind"] == "model":
        return model_subcategory(legacy_name)
    if group.startswith("talkbank/"):
        bank = group.split("/", 1)[1]
        return TALKBANK_CLASS.get(bank, "voice-collection")
    if group == "datasets/talkbank":
        return "voice-collection"
    if group == "easystore/research_platform":
        return "shared-feature"
    if group in {"easystore/clinical", "easystore/parlo", "wuwangwo/experiments"}:
        return "cognitive-research"
    if group == "easystore/other":
        return "picture-description" if legacy_name.startswith("picture_") else "cognitive-cohorts"
    if group in {"wuwangwo/prod", "wuwangwo/staging"}:
        return "application-material" if entry["subtype"] != "directory_collection" else "directory-only"
    if group == "wuwangwo/fmn" and legacy_name.startswith(("topic", "public_audio_crawler", "chinese_dementia")):
        return "candidate-material"
    return "directory-only"


def catalog_title(entry, group, legacy_name):
    if group.startswith("talkbank/"):
        parts = entry["display_name"].split("/")
        label = TALKBANK_LABEL.get(parts[1], parts[1]) if len(parts) > 1 else "TalkBank"
        if len(parts) == 2:
            return label + " 资料入口"
        return LANGUAGE_LABEL.get(parts[-1], parts[-1]) + " · " + label
    if entry["display_name"] in LOCAL_TITLES:
        return LOCAL_TITLES[entry["display_name"]]
    if legacy_name in LOCAL_TITLES:
        return LOCAL_TITLES[legacy_name]
    if group.startswith("wuwangwo/"):
        titles = {"call_transcripts": "应用通话与转写", "scale_recordings": "量表交互录音", "demo": "演示资料目录",
                  "migrations": "数据迁移目录", "public_media": "媒体资料目录", "storage": "存储目录",
                  "call-transcripts-dev": "通话转写开发目录", "family_guard_avatars": "家庭守护形象资料",
                  "family_guard_avatars-dev": "家庭守护形象开发目录"}
        if legacy_name in titles:
            environment = {"prod": "生产环境", "staging": "预发布环境"}.get(group.split("/")[1])
            return titles[legacy_name] + (f" · {environment}" if environment else "")
        platform = next((label for key, label in (("bilibili", "哔哩哔哩"), ("douyin", "抖音"), ("xiaohongshu", "小红书")) if key in legacy_name), None)
        if platform:
            phase = "预筛选" if "prefilter" in legacy_name else ("明细" if "-details-" in legacy_name or legacy_name.endswith("-details") else "整理")
            revision = " · 第二版" if (legacy_name.endswith("-v2") or "-v2-" in legacy_name) else ""
            return platform + "主题语音候选" + phase + revision
    return FEATURE_TITLES.get(legacy_name, entry["display_name"])


def catalog_role(entry, group, research, legacy_name):
    kind, subtype = entry["kind"], entry["subtype"]
    if kind == "model":
        return "训练交付" if "MiDasheng" in legacy_name else {"model_weights": "模型权重", "directory_collection": "模型目录"}.get(subtype, "模型资料")
    if group.startswith("talkbank/"):
        name = entry["display_name"].removeprefix("TalkBank/")
        if name in TALKBANK_NON_CORPUS or group in {"talkbank/open", "talkbank/psyling"}:
            return "样例与学术资料"
        return "子库目录" if research.get("confidence") != "official_match" else "语料入口"
    if legacy_name.startswith("parlo_target_turns_r337_private"):
        return "派生录音"
    if legacy_name.startswith("topic_patient_crawler-code"):
        return "工程工件"
    if group == "wuwangwo/fmn" and legacy_name.startswith(("topic", "public_audio_crawler", "chinese_dementia")):
        return "候选素材" if subtype == "dataset" else "候选整理工件"
    return {"artifact": "实验与整理工件", "feature": "派生特征", "directory_collection": "目录入口", "collection": "清单或资料集合"}.get(subtype, "数据资料")


def concise_text(value):
    text = " ".join(value.split())
    for prefix in ("官方介绍", "官方说明", "官方索引", "官方将此语料描述为", "官方将该组描述为"):
        if text.startswith(prefix):
            return text.removeprefix(prefix).lstrip("：: ")
    return text


def catalog_summary(entry, group, research, legacy_name, title):
    if group == "easystore/clinical":
        return f"{title}的历史整理文件。适合追溯原数据入口与清点过程，正式分析前需核对所引用的录音清单。"
    if group == "easystore/parlo":
        details = {
            "parlo_target_turns_r337_code": "整理派生话轮的代码目录，可用于复现切段与说话人筛选。",
            "parlo_target_turns_r337_private": "从原始访谈整理出的目标说话人话轮，可用于提取角色相关的语音特征。",
            "parlo_target_turns_r337_receipts": "话轮整理回执，可用于追溯派生文件和处理批次。",
            "parlo_campplus_cross_task_20260929_r353": "用于检查不同任务中说话人表示的研究记录，可追溯到相应清单。",
            "parlo_campplus_role_reference_20260929_r354": "用于复核参与者和访谈者角色的参考资料，适合与原始清单对照。",
        }
        return "PARLO 是面向认知研究的德语临床语音库，包含命名、叙事和复述等任务。" + details.get(legacy_name, "这个入口保存团队已有的整理资料。")
    if group == "wuwangwo/experiments":
        lead = {
            "ad_speech_full_feature_benchmark_20260622_v1": "比较多类语音特征在认知任务中的表现。",
            "ad_speech_interpretable_8group_first_result_20260628_v2_progress": "记录八组可解释特征的初步实验结果。",
            "ad_speech_interpretable_8group_mingfan_full_strict_schema_20260627_v1": "记录八组语音特征在统一字段约定下的历史实验。",
            "ad_speech_multilingual_benchmark_20260623_v6_pitt_cookie_interpretable_qwen": "围绕 Pitt 看图叙事整理的认知语音实验资料。",
            "costa-reproduction-20260906": "用于追溯 COSTA 实验的复现内容和产物。",
            "hc_mci_ad_temporal_v15_20260810": "研究健康对照、轻度认知障碍与阿尔茨海默病分组中的时序表示。",
            "stateful-cognitive-gate1": "保存认知状态建模第一阶段的准备与实验记录。",
            "stateful-cognitive-real-r24-20260907": "保存认知状态建模 R24 批次的历史工件。",
            "voice-health-encoder-20260908": "保存声音健康编码器的早期研究包。",
        }.get(legacy_name, "保存历史认知语音实验资料。")
        return lead + "复用时从原实验说明核对输入、划分和指标。"
    if group == "wuwangwo/fmn" and legacy_name.startswith("topic_patient_crawler-code"):
        return "按病理主题寻找公开语音的工程整理版本，可追溯检索、转写或筛查的实现。术语与筛选结果需回原资料核对。"
    if group == "wuwangwo/fmn" and legacy_name.startswith("topic_patient_media"):
        return f"{title}阶段留下的公开录音线索和审阅记录。适合复核采样来源、标注依据与使用条件。"
    if legacy_name == "research_platform":
        return "已有共享科研资料的导航入口。通过目录、清单和版本说明寻找公共输入、派生特征及相应研究。"
    if entry["display_name"] == "feature_library/common":
        return "统一特征库的公共输入和派生资料，含音频引用及转写、表达、时间线和言语行为等结构化结果。复用时需核对清单、处理版本和授权。"
    if legacy_name == "modelscope":
        return "ModelScope 模型缓存的目录入口，可从此定位已登记的模型存放位置。具体模型列表及权重完整性仍需核对。"
    if entry["subtype"] == "directory_collection" and not research.get("sources"):
        return "历史目录登记，可从原卡查询位置和上级资料。目录中的文件范围、标签与用途待核对。"
    if legacy_name.startswith("Qwen3-") and model_subcategory(legacy_name) == "language-models":
        return f"{legacy_name} 是 Qwen3 系列的文本生成模型，可用于总结、信息提取和问答。比较不同尺寸时可固定提示词与评测集。"
    if legacy_name == "faster-whisper-large-v3-turbo":
        return "Whisper large-v3-turbo 的 CTranslate2 转换权重，适合用 faster-whisper 运行语音转写。使用前需核对本地模型版本和加载配置。"
    background = research.get("background")
    if background:
        summary = concise_text(background)
        if summary and summary[-1] not in ".。！？":
            summary += "。"
        return summary
    return "现有科研资料的登记入口，可通过原卡核对来源与研究条件。"


def count_label(documentation):
    quantity = documentation.get("quantity", {})
    value = quantity.get("primary_value")
    unit = quantity.get("unit")
    if value is None or not unit:
        return None
    display = f"{int(value):,}" if str(value).isdigit() else str(value)
    return f"{display} {COUNT_SUFFIX.get(unit, unit)}"


def catalog_cards(mapping, classifications):
    groups = {group["id"]: group["key"] for group in mapping["groups"]}
    items = []
    for entry in mapping["items"]:
        group = groups.get(entry["group_id"], "")
        original_title = entry["display_name"]
        legacy_name = original_title.split(" · ")[-1].split("/")[-1]
        title = catalog_title(entry, group, legacy_name)
        documentation = entry.get("documentation", {})
        research = documentation.get("research", {})
        category, child = classifications[catalog_subcategory(entry, group, legacy_name)]
        card_url = entry.get("card_url")
        detail_url = card_url if isinstance(card_url, str) and CARD_URL.fullmatch(card_url) else None
        use_cases = [concise_text(text.removeprefix("研究建议：")) for text in research.get("research_uses", [])][:2]
        items.append({
            "id": entry["asset_id"], "registry_id": entry["registry_id"], "title": title,
            "aliases": [original_title] if original_title != title else [], "kind": entry["kind"],
            "category_id": category["id"], "subcategory_id": child["id"],
            "role": catalog_role(entry, group, research, legacy_name),
            "summary": catalog_summary(entry, group, research, legacy_name, title), "use_cases": use_cases,
            "usage_note": "使用前核对原资料范围、版本和授权。" if entry["kind"] == "dataset" else "使用前核对权重版本、配置和许可。",
            "source": "catalog", "source_url": first_source(research) or detail_url, "detail_url": detail_url,
            "api_url": f"/api/resource-mapping/{entry['registry_id']}",
            "status": PUBLIC_STATUS.get(entry.get("source_status"), "已登记"),
            "count_label": count_label(documentation), "count_observed_at": documentation.get("quantity", {}).get("as_of"),
            "observed_at": (entry.get("checks") or {}).get("observed_at"),
            "languages": research.get("languages", []), "formats": entry.get("formats", []),
        })
    return items


def feishu_live_cards(snapshot, override, classifications):
    known = {row["id"]: row for row in snapshot["items"]}
    labels = {(parent["label"], child["label"]): (parent, child) for parent, child in classifications.values()}
    items, seen = [], set()
    if not isinstance(override, dict) or not isinstance(override.get("rows"), list):
        raise ValueError("invalid Feishu library response")
    observed_at = override.get("observed_at")
    if not isinstance(observed_at, str) or datetime.fromisoformat(observed_at.replace("Z", "+00:00")).tzinfo is None:
        raise ValueError("missing timezone in Feishu observation")
    for row in override["rows"]:
        if not isinstance(row, dict):
            raise ValueError("invalid Feishu record")
        record_id = row.get("id")
        name = row.get("数据名称")
        if not isinstance(record_id, str) or not FEISHU_RECORD_ID.fullmatch(record_id) or record_id in seen:
            raise ValueError("invalid Feishu record identity")
        seen.add(record_id)
        if not isinstance(name, str) or not name.strip():
            continue
        record = known.get(record_id)
        # A renamed record may represent a replacement. Review the original description before reusing it.
        if record and record["title"] == name.strip():
            item = dict(record)
        else:
            item = {
                "id": record_id, "kind": "dataset", "role": "飞书台账资料", "source": "feishu",
                "category_id": "unconfirmed", "subcategory_id": "directory-only",
                "summary": "请查阅飞书原记录，核对资料内容、获取进展与使用条件。",
                "use_cases": [], "usage_note": "使用条件见原表。", "count_label": None, "detail_url": None,
            }
        item["title"] = name.strip()[:200]
        parent_label, child_label = row.get("研究大类"), row.get("细分类")
        pair = labels.get((parent_label, child_label)) if isinstance(parent_label, str) and isinstance(child_label, str) else None
        if pair:
            item["category_id"], item["subcategory_id"] = pair[0]["id"], pair[1]["id"]
        if "一级标签" in row:
            item["theme_label"] = row["一级标签"] if isinstance(row["一级标签"], str) else ""
        status = row.get("当前进度")
        item["status"] = " ".join(status.split())[:64] if isinstance(status, str) and status.strip() else "待核对"
        item["observed_at"] = observed_at
        item["source_url"] = snapshot["url"] + "&" + urlencode({"record": record_id})
        items.append(item)
    return items


def _resource_timestamp(value):
    if not isinstance(value, str) or not re.match(r"^\d{4}-\d{2}-\d{2}(?:$|[T ])", value):
        return None
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
        if len(value) == 10:
            parsed = parsed.replace(tzinfo=timezone.utc)
        return parsed.timestamp() if parsed.tzinfo is not None else None
    except (ValueError, OverflowError, OSError):
        return None


def recent_library(payload):
    """Project recent card reviews and source observations from the visible catalog."""
    dated = []
    for item in payload["items"]:
        if item.get("kind") not in ROOTS or not item.get("id") or not item.get("title"):
            continue
        latest = None
        for kind, when in (("reviewed", (item.get("card") or {}).get("reviewed_at")), ("observed", item.get("observed_at"))):
            stamp = _resource_timestamp(when)
            if stamp is not None and (latest is None or stamp > latest[0]):
                latest = stamp, kind, when
        if latest is not None:
            stamp, kind, when = latest
            dated.append((stamp, {"id": item["id"], "title": item["title"], "when": when, "date_kind": kind}))
    dated.sort(key=lambda pair: (-pair[0], pair[1]["id"]))
    return {"items": [row for _, row in dated[:2]]}


def _shared_slug_and_tier(kind, location):
    if not isinstance(location, str) or kind not in ROOTS:
        return None, None
    for tier, base in (("hot", "/data/share/"), ("cold", "/data/share_cold/")):
        prefix = base + ROOTS[kind] + "/"
        if location.startswith(prefix):
            slug = location[len(prefix):]
            if re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]{0,127}", slug):
                return slug, tier
    return None, None


def add_shared_assets(payload, snapshot, ledger_status=None):
    """Merge a collector observation without conflating a directory and its releases."""
    if not isinstance(snapshot, dict) or snapshot.get("schema_version") != 1 or not isinstance(snapshot.get("items"), list):
        raise ValueError("Invalid shared library observation")
    observed = snapshot["observed_at"]
    existing = {(i["kind"], i["card"].get("location")): i for i in payload["items"]}
    used_ids = {i["id"] for i in payload["items"] if isinstance(i.get("id"), str)}
    initial_count = len(payload["items"])
    ledger_status = ledger_status if isinstance(ledger_status, dict) and isinstance(ledger_status.get("items"), list) else {}
    receipts = {(r["kind"], r["location"]): r for r in ledger_status.get("items", [])
                if isinstance(r, dict) and isinstance(r.get("kind"), str) and isinstance(r.get("location"), str)}
    for row in snapshot["items"]:
        kind, location, fields = row["kind"], row["location"], row["fields"]
        slug, storage_tier = _shared_slug_and_tier(kind, location)
        if slug is None:
            raise ValueError("Invalid shared location")
        item = existing.get((kind, location))
        if item is None:
            item_id = row["id"]
            if item_id in used_ids:
                candidate = f"{item_id}-{storage_tier}"
                if candidate in used_ids:
                    candidate = f"{item_id}-{hashlib.sha256(location.encode()).hexdigest()[:8]}"
                item_id = candidate
            used_ids.add(item_id)
            item = {"id": item_id, "kind": kind, "title": fields["title"], "source": "shared",
                    "summary": fields["summary"], "role": TITLES[kind], "category_id": "unconfirmed",
                    "subcategory_id": "directory-only", "theme_id": "unconfirmed", "aliases": list(row.get("aliases") or []), "use_cases": [],
                    "status": "已入库" if row["declared"] else "目录已核实", "observed_at": observed,
                    "detail_url": None, "source_url": None, "count_label": fields.get("quantity"),
                    "usage_note": "原件权限与许可见资源说明。", "card": {"schema_version": "1.0", "metadata": {},
                    "location": location, "observed_at": observed, "files": [], "formats": [], "related_ids": [],
                    "preview": {"available": False}, "size": fields.get("quantity"),
                    "evidence": "共享盘已发布的资源说明" if row["declared"] else "已核对共享盘一级目录。"}}
            payload["items"].append(item)
        item["shared_location"] = location
        item["storage_tier"] = storage_tier
        item["card"]["storage_tier"] = storage_tier
        if row.get("owner"):
            item["owner"] = row["owner"]
        if row.get("ledger_requested"):
            receipt = receipts.get((kind, location), {})
            payload_obj = dict(kind=kind, location=location, fields=fields)
            if row.get("aliases"):
                payload_obj["aliases"] = row["aliases"]
            if row.get("owner"):
                payload_obj["owner"] = row["owner"]
            if storage_tier != "hot":
                payload_obj["storage_tier"] = storage_tier
            encoded = json.dumps(payload_obj, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
            digest = hashlib.sha256(encoded.encode()).hexdigest()
            if receipt.get("digest") == digest:
                item["ledger_sync"] = {key: receipt.get(key) for key in
                                       ("state", "version", "record_id", "verified_at", "error")}
            else:
                item["ledger_sync"] = {"state": "requested", "version": fields.get("version"),
                                       "verified_at": None, "record_id": None}
            if (ledger_status or {}).get("worker_error"):
                item["ledger_sync"]["worker_error"] = ledger_status["worker_error"]
            item["card"]["ledger_sync"] = item["ledger_sync"]
            record_id = item['ledger_sync'].get('record_id')
            if item['ledger_sync']['state'] == 'synced' and isinstance(record_id, str) and FEISHU_RECORD_ID.fullmatch(record_id):
                item['ledger_refs'] = sorted(set(item.get('ledger_refs', [])) | {record_id})
        if fields.get("versions"):
            item["versions"] = fields["versions"]
            item["card"]["versions"] = fields["versions"]
        meta = item["card"]["metadata"]
        if row["declared"] or item["source"] == "shared":
            if item["source"] == "shared":
                item["summary"], item["title"] = fields["summary"], fields["title"]
            translations = {"summary": "description", "source": "collection", "version": "version",
                            "license": "license", "usage": "usage", "split": "splits"}
            meta.update({dst: fields[src] for src, dst in translations.items()
                         if fields.get(src) and (item['source'] == 'shared' or not meta.get(dst))})
            if fields.get("quantity") and (item['source'] == 'shared' or not item['card'].get('size')):
                item["count_label"] = item["card"]["size"] = fields["quantity"]
            if fields.get("version") and (item['source'] == 'shared' or not item.get('version')):
                item["version"] = fields["version"]
            if fields.get("task") and not meta.get('tasks'):
                meta["tasks"] = [fields["task"]]
            if fields.get("metric") and not meta.get('metric'):
                meta["metric"] = fields["metric"]
            if row.get("owner") and (item["source"] == "shared" or not meta.get("maintainer")):
                meta["maintainer"] = row["owner"]
    payload["sources"].append({"id": "shared", "label": "共享盘资源入口", "mode": "snapshot",
                               "observed_at": observed, "count": len(payload["items"]) - initial_count,
                               "observed_entry_count": len(snapshot["items"])})
    return payload


PUBLIC_LEDGER_HUMAN_FIELDS = frozenset({
    "数据名称", "模型名称", "Bench 名称",
    "一级标签", "研究大类", "细分类", "分类",
    "当前进度", "申请状态", "状态", "负责人", "维护人", "适用方向", "标签",
})


def apply_ledger_snapshot(payload, ledger_snapshot):
    """Attach whitelisted read-only Feishu human-maintained fields onto explicitly linked cards without overwriting disk facts."""
    if not isinstance(ledger_snapshot, dict) or ledger_snapshot.get("schema") != "sounex.ledger-snapshot.v1":
        return payload
    tables = ledger_snapshot.get("tables")
    if not isinstance(tables, list):
        return payload
    by_record, by_asset, dup_assets = {}, {}, set()
    for table in tables:
        if not isinstance(table, dict) or table.get("status") != "complete":
            continue
        kind, table_id, observed_at = table.get("kind"), table.get("table_id"), table.get("observed_at")
        if kind not in ROOTS or not isinstance(table.get("records"), list):
            continue
        for rec in table["records"]:
            if not isinstance(rec, dict) or not isinstance(rec.get("record_id"), str):
                continue
            entry_info = (table_id, observed_at, rec)
            by_record[(kind, rec["record_id"])] = entry_info
            asset_id = rec.get("asset_id")
            if isinstance(asset_id, str) and asset_id:
                key = (kind, asset_id)
                if key in by_asset:
                    dup_assets.add(key)
                else:
                    by_asset[key] = entry_info
    for key in dup_assets:
        by_asset.pop(key, None)
    for item in payload.get("items", []):
        kind = item.get("kind")
        if kind not in ROOTS:
            continue
        matched = None
        refs = list(item.get("ledger_refs") or [])
        sync_rec = (item.get("ledger_sync") or {}).get("record_id")
        if isinstance(sync_rec, str) and sync_rec not in refs:
            refs.insert(0, sync_rec)
        for ref in refs:
            if (kind, ref) in by_record:
                matched = by_record[(kind, ref)]
                break
        if matched is None:
            shared_loc = item.get("shared_location") or (item.get("card") or {}).get("location") or ""
            slug, _ = _shared_slug_and_tier(kind, shared_loc)
            if slug:
                matched = by_asset.get((kind, f"sounex:{kind}:{slug}"))
        if matched is None:
            continue
        table_id, observed_at, rec = matched
        raw_human = rec.get("human_fields")
        human_fields = ({k: v for k, v in raw_human.items()
                         if k in PUBLIC_LEDGER_HUMAN_FIELDS and isinstance(v, str) and v}
                        if isinstance(raw_human, dict) else {})
        item["ledger_entry"] = {
            "record_id": rec["record_id"],
            "table_id": table_id,
            "observed_at": observed_at,
            "title": rec.get("title"),
            "human_fields": human_fields,
            "field_ownership": {
                "disk_authoritative": ["平台资产ID", "平台入库信息", "location", "version"],
                "feishu_human_authoritative": sorted(human_fields),
            },
        }
        if isinstance(item.get("card"), dict):
            item["card"]["ledger_human_fields"] = human_fields
    return payload


STORAGE_LABELS = {
    "payload_readable": "已找到原件，成员抽样可读", "partial_payload": "已找到部分原件，成员抽样可读",
    "derived_only": "已核实衍生资料", "inventory_only": "已核实清单或说明",
    "download_incomplete": "仅有下载断点，尚无可用原件",
    "directory_only": "仅核实目录", "empty": "已定位空文件或空目录",
    "restricted_located": "已定位受控归档，使用依原授权",
    "access_limited": "读取受限，原件待核实", "source_only": "仅登记来源，尚未取得",
    "application_pending": "已登记申请，四处未核实原件", "held_elsewhere": "原表有取得记录，四处未核实同版原件",
    "unlocated": "本次未定位原件", "identity_unresolved": "候选与登记版本尚未匹配",
}
STORAGE_ROOTS = {
    "share": ("/data/share/",), "share_cold": ("/data/share_cold/",),
    "101": ("/data/datasets/", "/data/models/"), "47": ("/data/datasets/", "/data/models/"),
}


def apply_storage_review(payload, data_root):
    """Join dated member observations after discovery, preserving distinct cards for the same material."""
    path = data_root / "asset-storage-review.json"
    if not path.is_file():
        return
    review = read_document(data_root, path.name)
    for item in payload["items"]:
        row = review["records"].get(item["id"])
        if not row or (row["title"], row["kind"]) != (item["title"], item["kind"]):
            continue
        locations = row["locations"]
        for place in locations:
            value = place["path"]
            parts = PurePosixPath(value).parts
            if (not value.startswith(STORAGE_ROOTS[place["scope"]]) or str(PurePosixPath(value)) != value
                    or any(v.startswith(".") or v.casefold() in {"private", "personal"} for v in parts)
                    or not place["checked_from"] or not set(place["checked_from"]) <= {"101", "47"}):
                raise ValueError("Invalid public storage observation")
        state = row["state"]
        card = item["card"]
        card["storage_review"] = {
            "checked_at": review["checked_at"], "state": state, "label": STORAGE_LABELS[state],
            "note": row["note"], "locations": locations,
        }
        if "member_access" in row:
            card["storage_review"]["member_access"] = row["member_access"]
        shared = next((p["path"] for p in locations if p["scope"] in {"share", "share_cold"}), None)
        # The collector can independently discover a new release after this dated review.
        if not item.get("shared_location"):
            card["location"] = shared
            if shared:
                item["shared_location"] = shared


def _shared_root_key(kind, location):
    """Map a shared hot/cold path or subpath to (tier, kind, slug_casefold) when unambiguous."""
    if not isinstance(location, str) or kind not in ROOTS:
        return None
    for tier, base in (("hot", "/data/share/"), ("cold", "/data/share_cold/")):
        prefix = base + ROOTS[kind] + "/"
        if location.startswith(prefix):
            rest = location[len(prefix):].strip("/")
            if not rest:
                return None
            slug = rest.split("/", 1)[0]
            if re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]{0,127}", slug):
                return (tier, kind, slug.casefold())
    return None


def _merge_card_into(primary, duplicate):
    """Absorb non-destructive metadata and alias IDs from a provably duplicate card."""
    merged_ids = list(primary.get("merged_ids") or [])
    for cid in (duplicate.get("id"), *(duplicate.get("merged_ids") or ())):
        if isinstance(cid, str) and cid and cid != primary.get("id") and cid not in merged_ids:
            merged_ids.append(cid)
    if merged_ids:
        primary["merged_ids"] = merged_ids

    aliases = list(primary.get("aliases") or [])
    for alias in (duplicate.get("title"), *(duplicate.get("aliases") or ())):
        if isinstance(alias, str) and alias and alias != primary.get("title") and alias not in aliases:
            aliases.append(alias)
    primary["aliases"] = aliases

    for key in ("versions", "ledger_sync", "owner", "storage_tier", "ledger_entry", "registry_id", "api_url",
                "detail_url", "source_url", "count_label", "version"):
        if duplicate.get(key) and not primary.get(key):
            primary[key] = duplicate[key]
    if duplicate.get("ledger_refs"):
        primary["ledger_refs"] = sorted(set(primary.get("ledger_refs") or ()) | set(duplicate["ledger_refs"]))
    if not primary.get("shared_location") and duplicate.get("shared_location"):
        primary["shared_location"] = duplicate["shared_location"]
    if duplicate.get("use_cases") and not primary.get("use_cases"):
        primary["use_cases"] = list(duplicate["use_cases"])

    pcard = primary.setdefault("card", {})
    dcard = duplicate.get("card") or {}
    if not pcard.get("location") and dcard.get("location"):
        pcard["location"] = dcard["location"]
    for key in ("versions", "ledger_sync", "storage_tier", "storage_review", "size", "size_detail",
                "files_checked_at", "ledger_human_fields"):
        if dcard.get(key) and not pcard.get(key):
            pcard[key] = dcard[key]
    if dcard.get("files") and not pcard.get("files"):
        pcard["files"] = dcard["files"]
        if dcard.get("files_note"):
            pcard["files_note"] = dcard["files_note"]
    if (dcard.get("preview") or {}).get("available") and not (pcard.get("preview") or {}).get("available"):
        pcard["preview"] = dcard["preview"]
    if dcard.get("formats"):
        pcard["formats"] = sorted(set(pcard.get("formats") or ()) | set(dcard["formats"]))
    pmeta = pcard.setdefault("metadata", {})
    for key, val in (dcard.get("metadata") or {}).items():
        if val and not pmeta.get(key):
            pmeta[key] = val


def find_library_item(payload, identity):
    """Resolve a resource card by primary ID or backward-compatible merged alias ID."""
    items = payload.get("items") or []
    for item in items:
        if item.get("id") == identity:
            return item
    for item in items:
        if identity in (item.get("merged_ids") or ()):
            return item
    return None


def deduplicate_library_cards(payload):
    """Merge provably duplicate multi-source cards while keeping every legacy ID resolvable."""
    items = list(payload.get("items") or [])
    if len(items) < 2:
        return payload

    dropped = set()
    redirect = {}

    def drop_into(primary, dup):
        _merge_card_into(primary, dup)
        dropped.add(dup["id"])
        redirect[dup["id"]] = primary["id"]
        for mid in dup.get("merged_ids") or ():
            redirect[mid] = primary["id"]

    # Pass 1: feishu + inventory sharing exact (kind, casefold title, normalized shared_location)
    feishu_by_exact = {}
    for item in items:
        loc = (item.get("shared_location") or (item.get("card") or {}).get("location") or "").rstrip("/")
        if item.get("source") == "feishu" and loc:
            key = (item.get("kind"), (item.get("title") or "").strip().casefold(), loc)
            feishu_by_exact.setdefault(key, []).append(item)
    for item in items:
        if item["id"] in dropped or item.get("source") != "inventory":
            continue
        loc = (item.get("shared_location") or (item.get("card") or {}).get("location") or "").rstrip("/")
        if not loc:
            continue
        key = (item.get("kind"), (item.get("title") or "").strip().casefold(), loc)
        matches = feishu_by_exact.get(key) or []
        if len(matches) == 1:
            drop_into(matches[0], item)

    # Pass 2: shared collector root card -> unique non-shared card under the SAME (tier, kind, slug)
    by_root = {}
    for item in items:
        if item["id"] in dropped or item.get("source") == "shared":
            continue
        loc = item.get("shared_location") or (item.get("card") or {}).get("location")
        rk = _shared_root_key(item.get("kind"), loc)
        if rk is not None:
            by_root.setdefault(rk, []).append(item)
    for item in items:
        if item["id"] in dropped or item.get("source") != "shared":
            continue
        loc = item.get("shared_location") or (item.get("card") or {}).get("location")
        rk = _shared_root_key(item.get("kind"), loc)
        if rk is None:
            continue
        candidates = by_root.get(rk) or []
        if len(candidates) == 1:
            target = candidates[0]
            if target.get("source") in ("feishu", "inventory") or (
                (target.get("title") or "").strip().casefold() == (item.get("title") or "").strip().casefold()
            ):
                drop_into(target, item)

    # Pass 3: feishu + catalog sharing exact (kind, casefold title) with no conflicting shared roots
    feishu_by_kt = {}
    for item in items:
        if item["id"] not in dropped and item.get("source") == "feishu":
            key = (item.get("kind"), (item.get("title") or "").strip().casefold())
            feishu_by_kt.setdefault(key, []).append(item)
    for item in items:
        if item["id"] in dropped or item.get("source") != "catalog":
            continue
        key = (item.get("kind"), (item.get("title") or "").strip().casefold())
        matches = feishu_by_kt.get(key) or []
        if len(matches) != 1:
            continue
        target = matches[0]
        t_loc = target.get("shared_location") or (target.get("card") or {}).get("location")
        c_loc = item.get("shared_location") or (item.get("card") or {}).get("location")
        if (not t_loc and not c_loc) or (
            t_loc and c_loc and _shared_root_key(item.get("kind"), t_loc) == _shared_root_key(item.get("kind"), c_loc)
        ):
            drop_into(target, item)

    if not dropped:
        return payload

    surviving = [item for item in items if item["id"] not in dropped]
    valid_ids = {item["id"] for item in surviving}
    for item in surviving:
        card = item.get("card")
        if isinstance(card, dict) and isinstance(card.get("related_ids"), list):
            seen, remapped = set(), []
            for rid in card["related_ids"]:
                target_id = redirect.get(rid, rid)
                if target_id != item["id"] and target_id in valid_ids and target_id not in seen:
                    seen.add(target_id)
                    remapped.append(target_id)
            card["related_ids"] = remapped

    payload["items"] = surviving
    if isinstance(payload.get("sources"), list):
        counts = {}
        for item in surviving:
            src = item.get("source")
            if isinstance(src, str):
                counts[src] = counts.get(src, 0) + 1
        for src_entry in payload["sources"]:
            if isinstance(src_entry, dict) and src_entry.get("id") in ("shared", "inventory", "catalog", "feishu"):
                src_entry["count"] = counts.get(src_entry["id"], 0)
    return payload


def query_library(payload, kind="", query="", view=""):
    if kind and kind not in ROOTS or len(query) > 200 or view not in ("", "summary", "recent", "audit"):
        raise ValueError("Invalid library filter")
    terms = query.casefold().split()
    items = [item for item in payload["items"] if (not kind or item["kind"] == kind)
             and all(word in " ".join(str(v) for v in (item["id"], item.get("merged_ids", []), item["title"], item.get("summary", ""),
                     item.get("aliases", []), item.get("use_cases", []), item.get("card", {}).get("metadata", {}).get("tasks", []),
                     item.get("card", {}).get("storage_review", {}).get("label", ""), item.get("card", {}).get("storage_review", {}).get("state", ""))).casefold() for word in terms)]
    if view == "summary":
        return {"counts": {key: sum(i["kind"] == key for i in items) for key in ROOTS}, "sources": payload["sources"],
                "standards": {key: "/docs/intake/" + root + ".md" for key, root in ROOTS.items()}}
    if view == "audit":
        return {'items': [{'id': item['id'], 'title': item['title'], 'kind': item['kind'],
                           **item['card']['quality']} for item in items],
                'note': payload['card_audit']['note']}
    filtered = {**payload, "items": items}
    return recent_library(filtered) if view == "recent" else filtered


def library_payload(data_root, *, ledger_override=None):
    """Build the library projection. Optional Feishu rows override the bundled dated snapshot."""
    data_root = Path(data_root)
    mapping = read_document(data_root, "resource-mapping.json")
    taxonomy = read_document(data_root, "library-taxonomy.json")
    categories = taxonomy["categories"]
    classifications = taxonomy_index(categories)
    catalog = catalog_cards(mapping, classifications)
    snapshot = read_document(data_root, "feishu-library.json")
    ledger_items, ledger_observation, ledger_mode = snapshot["items"], snapshot["observed_at"], "snapshot"
    if ledger_override is not None:
        cached = feishu_live_cards(snapshot, ledger_override, classifications)
        cache_time = datetime.fromisoformat(ledger_override["observed_at"].replace("Z", "+00:00"))
        bundled_time = datetime.fromisoformat(ledger_observation.replace("Z", "+00:00"))
        if cache_time >= bundled_time:
            ledger_items = cached
            ledger_observation, ledger_mode = ledger_override["observed_at"], "live"
    supplement_path = data_root / "library-supplement.json"
    supplement = read_document(data_root, "library-supplement.json").get("items", []) if supplement_path.exists() else []
    if not isinstance(supplement, list):
        raise ValueError("Invalid supplemental inventory")
    identities = {item["id"] for item in catalog + ledger_items}
    for item in supplement:
        if not isinstance(item, dict) or not isinstance(item.get("id"), str) or item["id"] in identities or item.get("source") != "inventory" or item.get("kind") not in ("dataset", "model"):
            raise ValueError("Invalid supplemental resource identity")
        identities.add(item["id"])
    themes = taxonomy.get("themes", [])
    by_label = {theme["label"]: theme["id"] for theme in themes}
    by_subcategory = {child: theme["id"] for theme in themes for child in theme["subcategories"]}
    for item in catalog + ledger_items + supplement:
        if "theme_label" in item:
            item["theme_id"] = by_label.get(item.pop("theme_label"), "unconfirmed")
        else:
            item["theme_id"] = by_subcategory.get(item["subcategory_id"], "unconfirmed")
    theme_order = {theme["id"]: position for position, theme in enumerate(themes)}
    ledger_items.sort(key=lambda item: theme_order.get(item["theme_id"], len(themes)))
    index_path = data_root / 'resource-card-index.json'
    editorial = ledger_items
    if index_path.is_file():
        index = read_document(data_root, index_path.name)
        if index.get('schema_version') != '1.0' or not isinstance(index.get('items'), list):
            raise ValueError('Invalid independent card index')
        editorial, used = [], {i['id'] for i in catalog + supplement}
        for row in index['items']:
            if row.get('publication') not in ('published', 'draft', 'withdrawn'):
                raise ValueError('Explicit card publication state required')
            if row['publication'] != 'published': continue
            item = row['item']
            if item['id'] in used or item['kind'] not in ROOTS or not isinstance(item.get('title'), str):
                raise ValueError('Invalid independent card identity')
            for url in ('source_url', 'reference_url'):
                if item.get(url) and not safe_url(item[url]): raise ValueError('Invalid card source URL')
            refs = row.get('ledger_refs', [])
            if not isinstance(refs, list) or any(not isinstance(v, str) or not FEISHU_RECORD_ID.fullmatch(v) for v in refs):
                raise ValueError('Invalid ledger reference')
            item['ledger_refs'] = refs
            item['theme_id'] = item.get('theme_id') or by_label.get(item.pop('theme_label', ''), 'unconfirmed')
            editorial.append(item); used.add(item['id'])
        editorial.sort(key=lambda item: theme_order.get(item['theme_id'], len(themes)))
    return finalize_cards(apply_card_editorials({
        "schema_version": "1.0",
        "themes": [{"id": theme["id"], "label": theme["label"]} for theme in themes],
        "categories": categories,
        "sources": [
            {"id": "catalog", "label": "服务器资料目录", "url": "/api/summary", "count": len(catalog),
             "observed_at": mapping.get("generated_at"), "mode": "snapshot"},
            {"id": "feishu", "label": "飞书数据与申请台账", "url": snapshot["url"], "count": len(ledger_items),
             "observed_at": ledger_observation, "mode": ledger_mode},
        ] + ([{"id": "inventory", "label": "用户补充资料清单", "count": len(supplement), "observed_at": "2026-11-30", "mode": "snapshot"}] if supplement else []),
        "ledger": {"items": ledger_items, "observed_at": ledger_observation, "mode": ledger_mode},
        "items": enrich_cards(data_root, catalog + editorial + supplement, mapping),
    }, data_root))
