from collections import Counter, defaultdict
from copy import deepcopy
from datetime import date
from decimal import Decimal
import json
import sqlite3

import pytest

from research_weekly import core, member_drafts as drafts, period_reports, daily_reports, model_api

TODAY = date(2026, 12, 12)


@pytest.fixture
def setup(tmp_path, monkeypatch):
    cfg = {'demo': True, 'timezone': 'Asia/Shanghai', 'members': [{'id': 'alice', 'name': '甲'}, {'id': 'bob', 'name': '乙'}],
           'security': {}, 'roots': {key: tmp_path / key for key in ('state', 'members', 'team', 'knowledge')},
           'summary': {'model': 'server-model', 'api_base': 'http://localhost:9999', 'max_report_bytes': 65536}}
    core.init_dirs(cfg, provision_members=True)
    people = {member['id']: member for member in cfg['members']}
    projects = {('p1', 'alice'): '认知语音研究', ('p2', 'bob'): '他人项目'}
    activity = defaultdict(lambda: defaultdict(Counter))
    activity['alice', TODAY]['p1'].update({'代码': 3})
    evidence = {('alice', TODAY): {'aliceobs': {'project': 'p1', 'revision': 1, 'state': 'finished', 'metrics': {'auc': 0.81}, 'node': '101'}},
                ('bob', TODAY): {'bobobs': {'project': 'p2', 'revision': 1, 'state': 'finished', 'metrics': {'secret_metric': 999}, 'node': '101'}}}
    bindings = [{'root_id': 'root1', 'member_id': 'alice', 'project_id': 'p1', 'basis': 'registered_root', 'mapping_revision': 'a', 'mapping_status': 'confirmed'}]
    collection = [people, projects, activity, evidence, {'alice': Counter(ok=1)}, {'101': '2026-12-12T03:00:00Z'}, {}, bindings, {}]
    monkeypatch.setattr(period_reports, '_collect', lambda *args, **kw: collection)
    monkeypatch.setattr(drafts, '_observation_details', lambda *args, **kw: {('aliceobs', 1): {'dataset': '南京测试集', 'conditions': {'split': 'test'}}})
    return cfg, people['alice'], collection


def response(messages, **kwargs):
    material = json.loads(messages[1]['content'])
    row = next(source for source in material['sources'] if source['type'] == 'observation')
    return {**dict.fromkeys(drafts.FIELDS, []), 'results': [{'text': '认知语音研究的 auc=0.81。', 'source_ids': [row['id']],
                 'quotes': [{'source_id': row['id'], 'text': 'auc=0.81'}]}]}


def test_generate_deduplicates_inputs_preserves_conditions_and_never_writes_submitted_report(setup, monkeypatch):
    cfg, member, collection = setup
    submitted = core.child(cfg['roots']['members'], 'alice', 'reports', '2026-W50.md')
    core.atomic_write(submitted, '本人提交的原文')
    calls = []
    def model(settings, messages, **kwargs):
        calls.append(messages)
        kwargs['record_usage']({'prompt_tokens': 20})
        assert kwargs['purpose'] == 'member_reports'
        return response(messages)
    monkeypatch.setattr(model_api, 'complete_json', model)
    one = drafts.generate(cfg, {}, member, 'daily', '2026-12-12', TODAY)
    collection[5]['101'] = '2026-12-12T04:00:00Z'
    two = drafts.generate(cfg, {}, member, 'daily', '2026-12-12', TODAY)
    assert len(calls) == 1 and one['fingerprint'] == two['fingerprint']
    assert '南京测试集' in one['fields']['results'] and 'test' in one['fields']['results']
    assert one['fields']['blockers'] == one['fields']['next'] == ''
    assert one['generation']['usage'] == [{'prompt_tokens': 20}]
    assert core.read_text(submitted) == '本人提交的原文'
    assert drafts._path(cfg, 'alice', 'daily', '2026-12-12').stat().st_mode & 0o777 == 0o600
    assert not core.child(cfg['roots']['members'], 'alice', 'daily').exists()


