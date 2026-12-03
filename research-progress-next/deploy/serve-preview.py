"""Run an isolated, read-only progress preview from a copied configuration and data."""
import argparse
import html
import json
from pathlib import Path
import re
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from flask import Response, jsonify, request
from research_weekly.app import create_app
from research_weekly.mlflow_reader import tracking_uri


def preview_app(config_path, prefix):
    config_path = Path(config_path).resolve()
    root = config_path.parent
    if not re.fullmatch(r"/previews/[a-z0-9-]+/", prefix):
        raise ValueError("预览路径须为 /previews/<名称>/")
    cfg = json.loads(config_path.read_text())
    # Reject a production configuration before create_app can initialise directories.
    if not cfg.get("preview", {}).get("snapshot_at"):
        raise ValueError("预览配置须注明 preview.snapshot_at")
    paths = list(cfg.get("paths", {}).values())
    paths.append(cfg.get("notebooks", {}).get("capture_state", ""))
    for value in paths:
        path = Path(value).expanduser()
        path = path if path.is_absolute() else root / path
        if not value or not path.resolve().is_relative_to(root) or path.resolve() == root:
            raise ValueError("预览的数据目录必须是预览部署目录内的独立副本")
    if tracking_uri(cfg):
        raise ValueError("预览使用归档实验快照，不连接正式 MLflow")
    app = create_app(config_path)

    def readonly():
        if request.method not in {"GET", "HEAD", "OPTIONS"}:
            return jsonify(error="这是只读预览，修改和上传请等待评审后再使用正式版本。"), 405
    app.before_request_funcs.setdefault(None, []).insert(0, readonly)

    @app.get('/assets/preview-mode.css')
    def preview_style():
        return Response(".preview-notice{margin:0 0 1.4rem;padding:.7rem 1rem;"
                        "background:#f0f5f8;border-left:3px solid #73978f;color:#344e61;"
                        "font-size:.86rem;line-height:1.7;overflow-wrap:anywhere}", mimetype="text/css")

    def local_links(value):
        if isinstance(value, str):
            for old in ("/progress/", "https://rmp.wuwangwo.top/progress/"):
                if value.startswith(old):
                    return prefix + value[len(old):]
            return value
        if isinstance(value, list):
            return [local_links(item) for item in value]
        if isinstance(value, dict):
            return {key: local_links(item) for key, item in value.items()}
        return value

    @app.after_request
    def preview_response(response):
        response.headers['X-Research-Preview'] = 'read-only'
        if response.is_json and response.status_code not in (204, 304):
            # Catalogue/project JSON is returned through send_file as a stream.
            response.direct_passthrough = False
            response.set_data(json.dumps(local_links(response.get_json()), ensure_ascii=False))
            response.headers.pop('ETag', None)
        elif response.mimetype == 'text/html' and request.path == '/':
            response.direct_passthrough = False
            content = response.get_data(as_text=True)
            date = html.escape(str(cfg['preview']['snapshot_at']))
            content = content.replace('</head>', '<link rel="stylesheet" href="assets/preview-mode.css"></head>')
            content = content.replace('<main id="main-content" tabindex="-1">',
                '<main id="main-content" tabindex="-1"><p class="preview-notice" role="status">'
                '项目摘要预览 · 数据快照 ' + date + ' · 此处只供查看，内容不会写入正式平台。</p>')
            response.set_data(content)
        return response
    return app


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--config', required=True)
    parser.add_argument('--prefix', required=True)
    parser.add_argument('--port', type=int, default=18867)
    args = parser.parse_args()
    from waitress import serve
    serve(preview_app(args.config, args.prefix), host='127.0.0.1', port=args.port, threads=4)
