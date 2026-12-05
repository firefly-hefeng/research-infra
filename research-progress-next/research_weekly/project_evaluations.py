"""Validate project-level measurements against one raw workbook edition.

Private state/project-evaluations.json is a reviewed display index, not a source
of experimental results. Exact quotations and metric-number associations are
checked here; declaring the same protocol still requires scientific review.
"""
import argparse
from copy import deepcopy
from decimal import Decimal, InvalidOperation
from hashlib import sha256
import json
import math
from pathlib import Path
import re
from urllib.parse import urlsplit

from .core import child, read_text, write_json
from .project_card_edition import _candidates, _reading_facts, _validate_claim_text, _validate_quantitative_claims

FILENAME = 'project-evaluations.json'
_NUMBER = r'(?<![A-Za-z0-9_.])[+\-−]?\d+(?:\.\d+)?(?:[eE][+\-]?\d+)?(?:%|‰)?(?![\d.])'
_TOKEN = re.compile(_NUMBER)
_METRICS = (
    (r'(?<!平衡)准确率|(?<!balanced )\baccuracy\b|\bacc\b', ('accuracy', '准确率', 'acc')),
    (r'平衡准确率|balanced accuracy|\bBA\b', ('ba', '平衡准确率', 'balanced accuracy')),
    (r'损失(?:值)?|\bloss\b', ('loss', '损失', '损失值')),
    (r'(?<![A-Za-z])(?:AUROC|AUC)(?![A-Za-z])', ('auc', 'auroc')),
    (r'(?<![A-Za-z])MAE(?![A-Za-z])|平均绝对(?:误差|偏差)', ('mae', '平均绝对误差', '平均绝对偏差')),
    (r'(?<![A-Za-z])RMSE(?![A-Za-z])|均方根误差', ('rmse', '均方根误差')),
    (r'敏感度|敏感性|sensitivity|召回率?|recall', ('敏感度', '敏感性', 'sensitivity', '召回率', 'recall')),
    (r'特异度|特异性|specificity', ('特异度', '特异性', 'specificity')),
    (r'(?:macro[ -]?F1|宏[ -]?F1)', ('macro-f1', 'macro f1', 'macrof1', '宏f1')),
    (r'(?<![A-Za-z0-9_-])F1(?![A-Za-z0-9])', ('f1',)),
    (r'\b(?:GS2|A_GS2)\b|grounded stage[ -]?2 accuracy', ('gs2', 'a_gs2', 'grounded stage-2 accuracy')),
    (r'(?<![A-Za-z])CER(?![A-Za-z])|字错误率', ('cer', '字错误率')),
    (r'\bSpearman\b|秩相关(?:系数)?', ('spearman', '秩相关', '秩相关系数')),
    (r'\bPearson\b', ('pearson',)),
    (r'打断召回(?:率)?|INT\s*召回(?:率)?', ('打断召回率',)),
    (r'不限时正确(?:率|数)', ('不限时正确数',)),
    (r'四维(?:等权)?均分', ('四维等权均分',)),
)


def _text(value, label, *, empty=False, limit=3000):
    if not isinstance(value, str) or len(value) > limit or (not empty and not value.strip()):
        raise ValueError(f'{label}：须为有效文本')
    return value.strip()


def _number(value, label):
    try:
        valid = not isinstance(value, bool) and isinstance(value, (int, float)) and math.isfinite(value)
    except OverflowError:
        valid = False
    if not valid:
        raise ValueError(f'{label}：须为有限数值，缺失值不能写为零')
    return value


def _decimal(token):
    try:
        return Decimal(token.rstrip('%‰').replace('−', '-'))
    except InvalidOperation:
        raise ValueError('source_value：不是有效数值') from None


def _pattern(metric):
    normalized = metric.casefold().strip()
    return next((pattern for pattern, names in _METRICS if normalized in names), re.escape(metric))


