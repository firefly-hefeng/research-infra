from datetime import date, datetime
import json
import sqlite3

from research_weekly import draft_evidence, period_reports, run_archive, project_mapping
from research_weekly.experiment_observations import _database
from test_system import env
from test_project_context_mlflow import publication


def test_structured_notes_and_runs_preserve_provenance_and_conditions(env, monkeypatch):
    cfg, _, _ = env
    uid, pid = 'alice', 'project'
    projects = {(pid, uid): '语音研究', ('other', 'bob'): '他人项目'}
    bindings = [{'member_id': uid, 'project_id': pid, 'node': '101', 'path': '/data/users/alice/project'},
                {'member_id': 'bob', 'project_id': 'other', 'node': '101', 'path': '/data/users/bob/project'}]
    body = '# 2026-12-12\n## 结果\n已在独立测试划分完成评估，准确率为0.81。\n## 下周计划\n在相同划分上继续复核误判样本与标签。\n'
    seen = []
    def documents(root, *args):
        seen.append(root)
        yield 'reports/2026-12-12.md', body
    monkeypatch.setattr(draft_evidence, '_documents', documents)
    def page(cfg, project, offset, limit, **kwargs):
        assert project == pid and kwargs['member'] == uid
        stamp = int(datetime(2026, 12, 12, 9, tzinfo=period_reports.ZONE).timestamp() * 1000)
        return {'mlflow_archive_status': 'ok', 'total': 1, 'mlflow_runs': [
            {'run_id': 'a' * 32, 'member_id': uid, 'status': 'FINISHED', 'end_time': stamp,
             'start_time': stamp - 1000, 'metrics': {'system/disk_usage': 9900, 'cpu_usage': 99,
                                                   'memory_usage': 8800, 'auc': 0.8123456789},
             'dataset': '独立队列', 'split': 'test', 'notebook_url': '/published/run'}]}
    monkeypatch.setattr(run_archive, 'page', page)
    rows, coverage = draft_evidence.sources(cfg, uid, 'weekly', date(2026, 12, 7), date(2026, 12, 12),
                                           period_reports.ZONE, projects, bindings, {pid})
    assert seen == ['/data/users/alice/project']
    notes = [row for row in rows if row['type'] == 'dated_note']
    assert len(notes) == 2 and notes[0]['provenance']['document'] == 'reports/2026-12-12.md'
    assert any(row['allowed_fields'] == ['next'] for row in notes)
    run = next(row for row in rows if row['type'] == 'archived_run')
    assert '0.8123456789' in run['text'] and 'test' in run['conditions'] and '独立队列' in run['conditions']
    assert run['metrics'] == {'auc': 0.8123456789} and 'disk_usage' not in run['text']
    assert all('](' not in row['text'] for row in rows)
    lines, _ = draft_evidence.collect(cfg, uid, 'weekly', date(2026, 12, 7), date(2026, 12, 12),
                                     period_reports.ZONE, projects, bindings, {pid})
    assert '[Run ' in lines['results'][-1]
    assert '0.8123456789' in lines['results'][-1] and 'disk_usage' not in lines['results'][-1]


def test_document_dates_sections_and_proposed_work_do_not_become_results():
    body = '# 2026-12-12\n## 结果\n计划明天完成所有模型训练和结果对比。\n已对独立测试集完成复核，AUC为0.81。\n## 下周计划\n准备在下周完成独立测试集的全部复核。\n# 2026-12-11\n## 结果\n昨日的结果不属于本次日报的统计范围。\n'
    rows = list(draft_evidence._note_rows(body, 'notes.md', date(2026, 12, 12), date(2026, 12, 12), 'daily'))
    assert len(rows) == 1 and rows[0][1] == 'results' and 'AUC' in rows[0][3]


def test_archived_runs_filter_member_and_period_and_follow_current_root_mapping(publication, monkeypatch):
    cfg, _, _, publish = publication
    old = publish('root-project', 101, end_time=20_101)
    current = publish('P1', 102, end_time=30_102)
    assert not run_archive.page(cfg, 'P1', 0, 12, member='bob')['mlflow_runs']
    assert not run_archive.page(cfg, 'P1', 0, 12, member='alice', before=30_102)['mlflow_runs']
    assert run_archive.page(cfg, 'P1', 0, 12, member='alice', since=30_102)['total'] == 1
    monkeypatch.setattr(project_mapping, 'root_projects', lambda cfg, db: {'source': ('P1', 'alice')})
    mapped = run_archive.page(cfg, 'P1', 0, 12, member='alice', before=30_102)
    assert [row['run_id'] for row in mapped['mlflow_runs']] == [old]
    with sqlite3.connect(_database(cfg)) as db:
        db.execute("UPDATE roots SET active=0 WHERE id='source'")
    assert not run_archive.page(cfg, 'P1', 0, 12, member='alice', before=30_102)['mlflow_runs']