def test_invalid_number_retries_then_corrects(setup, monkeypatch):
    cfg, member, _ = setup
    calls = []
    def model(settings, messages, **kwargs):
        calls.append(deepcopy(messages))
        out = response(messages)
        if len(calls) < 3:
            out['results'][0]['text'] = 'auc=0.99。'
        return out
    monkeypatch.setattr(model_api, 'complete_json', model)
    result = drafts.generate(cfg, {}, member, 'daily', '2026-12-12', TODAY)
    assert len(calls) == 3 and result['generation']['status'] == 'generated'
    assert '来源未提供的数字' in calls[1][-1]['content']
    assert '0.99' not in result['fields']['results']


def test_four_failed_attempts_fallback_and_lastgood_are_distinct(setup, monkeypatch):
    cfg, member, _ = setup
    calls = []
    def broken(*args, **kwargs):
        calls.append(1)
        raise TimeoutError('do not expose provider secret')
    monkeypatch.setattr(model_api, 'complete_json', broken)
    failed = drafts.generate(cfg, {}, member, 'daily', '2026-12-12', TODAY)
    assert len(calls) == 4 and failed['generation']['status'] == 'factual_fallback'
    assert 'secret' not in json.dumps(failed)
    monkeypatch.setattr(model_api, 'complete_json', lambda settings, messages, **kwargs: response(messages))
    good = drafts.generate(cfg, {}, member, 'daily', '2026-12-12', TODAY, force=True)
    monkeypatch.setattr(model_api, 'complete_json', broken)
    kept = drafts.generate(cfg, {}, member, 'daily', '2026-12-12', TODAY, force=True)
    assert kept['generation']['status'] == 'last_good' and kept['fields'] == good['fields']
    assert kept['generation']['attempts'] == 4


def test_permission_and_mapping_changes_invalidate_cached_prose(setup, monkeypatch):
    cfg, member, collection = setup
    monkeypatch.setattr(model_api, 'complete_json', lambda settings, messages, **kwargs: response(messages))
    saved = drafts.generate(cfg, {}, member, 'daily', '2026-12-12', TODAY)
    collection[7][0]['mapping_revision'] = 'b'
    assert drafts.read_current(cfg, {}, member, 'daily', '2026-12-12', TODAY)['fingerprint'] == saved['fingerprint']
    collection[7][0]['mapping_status'] = 'pending'
    current = drafts.read_current(cfg, {}, member, 'daily', '2026-12-12', TODAY)
    assert current['fingerprint'] != saved['fingerprint'] and current['generation']['status'] == 'not_generated'
    collection[1].pop(('p1', 'alice'))
    revoked = drafts.read_current(cfg, {}, member, 'daily', '2026-12-12', TODAY)
    assert revoked['fields'] is None and not revoked['sources']
    collection[0].pop('alice')
    with pytest.raises(PermissionError):
        drafts.read_current(cfg, {}, member, 'daily', '2026-12-12', TODAY)


def test_revocation_during_model_call_does_not_publish_old_facts(setup, monkeypatch):
    cfg, member, collection = setup
    def model(settings, messages, **kwargs):
        collection[1].pop(('p1', 'alice'))
        return response(messages)
    monkeypatch.setattr(model_api, 'complete_json', model)
    result = drafts.generate(cfg, {}, member, 'daily', '2026-12-12', TODAY)
    assert result['fields'] is None and result['generation']['status'] == 'no_evidence'
    assert not result['sources']


def test_member_scope_and_readonly_cards_never_call_model(setup, monkeypatch):
    cfg, member, _ = setup
    monkeypatch.setattr(model_api, 'complete_json', lambda *args, **kwargs: pytest.fail('card reads must not invoke model'))
    material = drafts._bundle(cfg, {}, member, 'weekly', '2026-W50', TODAY)
    text = json.dumps(material, ensure_ascii=False)
    assert 'bobobs' not in text and 'secret_metric' not in text and '他人项目' not in text
    cards = drafts.member_cards(cfg, {}, '2026-W50', TODAY, member_id='alice')
    assert [row['id'] for row in cards['members']] == ['alice']
    assert cards['members'][0]['mapping']['confirmed'] == 1
    assert not core.child(cfg['roots']['state'], 'automatic-reports', 'drafts').exists()


