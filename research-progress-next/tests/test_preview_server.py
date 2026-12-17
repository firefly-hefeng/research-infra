"""The review deployment must never accept writes or reuse production state."""
import importlib.util
import json
from pathlib import Path

import pytest

spec = importlib.util.spec_from_file_location('preview_server', Path(__file__).parents[1] / 'deploy/serve-preview.py')
preview = importlib.util.module_from_spec(spec)
spec.loader.exec_module(preview)


def config(tmp_path):
    source = Path(__file__).parents[1] / 'config.demo.json'
    cfg = json.loads(source.read_text())
    cfg['paths'] = {key: str(tmp_path / key) for key in ('members', 'team', 'knowledge', 'state')}
    cfg['notebooks'] = {'capture_state': str(tmp_path / 'capture'), 'tracking_uri': ''}
    cfg['preview'] = {'snapshot_at': '2026-12-03T12:00:00+08:00'}
    path = tmp_path / 'config.preview.json'
    path.write_text(json.dumps(cfg))
    return path, cfg


def test_preview_is_readonly_and_links_stay_in_preview(tmp_path, monkeypatch):
    monkeypatch.delenv('MLFLOW_TRACKING_URI', raising=False)
    path, cfg = config(tmp_path)
    app = preview.preview_app(path, '/previews/review/')
    @app.get('/example')
    def example():
        return {'source': '/progress/#project?id=S20', 'absolute': 'https://rmp.wuwangwo.top/progress/api/test',
                'nested': [{'url': '/progress/api/figure'}], 'quote': '原文 /progress/ 保持原样'}
    client = app.test_client()
    assert '只供查看' in client.get('/').text
    assert client.get('/assets/preview-mode.css').status_code == 200
    assert client.get('/').headers['X-Research-Preview'] == 'read-only'
    for method in ('post', 'put', 'patch', 'delete'):
        result = getattr(client, method)('/api/register', json={'name': '不可写入'},
            headers={'X-Requested-With': 'ResearchWeekly'})
        assert result.status_code == 405 and '只读预览' in result.json['error']
    assert not list((tmp_path / 'members').iterdir())
    data = client.get('/example').json
    assert data['source'] == '/previews/review/#project?id=S20'
    assert data['absolute'] == '/previews/review/api/test'
    assert data['nested'][0]['url'] == '/previews/review/api/figure'
    assert data['quote'] == '原文 /progress/ 保持原样'


def test_streamed_catalogue_json_is_rewritten_without_server_error(tmp_path, monkeypatch):
    monkeypatch.delenv('MLFLOW_TRACKING_URI', raising=False)
    from flask import send_file
    path, _ = config(tmp_path)
    app = preview.preview_app(path, '/previews/review/')
    source = tmp_path / 'catalogue.json'
    source.write_text(json.dumps({'url': '/progress/#research'}))
    @app.get('/catalogue')
    def catalogue():
        return send_file(source)
    response = app.test_client().get('/catalogue')
    assert response.status_code == 200
    assert response.json['url'] == '/previews/review/#research'
    assert 'ETag' not in response.headers


@pytest.mark.parametrize('change', ['outside', 'symlink', 'tilde', 'no_snapshot', 'tracking', 'tracking_env'])
def test_rejects_nonisolated_configuration_before_initialization(tmp_path, change, monkeypatch):
    path, cfg = config(tmp_path)
    if change == 'outside':
        cfg['paths']['state'] = '/data/rmp/research-progress/data/.state'
    elif change == 'symlink':
        (tmp_path / 'escape').symlink_to(tmp_path.parent, target_is_directory=True)
        cfg['paths']['state'] = str(tmp_path / 'escape' / 'production-state')
    elif change == 'no_snapshot':
        del cfg['preview']
    elif change == 'tilde':
        cfg['paths']['state'] = '~/outside-preview'
    elif change == 'tracking_env':
        monkeypatch.setenv('MLFLOW_TRACKING_URI', 'http://127.0.0.1:5050')
    else:
        cfg['notebooks']['tracking_uri'] = 'http://127.0.0.1:5050'
    path.write_text(json.dumps(cfg))
    with pytest.raises(ValueError):
        preview.preview_app(path, '/previews/review/')
    assert not (tmp_path / 'members').exists()