def _supports_metric(metric, token, quote):
    """Require a nearby metric label, not just a matching digit elsewhere.

This intentionally does not infer a new metric from a count or convert ratios
into percentages. A source may contain several arms under one metric label;
scientific review remains responsible for the arm names and protocol claim.
"""
    wanted = _decimal(token)
    for number in _TOKEN.finditer(quote):
        if _decimal(number.group()) != wanted or number.group().endswith('%') != token.endswith('%'):
            continue
        if number.group().endswith('‰') != token.endswith('‰'):
            continue
        if metric == '不限时正确数' and not re.match(r'/\d+', quote[number.end():]):
            continue  # Only the numerator of the explicitly stated correct/total count.
        before = quote[max(0, number.start() - 100):number.start()]
        candidates = list(re.finditer(_pattern(metric), before, re.I))
        if not candidates:
            continue
        tail = before[candidates[-1].end():]
        if re.search(r'[。\n]|文件|权重|参数量|样本量|目录|条录音|人受试', tail):
            continue
        # Another metric between the claimed label and the number changes its
        # meaning. For example, AUC .79; MAE 3.6 cannot substantiate AUC 3.6.
        if any(re.search(pattern, tail, re.I) for pattern, _ in _METRICS):
            continue
        return True
    return False


def _evidence(items, facts, label):
    if not isinstance(items, list) or not 1 <= len(items) <= 20:
        raise ValueError(f'{label}：须引用 1 至 20 条事实')
    clean, seen = [], set()
    for item in items:
        if not isinstance(item, dict) or set(item) != {'fact_id', 'quote'}:
            raise ValueError(f'{label}：事实依据格式无效')
        identity, quote = item['fact_id'], item['quote']
        if (not isinstance(identity, str) or identity not in facts or identity in seen
                or not isinstance(quote, str) or len(quote.strip()) < 4 or quote not in facts[identity]):
            raise ValueError(f'{label}：引文不在本项目原始事实中或重复')
        seen.add(identity)
        clean.append(dict(fact_id=identity, quote=quote))
    return clean


def _key_data(item, facts, status):
    if not isinstance(item, dict) or set(item) != {'text', 'evidence'}:
        raise ValueError('evaluation.key_data：须包含 text 和 evidence')
    text = _text(item['text'], 'evaluation.key_data.text', limit=220)
    # The introduction summarizes model performance. Missing performance cannot
    # be filled with migration checks, model dimensions or storage quantities.
    if status != 'evaluated' and _TOKEN.search(text):
        raise ValueError('evaluation.key_data：未登记效果时只能说明缺测，不能以工程数量代替训练或评测指标')
    if re.search(r'\d[\d.]*\s*(?:KiB|MiB|GiB|TiB|KB|MB|GB|TB)\b', text, re.I):
        raise ValueError('evaluation.key_data：空间占用应放在项目资源，不属于训练与评测数据')
    evidence = _evidence(item['evidence'], facts, 'evaluation.key_data.evidence')
    quotes = [entry['quote'] for entry in evidence]
    _validate_claim_text(text, quotes, 'evaluation.key_data', max_numbers=8)
    _validate_quantitative_claims(text, quotes, 'evaluation.key_data')
    return dict(text=text, evidence=evidence)