def test_blocks_foreign_source_and_invented_plan(setup):
    cfg, member, _ = setup
    material = drafts._bundle(cfg, {}, member, 'daily', '2026-12-12', TODAY)
    source = material['sources'][0]
    out = {key: [] for key in drafts.FIELDS}
    out['next'] = [{'text': '继续测试', 'source_ids': [source['id']], 'quotes': [{'source_id': source['id'], 'text': 'auc=0.81'}]}]
    with pytest.raises(drafts.DraftValidationError, match='明确记录'):
        drafts._validate(out, material)
    out['next'] = []
    out['results'] = [{'text': '其他结果', 'source_ids': ['observation:bobobs:v1'], 'quotes': []}]
    with pytest.raises(drafts.DraftValidationError, match='本成员'):
        drafts._validate(out, material)


def test_daily_window_and_weekly_only_include_submitted_notes(setup):
    cfg, member, collection = setup
    day = '2026-12-11'
    fields = {'done': '比较同一划分的模型', 'results': 'AUC 为 0.79', 'blockers': '评测队列尚未返回', 'next': '核对独立测试集'}
    original, _ = daily_reports.daily_paths(cfg, member, day)
    core.atomic_write(original, daily_reports.markdown(member['name'], day, fields))
    # An unsubmitted sibling file must never become evidence.
    core.atomic_write(core.child(cfg['roots']['members'], 'alice', 'private-draft.md'), 'PRIVATE_UNSUBMITTED')
    weekly = drafts._bundle(cfg, {}, member, 'weekly', '2026-W50', TODAY)
    daily = drafts._bundle(cfg, {}, member, 'daily', '2026-12-12', TODAY)
    assert any(row['type'] == 'submitted_daily' for row in weekly['sources'])
    assert not any(row['type'] == 'submitted_daily' for row in daily['sources'])
    assert 'PRIVATE_UNSUBMITTED' not in json.dumps(weekly)
    assert weekly['first'] == '2026-12-07' and weekly['last'] == '2026-12-12'
    with pytest.raises(ValueError, match='尚未开始'):
        drafts._bundle(cfg, {}, member, 'daily', '2026-12-13', TODAY)


def test_manual_notebook_notes_scoped_by_member_project_and_shanghai_day(setup):
    cfg, member, collection = setup
    path = core.child(cfg['roots']['state'], 'experiment-notebooks.sqlite3')
    with sqlite3.connect(path) as db:
        db.execute('CREATE TABLE entries(project,member,id,created_at,content)')
        db.executemany('INSERT INTO entries VALUES(?,?,?,?,?)', [
            ('p1', 'alice', 'good', '2026-12-11T16:05:00+00:00', json.dumps({'title': '对照', 'result': 'loss=0.25', 'next_step': '复查标签'})),
            ('p1', 'alice', 'old', '2026-12-11T15:59:00+00:00', json.dumps({'result': 'OLD'})),
            ('p2', 'alice', 'unauthorized', '2026-12-12T09:00:00+08:00', json.dumps({'result': 'NO_PROJECT'})),
            ('p1', 'bob', 'foreign', '2026-12-12T09:00:00+08:00', json.dumps({'result': 'OTHER_MEMBER'}))])
    material = drafts._bundle(cfg, {}, member, 'daily', '2026-12-12', TODAY)
    text = json.dumps(material)
    assert 'loss=0.25' in text
    assert all(value not in text for value in ('OLD', 'NO_PROJECT', 'OTHER_MEMBER'))
    assert any(row['allowed_fields'] == ['next'] for row in material['sources'])


def test_batch_isolates_failures(setup, monkeypatch):
    cfg, member, collection = setup
    def generate(cfg, snapshots, member, *args, **kwargs):
        if member['id'] == 'alice':
            raise RuntimeError('private detail')
        return {'generation': {'status': 'generated', 'attempts': 1}}
    monkeypatch.setattr(drafts, 'generate', generate)
    result = drafts.batch(cfg, {}, 'daily', '2026-12-12', TODAY)
    assert result['counts'] == {'failed': 1, 'generated': 1}
    assert 'private detail' not in json.dumps(result)


def test_remote_permission_is_explicit_and_override_is_scoped(setup, monkeypatch):
    cfg, member, _ = setup
    cfg['summary']['allow_remote_progress'] = True
    assert drafts._settings(cfg).get('allow_remote_member_reports') is not True
    cfg['member_reports'] = {'model': 'deepseek-chat', 'allow_remote_member_reports': True}
    assert drafts._settings(cfg)['allow_remote_member_reports'] is True
    assert cfg['summary']['model'] == 'server-model'


