"""Name-only registration; directories are generated, never chosen by clients."""
import json
import re
import unicodedata
import uuid
from .core import ID, atomic_write, child, locked, now, read_text


_ZERO_WIDTH_RE = re.compile(r'[\u200b-\u200f\u202a-\u202e\u2060\ufeff]')
_CJK_SPACE_RE = re.compile(r'(?<=[\u4e00-\u9fff])\s+(?=[\u4e00-\u9fff])')
_MEMBER_SPLIT_RE = re.compile(r'[、，,;；\n]+')
_CJK_SLASH_SPLIT_RE = re.compile(r'(?<=[\u4e00-\u9fff])\s*/\s*(?=[\u4e00-\u9fff])')
_CJK_WITH_LATIN_PAREN_RE = re.compile(
    r'^([\u4e00-\u9fff][\u4e00-\u9fff\s·._-]{0,30}?)\s*\(\s*([a-z][a-z0-9 ._/-]{0,40})\s*\)$'
)
_LATIN_WITH_CJK_PAREN_RE = re.compile(
    r'^([a-z][a-z0-9 ._/-]{0,40})\s*\(\s*([\u4e00-\u9fff][\u4e00-\u9fff\s·._-]{0,30}?)\s*\)$'
)
_CJK_WITH_LATIN_SEP_RE = re.compile(
    r'^([\u4e00-\u9fff][\u4e00-\u9fff\s·._-]{0,30}?)\s*[/|]\s*([a-z][a-z0-9 ._-]{0,40})$'
)
_LATIN_WITH_CJK_SEP_RE = re.compile(
    r'^([a-z][a-z0-9 ._-]{0,40})\s*[/|]\s*([\u4e00-\u9fff][\u4e00-\u9fff\s·._-]{0,30}?)$'
)


class NameExists(ValueError):
    pass


def clean_name(value):
    if not isinstance(value, str) or any(unicodedata.category(c).startswith('C') for c in value):
        raise ValueError('请填写姓名，不包含控制字符')
    value = ' '.join(unicodedata.normalize('NFKC', value).split())
    if not value or len(value) > 80:
        raise ValueError('姓名须为 1–80 个字符；重名时请附加组别等区分信息')
    return value


def name_key(value):
    return clean_name(value).casefold()


def split_member_names(values):
    """Split raw Feishu member tags or delimited strings into clean non-empty names."""
    if values is None:
        return []
    items = [values] if isinstance(values, str) else list(values)
    result = []
    seen = set()
    for item in items:
        if not isinstance(item, str):
            continue
        cleaned = _ZERO_WIDTH_RE.sub('', item)
        for chunk in _MEMBER_SPLIT_RE.split(cleaned):
            for part in _CJK_SLASH_SPLIT_RE.split(chunk):
                text = ' '.join(part.split())
                if text and text not in seen:
                    seen.add(text)
                    result.append(text)
    return result


def member_name_keys(value):
    """Return normalized match keys for a member name, tolerating English aliases in parentheses.

    Chinese disambiguators such as '张三（语音组）' are preserved verbatim so distinct
    same-name members never collide.
    """
    if not isinstance(value, str):
        return set()
    cleaned = _ZERO_WIDTH_RE.sub('', value)
    if any(unicodedata.category(c).startswith('C') and not c.isspace() for c in cleaned):
        return set()
    normalized = ' '.join(unicodedata.normalize('NFKC', cleaned).split()).casefold()
    if not normalized or len(normalized) > 80:
        return set()
    compact = _CJK_SPACE_RE.sub('', normalized)
    keys = {normalized, compact}
    for text in (normalized, compact):
        for pattern, group in (
            (_CJK_WITH_LATIN_PAREN_RE, 1),
            (_LATIN_WITH_CJK_PAREN_RE, 2),
            (_CJK_WITH_LATIN_SEP_RE, 1),
            (_LATIN_WITH_CJK_SEP_RE, 2),
        ):
            match = pattern.fullmatch(text)
            if match:
                base = match.group(group).strip()
                if base:
                    keys.add(base)
                    keys.add(_CJK_SPACE_RE.sub('', base))
    return keys


def names_match(first, second):
    """Match a registered roster name against a Feishu/inventory member label."""
    return bool(member_name_keys(first) & member_name_keys(second))


def resolve_member_id(raw_name, roster):
    """Resolve a Feishu member label to a unique roster member ID, or None."""
    if not isinstance(raw_name, str):
        return None
    try:
        exact_key = name_key(raw_name)
    except ValueError:
        exact_key = None
    if exact_key is not None:
        for uid, person_name in roster.items():
            if name_key(person_name) == exact_key:
                return uid
    matches = [uid for uid, person_name in roster.items() if names_match(person_name, raw_name)]
    return matches[0] if len(matches) == 1 else None


def registered_members(cfg):
    """Read the latest roster for both long-running HTTP and CLI summaries."""
    result = [dict(m) for m in cfg['members']]
    path = child(cfg['roots']['state'], 'members.json')
    if not path.exists():
        return result
    doc = json.loads(read_text(path, 1_000_000))
    if not isinstance(doc, dict) or doc.get('version') != 1 or not isinstance(doc.get('members'), list):
        raise ValueError('成员登记文件无效，请联系维护人员')
    ids = {m['id'] for m in result}
    names = {name_key(m['name']) for m in result}
    for m in doc['members']:
        if (not isinstance(m, dict) or set(m) != {'id', 'name', 'created_at'}
                or not isinstance(m['id'], str) or not ID.fullmatch(m['id'])
                or not isinstance(m['created_at'], str)):
            raise ValueError('成员登记记录无效，请联系维护人员')
        key = name_key(m['name'])
        if m['id'] in ids or key in names:
            raise ValueError('成员登记存在重复，请联系维护人员')
        ids.add(m['id']); names.add(key)
        result.append({'id': m['id'], 'name': m['name']})
    return result


def register(cfg, value):
    name = clean_name(value)
    with locked(cfg):
        members = registered_members(cfg)
        if any(name_key(m['name']) == name_key(name) for m in members):
            raise NameExists('该姓名已登记。若确为你的登记，请在成员列表选择；若是同名同学，请增加组别等区分信息后登记。')
        if len(members) >= 1000:
            raise ValueError('成员数量已达上限，请联系维护人员')
        path = child(cfg['roots']['state'], 'members.json')
        doc = json.loads(read_text(path, 1_000_000)) if path.exists() else {'version': 1, 'members': []}
        uid = 'm_' + uuid.uuid4().hex[:20]
        directory = child(cfg['roots']['members'], uid)
        # An unexpected pre-existing path is never claimed, even if empty.
        directory.mkdir(mode=0o700)
        doc['members'].append({'id': uid, 'name': name, 'created_at': now(cfg).isoformat()})
        atomic_write(path, json.dumps(doc, ensure_ascii=False, indent=2) + '\n')
        return {'id': uid, 'name': name}