def _group(item, facts):
    keys = {'id', 'title', 'metric', 'unit', 'higher_is_better', 'scope', 'dataset', 'split',
            'protocol', 'comparison', 'values', 'evidence'}
    if not isinstance(item, dict) or set(item) != keys:
        raise ValueError('group：评估组字段不完整或含未知字段')
    clean = {key: _text(item[key], f'group.{key}', empty=key == 'unit') for key in
             ('id', 'title', 'metric', 'unit', 'scope', 'dataset', 'split', 'protocol')}
    if type(item['higher_is_better']) is not bool:
        raise ValueError('group.higher_is_better：须为布尔值')
    if item['comparison'] not in {'single_result', 'same_protocol'}:
        raise ValueError('group.comparison：未知比较方式')
    clean.update(higher_is_better=item['higher_is_better'], comparison=item['comparison'])
    clean['evidence'] = _evidence(item['evidence'], facts, 'group.evidence')
    quotes = [entry['quote'] for entry in clean['evidence']]
    values = item['values']
    if not isinstance(values, list) or not 1 <= len(values) <= 20:
        raise ValueError('group.values：须包含 1 至 20 个数值')
    clean['values'], names = [], set()
    for row in values:
        if not isinstance(row, dict) or set(row) - {'name', 'value', 'role', 'approximate', 'source_value'}:
            raise ValueError('group.values：数值字段无效，不可将外部参考作为内部基线')
        name = _text(row.get('name'), 'value.name', limit=200)
        value = _number(row.get('value'), 'value.value')
        if name in names or row.get('role') not in {'project', 'baseline'} or type(row.get('approximate')) is not bool:
            raise ValueError('group.values：名称重复、角色无效或缺少 approximate')
        names.add(name)
        source = row.get('source_value')
        if source is not None:
            if (not isinstance(source, str) or not re.fullmatch(_NUMBER, source)
                    or _decimal(source) != Decimal(str(value))):
                raise ValueError('source_value：须保留原始数值，不得换算或舍入')
            tokens = [source]
        else:
            tokens = list(dict.fromkeys(match.group() for quote in quotes for match in _TOKEN.finditer(quote)
                                        if _decimal(match.group()) == Decimal(str(value))))
        if clean['unit'] == '%':
            tokens = [token for token in tokens if token.endswith('%')]
        elif clean['unit'] == '‰':
            tokens = [token for token in tokens if token.endswith('‰')]
        else:
            tokens = [token for token in tokens if not token.endswith(('%', '‰'))]
        if not any(_supports_metric(clean['metric'], token, quote) for token in tokens for quote in quotes):
            raise ValueError(f"{clean['metric']} / {name}：数值与指标名称不在所引事实中匹配")
        entry = dict(name=name, value=value, role=row['role'], approximate=row['approximate'])
        if source is not None:
            entry['source_value'] = source
        clean['values'].append(entry)
    roles = {entry['role'] for entry in clean['values']}
    if item['comparison'] == 'same_protocol' and (len(values) < 2 or roles != {'project', 'baseline'}):
        raise ValueError('same_protocol：须有明确协议及项目与基线双方数值')
    if item['comparison'] == 'single_result' and (len(values) != 1 or roles != {'project'}):
        raise ValueError('single_result：只能包含一项项目结果')
    return clean


def _https(value, label):
    value = _text(value, label, limit=2048)
    parts = urlsplit(value)
    if (parts.scheme != 'https' or not parts.hostname or parts.username or parts.password
            or re.search(r'[\s\x00-\x1f]', value)):
        raise ValueError(f'{label}：公开参考链接须为无凭据的 HTTPS 地址')
    return value


def _reference(item):
    required = {'id', 'title', 'method', 'dataset', 'split', 'metric', 'value', 'unit', 'protocol',
                'url', 'published', 'verified_at', 'note', 'comparability'}
    optional = {'project_ids', 'allow_internal_ranking', 'reference_role', 'source_locator',
                'source_quote', 'additional_metrics', 'published_baseline', 'paper_url', 'source_title'}
    if not isinstance(item, dict) or not required <= item.keys() or set(item) - required - optional:
        raise ValueError('reference：公开参考字段不完整或含未知字段')
    if item['comparability'] != 'context_only' or item.get('allow_internal_ranking', False) is not False:
        raise ValueError('reference：公开参考只能作为 context_only，不得参与内部排名')
    result = deepcopy(item)
    for key in required - {'value', 'comparability'}:
        result[key] = _text(item[key], f'reference.{key}', empty=key == 'unit')
    result['url'] = _https(item['url'], 'reference.url')
    result['value'] = _number(item['value'], 'reference.value')
    for key in ('published', 'verified_at'):
        if not re.fullmatch(r'\d{4}(?:-\d{2})?(?:-\d{2})?', result[key]):
            raise ValueError(f'reference.{key}：日期格式无效')
    if 'paper_url' in item:
        result['paper_url'] = _https(item['paper_url'], 'reference.paper_url')
    for key in optional - {'paper_url', 'project_ids', 'additional_metrics', 'published_baseline', 'allow_internal_ranking'}:
        if key in item:
            result[key] = _text(item[key], f'reference.{key}')
    if 'project_ids' in item and (not isinstance(item['project_ids'], list)
            or not all(isinstance(pid, str) and pid for pid in item['project_ids'])):
        raise ValueError('reference.project_ids：格式无效')
    if 'additional_metrics' in item:
        rows = item['additional_metrics']
        if not isinstance(rows, list) or len(rows) > 20:
            raise ValueError('reference.additional_metrics：格式无效')
        for row in rows:
            if not isinstance(row, dict) or set(row) != {'metric', 'value', 'unit'}:
                raise ValueError('reference.additional_metrics：字段无效')
            _text(row['metric'], 'reference.metric')
            _text(row['unit'], 'reference.unit', empty=True)
            _number(row['value'], 'reference.value')
    if 'published_baseline' in item:
        baseline = item['published_baseline']
        if not isinstance(baseline, dict) or set(baseline) != {'method', 'metric', 'value', 'unit', 'same_paper_protocol'}:
            raise ValueError('reference.published_baseline：格式无效')
        for key in ('method', 'metric', 'unit'):
            _text(baseline[key], f'reference.baseline.{key}', empty=key == 'unit')
        _number(baseline['value'], 'reference.baseline.value')
        if type(baseline['same_paper_protocol']) is not bool:
            raise ValueError('reference.published_baseline：协议标记无效')
    result['allow_internal_ranking'] = False
    return result