def test_actual_observation_enrichment_rechecks_revoked_revision_and_member(tmp_path):
    from research_weekly.experiment_observations import _schema, _database
    cfg = {'roots': {'state': tmp_path}, 'notebooks': {}}
    path = _database(cfg)
    with sqlite3.connect(path) as db:
        _schema(db)
        db.execute("INSERT INTO roots(id,member,active) VALUES('r','alice',1)")
        db.execute("INSERT INTO observations(id,root,version,data) VALUES('id','r',1,?)", (json.dumps({'dataset': 'heldout'}),))
    assert drafts._observation_details(cfg, [('id', 1)], 'alice')[('id', 1)]['dataset'] == 'heldout'
    assert drafts._observation_details(cfg, [('id', 1)], 'bob')[('id', 1)] is None
    with sqlite3.connect(path) as db:
        db.execute("INSERT INTO withdrawn_observations(id,version) VALUES('id',1)")
    assert drafts._observation_details(cfg, [('id', 1)], 'alice')[('id', 1)] is None


def test_fallback_retry_after_cooldown(setup, monkeypatch):
    cfg, member, _ = setup
    calls = []
    def broken(*args, **kwargs):
        calls.append(1)
        raise TimeoutError()
    monkeypatch.setattr(model_api, 'complete_json', broken)
    first = drafts.generate(cfg, {}, member, 'daily', '2026-12-12', TODAY)
    drafts.generate(cfg, {}, member, 'daily', '2026-12-12', TODAY)
    assert len(calls) == 4
    first['generation']['generated_at'] = '2026-01-01T00:00:00+08:00'
    core.write_json(drafts._path(cfg, 'alice', 'daily', '2026-12-12'), first)
    monkeypatch.setattr(model_api, 'complete_json', lambda settings, messages, **kwargs: response(messages))
    assert drafts.generate(cfg, {}, member, 'daily', '2026-12-12', TODAY)['generation']['status'] == 'generated'


def test_metric_values_cannot_be_swapped_between_names():
    with pytest.raises(drafts.DraftValidationError, match='名称与数值'):
        drafts._validate_metric_pairs('auc=0.2，loss=0.8', [{'metrics': {'auc': 0.8, 'loss': 0.2}}])
    with pytest.raises(drafts.DraftValidationError):
        drafts._validate_metric_pairs('准确率为 0.8', [{'metrics': {'auc': 0.8}}])
    drafts._validate_metric_pairs('AUC 为 0.8，loss=0.2', [{'metrics': {'auc': 0.8, 'loss': 0.2}}])


def test_manual_report_metric_statement_is_valid_evidence():
    drafts._validate_metric_pairs('AUC 为 0.79', [{'type': 'submitted_daily', 'text': 'AUC 为 0.79'}])


def test_live_dated_evidence_is_member_scoped_and_withdrawal_invalidates_cache(setup, monkeypatch):
    from research_weekly import draft_evidence
    cfg, member, _ = setup
    extra = [{'id': 'dated:1', 'member_id': 'alice', 'project_id': 'p1', 'type': 'dated_note', 'date': '2026-12-12',
              'text': '在独立队列复核全部模型输出。', 'allowed_fields': ['done'], 'href': '/evidence'},
             {'id': 'foreign', 'member_id': 'bob', 'project_id': 'p1', 'type': 'dated_note', 'date': '2026-12-12',
              'text': 'FOREIGN', 'allowed_fields': ['done'], 'href': '/evidence'}]
    monkeypatch.setattr(draft_evidence, 'sources', lambda *args: (extra, {}))
    first = drafts._bundle(cfg, {}, member, 'daily', '2026-12-12', TODAY)
    assert any(row['id'] == 'dated:1' for row in first['sources'])
    assert 'FOREIGN' not in json.dumps(first)
    extra.clear()
    second = drafts._bundle(cfg, {}, member, 'daily', '2026-12-12', TODAY)
    assert first['fingerprint'] != second['fingerprint']