def _overview_context(group):
    """Match declared conditions exactly; do not infer that model aliases match.

    The reviewed metadata identifies the evaluation. This cannot prove the actual
    test membership or scientific comparability, which still needs source review.
    One overview must describe one project solution, not a collection of its best
    arms. Baseline availability can differ between metrics without changing that
    project solution.
    """
    solutions = [value['name'] for value in group['values'] if value['role'] == 'project']
    if len(solutions) != 1:
        return None
    return tuple(group[key] for key in ('dataset', 'split', 'protocol')) + (solutions[0],)


def _overview_ids(value, groups):
    label = 'evaluation.overview_group_ids'
    by_id = {group['id']: group for group in groups}
    if (not isinstance(value, list) or not 1 <= len(value) <= 4
            or any(not isinstance(ident, str) or ident not in by_id for ident in value)
            or len(set(value)) != len(value)):
        raise ValueError(f'{label}：须选择 1 至 4 个已存在且不重复的评估组')
    selected = [by_id[ident] for ident in value]
    contexts = {_overview_context(group) for group in selected}
    if None in contexts or len(contexts) != 1:
        raise ValueError(f'{label}：只能选择同一数据集、划分、协议和单一项目方案的指标')
    if len({_pattern(group['metric']).casefold() for group in selected}) != len(selected):
        raise ValueError(f'{label}：同一指标不能重复选入概览')
    return list(value)


def _overview_selection(evaluation):
    """Derive display-only selection, never rank scores or guess the latest run."""
    groups = evaluation['groups']
    if 'overview_group_ids' in evaluation:
        return list(evaluation['overview_group_ids']), '以下为本项目选定的一组代表性评测。'
    if not groups or evaluation['status'] != 'evaluated':
        return [], '尚无可核对的项目评测指标，待补充评测数据与测试条件。'
    contexts = {_overview_context(group) for group in groups}
    if None in contexts or len(contexts) != 1:
        return [], '多组评测按任务分别报告，完整指标见结果与图表。'
    selected, metrics = [], set()
    for group in groups:
        metric = _pattern(group['metric']).casefold()
        if metric not in metrics:
            selected.append(group['id'])
            metrics.add(metric)
        if len(selected) == 4:
            break
    note = ('当前只登记了这一组评测中的一个指标；完整条件见“结果与图表”。' if len(selected) == 1
            else '以下指标来自同一组评测，适用范围与测试条件见下方。')
    return selected, note


def validate_snapshot(snapshot, payload):
    """Return a clean snapshot or reject the entire workbook-bound publication."""
    required = {'schema_version', 'workbook_revision', 'projects'}
    if (not isinstance(snapshot, dict) or not required <= snapshot.keys()
            or set(snapshot) - required - {'updated_at', 'note'}
            or type(snapshot['schema_version']) is not int or snapshot['schema_version'] != 1):
        raise ValueError('evaluation：未知快照格式')
    if (not isinstance(payload, dict) or not isinstance(payload.get('revision'), str)
            or not payload['revision'] or snapshot['workbook_revision'] != payload['revision']):
        raise ValueError('evaluation：快照与工作簿版本不一致')
    source_projects = payload.get('projects')
    if not isinstance(source_projects, list) or not isinstance(snapshot['projects'], dict):
        raise ValueError('evaluation：项目列表无效')
    projects = {p['id']: p for p in source_projects if isinstance(p, dict) and isinstance(p.get('id'), str)}
    if len(projects) != len(source_projects) or set(snapshot['projects']) - set(projects):
        raise ValueError('evaluation：项目编号未知或重复')
    clean = {key: deepcopy(value) for key, value in snapshot.items() if key != 'projects'}
    clean['projects'] = {}
    for pid, evaluation in snapshot['projects'].items():
        required_fields = {'schema_version', 'status', 'summary', 'groups', 'references'}
        if (not isinstance(evaluation, dict)
                or not required_fields <= evaluation.keys()
                or set(evaluation) - required_fields - {'key_data', 'overview_group_ids'}
                or type(evaluation['schema_version']) is not int or evaluation['schema_version'] != 1
                or evaluation['status'] not in {'evaluated', 'engineering_only', 'not_reported'}):
            raise ValueError(f'evaluation.{pid}：评估结构或状态无效')
        overview, results = _candidates(projects[pid])
        facts = _reading_facts(projects[pid], overview, results)
        groups, refs = evaluation['groups'], evaluation['references']
        if not isinstance(groups, list) or len(groups) > 30 or not isinstance(refs, list) or len(refs) > 20:
            raise ValueError(f'evaluation.{pid}：评估组或参考数量无效')
        entry = dict(schema_version=1, status=evaluation['status'], summary=_text(evaluation['summary'], 'evaluation.summary'),
                     groups=[_group(group, facts) for group in groups], references=[_reference(ref) for ref in refs])
        if 'key_data' in evaluation:
            entry['key_data'] = _key_data(evaluation['key_data'], facts, entry['status'])
        if len({group['id'] for group in entry['groups']}) != len(groups) or len({ref['id'] for ref in entry['references']}) != len(refs):
            raise ValueError('evaluation：评估组或公开参考编号重复')
        if (entry['status'] == 'evaluated' and not groups) or (entry['status'] == 'not_reported' and groups):
            raise ValueError('evaluation：状态与实测结果不一致')
        if 'overview_group_ids' in evaluation:
            if entry['status'] != 'evaluated':
                raise ValueError('evaluation.overview_group_ids：尚无效果评测时不能指定概览指标')
            entry['overview_group_ids'] = _overview_ids(evaluation['overview_group_ids'], entry['groups'])
        quotes = [item['quote'] for group in entry['groups'] for item in group['evidence']]
        _validate_quantitative_claims(entry['summary'], quotes, 'evaluation.summary')
        clean['projects'][pid] = entry
    return clean


def _load(path):
    def unique(pairs):
        result = {}
        for key, value in pairs:
            if key in result:
                raise ValueError('JSON 包含重复字段')
            result[key] = value
        return result
    return json.loads(read_text(path, 8 * 1024 * 1024), object_pairs_hook=unique)


def _rebind_evaluation(evaluation, facts):
    """Only relocate exact quotations inside this project's current source facts."""
    rebound = deepcopy(evaluation)
    if not isinstance(rebound, dict) or not isinstance(rebound.get('groups'), list):
        raise ValueError('evaluation：评估结构无效')
    containers = list(rebound['groups'])
    if 'key_data' in rebound:
        containers.append(rebound['key_data'])
    for container in containers:
        if not isinstance(container, dict) or not isinstance(container.get('evidence'), list):
            raise ValueError('evaluation：事实依据格式无效')
        seen = set()
        for item in container['evidence']:
            if not isinstance(item, dict) or set(item) != {'fact_id', 'quote'}:
                raise ValueError('evaluation：事实依据格式无效')
            identity, quote = item['fact_id'], item['quote']
            if (not isinstance(identity, str) or identity in seen
                    or not isinstance(quote, str) or len(quote.strip()) < 4):
                raise ValueError('evaluation：引文格式无效或重复')
            seen.add(identity)
            if identity in facts and quote in facts[identity]:
                continue
            matches = [key for key, fact in facts.items() if quote in fact]
            if len(matches) != 1:
                raise ValueError('evaluation：旧引文在当前项目中缺失或无法唯一定位')
            item['fact_id'] = matches[0]
    return rebound