def test_real_metric_names_dates_and_standard_numeric_formats():
    assert drafts._numbers('2026-12-12') == {Decimal(2026), Decimal(12)}
    assert drafts._numbers('delta=-12，count=365.0，loss=1.2e-3') == {Decimal(-12), Decimal(365), Decimal('0.0012')}
    text = '2026-12-12，native=79，audiomcq_native=366，assigned=237，audiomcq_assigned=365.0，loss=0.8123456789。'
    source = {'id': 'real', 'type': 'archived_run', 'text': text, 'allowed_fields': ['results'],
              'metrics': {'native': 79, 'audiomcq_native': 366, 'assigned': 237,
                          'audiomcq_assigned': 365.0, 'loss': 0.8123456789}}
    claim = {'text': '12月12日，audiomcq_native=366，native=79，audiomcq_assigned=365，assigned=237，loss=0.8123456789。',
             'source_ids': ['real'], 'quotes': [{'source_id': 'real', 'text': text}]}
    output = {**dict.fromkeys(drafts.FIELDS, []), 'results': [claim]}
    assert drafts._validate(output, {'sources': [source]})['results'][0]['text'] == claim['text']


def test_observation_resource_telemetry_does_not_enter_report_sources(setup):
    cfg, member, collection = setup
    metrics = collection[3]['alice', TODAY]['aliceobs']['metrics']
    metrics.update({'system/disk_usage': 950, 'cpu_utilization_percentage': 99,
                    'memory_usage_megabytes': 8000, 'gpu_0_memory_usage': 7000,
                    'system/network_receive_megabytes': 3500, 'train_loss': 0.123456789})
    material = drafts._bundle(cfg, {}, member, 'daily', '2026-12-12', TODAY)
    source = next(row for row in material['sources'] if row['type'] == 'observation')
    assert source['metrics'] == {'auc': 0.81, 'train_loss': 0.123456789}
    assert 'disk_usage' not in source['text'] and '0.123456789' in source['text']


def test_archived_run_can_cite_own_project_metadata_without_borrowing_other_numbers():
    source = {'id': 'run:one', 'type': 'archived_run', 'project_id': 'H-060',
              'text': '2026-12-12 · evoaudio-20261013 · MLflow 完成；assigned=84.0。',
              'allowed_fields': ['results'], 'metrics': {'assigned': 84.0}}
    unreferenced = {**source, 'id': 'run:other', 'project_id': 'H-999'}
    claim = {'text': 'H-060 项目的 assigned=84.0。', 'source_ids': ['run:one'],
             'quotes': [{'source_id': 'run:one', 'text': 'assigned=84.0'}]}
    output = {**dict.fromkeys(drafts.FIELDS, []), 'results': [claim]}
    material = {'sources': [source, unreferenced]}
    assert drafts._validate(output, material)['results'][0]['text'] == claim['text']
    for text in ('H-999 项目的 assigned=84.0。', 'H-060 项目的 assigned=0.99。'):
        claim['text'] = text
        with pytest.raises(drafts.DraftValidationError, match='来源未提供的数字'):
            drafts._validate(output, material)
    claim['text'] = 'H-060 项目的 assigned=60。'
    with pytest.raises(drafts.DraftValidationError, match='名称与数值'):
        drafts._validate(output, material)


def test_canonical_card_hides_old_project_but_keeps_its_manual_notes(setup, monkeypatch):
    from research_weekly import project_mapping
    cfg, member, collection = setup
    collection[1]['H-032', 'alice'] = '旧入口'
    monkeypatch.setattr(project_mapping, 'public_view', lambda cfg: {'aliases': {'H-032': 'p1'}})
    monkeypatch.setattr(project_mapping, 'canonical_project', lambda cfg, pid: 'p1' if pid == 'H-032' else pid)
    path = core.child(cfg['roots']['state'], 'experiment-notebooks.sqlite3')
    with sqlite3.connect(path) as db:
        db.execute('CREATE TABLE entries(project,member,id,created_at,content)')
        db.execute('INSERT INTO entries VALUES(?,?,?,?,?)',
                   ('H-032', 'alice', 'historical', '2026-12-12T09:00:00+08:00', json.dumps({'result': '历史结果 loss=0.25'})))
    material = drafts._bundle(cfg, {}, member, 'daily', '2026-12-12', TODAY)
    assert [row['id'] for row in material['projects']] == ['p1']
    note = next(row for row in material['sources'] if row['id'] == 'note:historical:result')
    assert note['project_id'] == 'p1' and 'loss=0.25' in note['text']