def _revalidate_changed_workbook(snapshot, payload):
    """Read-only migration, with full metric validation separately per project.

    Changing the revision is permitted only for this temporary validation copy.
    Stored reviewed values, units, conditions and quotations are never rewritten.
    """
    if (not isinstance(snapshot, dict) or not isinstance(snapshot.get('projects'), dict)
            or not isinstance(payload, dict) or not isinstance(payload.get('revision'), str)
            or not payload['revision']):
        raise ValueError('evaluation：快照或工作簿格式无效')
    # Validate the original envelope instead of treating a revision mismatch as
    # permission to ignore schema/unknown-field errors. Individual entries are
    # validated below so a stale project's quotation cannot erase every chart.
    validate_snapshot({**snapshot, 'projects': {}},
                      {**payload, 'revision': snapshot.get('workbook_revision')})
    projects = {project['id']: project for project in payload['projects']}
    if set(snapshot['projects']) - set(projects):
        raise ValueError('evaluation：项目编号未知')
    clean = {key: deepcopy(value) for key, value in snapshot.items() if key != 'projects'}
    clean.update(workbook_revision=payload['revision'], projects={})
    for pid, evaluation in snapshot['projects'].items():
        overview, results = _candidates(projects[pid])
        facts = _reading_facts(projects[pid], overview, results)
        try:
            rebound = _rebind_evaluation(evaluation, facts)
            single = {key: deepcopy(value) for key, value in clean.items() if key != 'projects'}
            single['projects'] = {pid: rebound}
            entry = validate_snapshot(single, payload)['projects'][pid]
        except (ValueError, KeyError, TypeError, OverflowError):
            entry = dict(schema_version=1, status='not_reported',
                         summary='该项目的既有评估未通过当前资料复核，暂不展示旧指标与图表。',
                         groups=[], references=[], source_revalidated=False)
        else:
            entry['source_revalidated'] = True
        entry['source_workbook_revision'] = snapshot['workbook_revision']
        clean['projects'][pid] = entry
    return clean


def _training_groups(project, facts):
    """Expose verified source measurements without inventing comparisons or units.

    The inventory reader verifies source files and project attribution. Here the
    normal evaluation validator additionally binds each exact value to this
    project's quoted fact. Each measurement remains its own result: sharing a
    metric name does not make two datasets, checkpoints or splits comparable.
    """
    groups, seen = [], set()
    for index, item in enumerate(project.get('training_evidence', [])):
        identity = f'training_evidence:{index}'
        quote = facts.get(identity)
        if not isinstance(item, dict) or not quote:
            continue
        measurements = item.get('measurements')
        if not isinstance(measurements, list):
            continue
        for measurement in measurements:
            if not isinstance(measurement, dict):
                continue
            metric = measurement.get('metric')
            # Counts, storage and migration errors cannot turn a project into an
            # evaluated model merely because a source contains a numeric scalar.
            if not isinstance(metric, str) or not any(
                    metric.casefold().strip() in names for _, names in _METRICS):
                continue
            try:
                fields = {key: _text(measurement.get(key), f'training.{key}', empty=key == 'unit')
                          for key in ('metric', 'unit', 'dataset', 'split', 'protocol', 'model', 'scope')}
                value = _number(measurement.get('value'), 'training.value')
                higher = measurement.get('higher_is_better')
                if type(higher) is not bool:
                    raise ValueError('training.higher_is_better：须为布尔值')
                # Canonical identity includes all declared conditions and the
                # measured value. Identical copies do not create duplicate bars.
                signature = json.dumps({**fields, 'value': value, 'higher_is_better': higher},
                                       sort_keys=True, ensure_ascii=False, allow_nan=False)
                if signature in seen:
                    continue
                token = str(value) + ('%' if fields['unit'] == '%' else '‰' if fields['unit'] == '‰' else '')
                group = dict(id='training-' + sha256(signature.encode()).hexdigest()[:20],
                             title=f"{fields['dataset']} · {fields['metric']}",
                             metric=fields['metric'], unit=fields['unit'], higher_is_better=higher,
                             scope=fields['scope'], dataset=fields['dataset'], split=fields['split'],
                             protocol=fields['protocol'], comparison='single_result',
                             values=[dict(name=fields['model'], value=value, role='project',
                                          approximate=False, source_value=token)],
                             evidence=[dict(fact_id=identity, quote=quote)])
                clean = _group(group, facts)
            except (ValueError, TypeError, OverflowError):
                continue
            seen.add(signature)
            groups.append(clean)
            if len(groups) == 30:
                return groups
    return groups


def attach_generated_key_data(project, raw_facts):
    """Use the server Agent's short metric summary after applying its prose edition.

    This runs against facts from the unedited workbook, not reordered excerpts or
    generated prose. A broken optional summary never hides validated chart data.
    """
    evaluation = project.get('evaluation')
    article = project.get('article')
    item = article.get('key_data') if isinstance(article, dict) else None
    if (not isinstance(evaluation, dict) or evaluation.get('status') != 'evaluated'
            or not evaluation.get('groups') or not isinstance(item, dict)):
        return project
    try:
        clean = _key_data(item, raw_facts, 'evaluated')
    except (ValueError, TypeError, KeyError, OverflowError):
        return project
    result = {**project, 'evaluation': deepcopy(evaluation)}
    result['evaluation']['key_data'] = clean
    result['evaluation']['summary'] = clean['text']
    return result


def attach_evaluations(cfg, payload):
    """Attach before prose editions so fact IDs retain their raw workbook meaning."""
    result = deepcopy(payload)
    message = '尚未登记可核对的项目级评估，待补充数据集、测试条件与实测指标。'
    try:
        snapshot = _load(child(cfg['roots']['state'], FILENAME))
        if isinstance(snapshot, dict) and snapshot.get('workbook_revision') != payload.get('revision'):
            data = _revalidate_changed_workbook(snapshot, payload)
        else:
            data = validate_snapshot(snapshot, payload)
    except FileNotFoundError:
        data = {'projects': {}}
    except (OSError, ValueError, KeyError, TypeError, OverflowError):
        data = {'projects': {}}
        message = '项目评估快照未通过核对，暂不展示其中的数值；请核对工作簿版本和原始依据。'
    for project in result['projects']:
        project['evaluation'] = deepcopy(data['projects'].get(project['id'], dict(
            schema_version=1, status='not_reported', summary=message, groups=[], references=[])))
        overview, results = _candidates(project)
        facts = _reading_facts(project, overview, results)
        training = _training_groups(project, facts)
        if training:
            evaluation = project['evaluation']
            existing_ids = {group['id'] for group in evaluation['groups']}
            additions = [group for group in training if group['id'] not in existing_ids]
            evaluation['groups'] = (evaluation['groups'] + additions)[:30]
            if evaluation['status'] != 'evaluated':
                # This is a section label only. The scientific summary is written
                # by the server Agent and injected by attach_generated_key_data.
                evaluation['summary'] = '训练与评测记录'
                evaluation.pop('key_data', None)
                evaluation.pop('overview_group_ids', None)
            evaluation['status'] = 'evaluated'
            evaluation['source_measurements'] = True
        # Derived API fields are deliberately not persisted as editorial input.
        # In particular, an empty automatic selection is not an explicit choice.
        evaluation = project['evaluation']
        evaluation['overview_group_ids'], evaluation['overview_selection_note'] = _overview_selection(evaluation)
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--cards', required=True, help='原始工作簿生成的项目卡 JSON，不经过正文 edition')
    parser.add_argument('--input', required=True, help='待核对的项目评估快照')
    parser.add_argument('--output', required=True, help='私有 state/project-evaluations.json')
    args = parser.parse_args()
    try:
        result = validate_snapshot(_load(Path(args.input)), _load(Path(args.cards)))
        write_json(Path(args.output), result)
    except (OSError, ValueError, KeyError, TypeError, OverflowError) as exc:
        parser.error(str(exc))
    print(json.dumps({'status': 'published', 'workbook_revision': result['workbook_revision'],
                      'projects': len(result['projects'])}, ensure_ascii=False))


if __name__ == '__main__':
    main()
