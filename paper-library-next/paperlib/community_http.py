"""Member-facing collaboration routes, separate from library administration."""
import hashlib
import http.client
import json
import os
import re
import tempfile
import zipfile
from pathlib import Path
from urllib.parse import parse_qs, unquote, urlsplit

from .community import CORE, Community
from .discovery_radar import DiscoveryRadar
from . import literature_digest
from . import screening as screening_mod
from .lens_reader import LensReader, find_frontier_item
from .library import now
from .screening import ScreeningAgent


MAX_UPLOAD = 64 * 1024 * 1024
MAX_ZIP_UPLOAD = 128 * 1024 * 1024
MAX_ZIP_FILES = 100
MAX_ZIP_UNCOMPRESSED = 512 * 1024 * 1024


def _legacy_lens_answers(markdown):
    """Present saved report sections to tabs that still render question/answer pairs."""
    parts = re.split(r'(?m)^##[ \t]+([^\r\n]+)\r?$', markdown)
    if len(parts) == 1:
        return [{'question': '论文精读报告', 'answer': markdown}]
    answers = []
    preamble = parts[0].strip()
    for title, body in zip(parts[1::2], parts[2::2]):
        # The legacy renderer adds its own section number.
        title = re.sub(r'^\d+[.．、][ \t]+', '', title.strip())
        answer = body.strip()
        if preamble and not answers:
            answer = preamble + '\n\n' + answer
        answers.append({'question': title, 'answer': answer})
    return answers


def member_for(handler):
    # Only the development launcher enables its single, named local member.
    # A browser-provided name, subject or identity header is never authoritative.
    port = os.environ.get('PAPER_MEMBER_AUTH_PORT', '').strip()
    origin = urlsplit(os.environ.get('PAPER_PUBLIC_ORIGIN', ''))
    demo_host_ok = not origin.hostname or origin.hostname in ('127.0.0.1', 'localhost', '::1')
    if (os.environ.get('PAPER_LOCAL_DEMO') == '1'
            and not port and demo_host_ok
            and handler.server.server_address[0] in ('127.0.0.1', '::1')
            and handler.client_address[0] in ('127.0.0.1', '::1')):
        return 'local:developer', '本地开发成员'
    cookie = handler.headers.get('Cookie')
    if not port or not cookie:
        return '', ''
    headers = {'Cookie': cookie}
    if origin.netloc:
        headers['Host'] = origin.netloc
    conn = http.client.HTTPConnection('127.0.0.1', int(port), timeout=3)
    try:
        conn.request('GET', '/internal/mcp/member', headers=headers)
        result = conn.getresponse()
        subject = result.getheader('X-RMP-Subject', '')
        if result.status == 204 and re.fullmatch(r'[0-9a-f]{64}', subject):
            raw_name = result.getheader('X-RMP-Member-Name') or result.getheader('X-RMP-Name') or ''
            decoded = re.sub(r'[\x00-\x1f]', '', unquote(raw_name)).strip()
            names = json.loads(os.environ.get('PAPER_MEMBER_NAMES', '{}'))
            return subject, str(decoded or names.get(subject) or '团队成员')[:80]
    except (OSError, http.client.HTTPException, ValueError):
        pass
    finally:
        conn.close()
    return '', ''


def _commit_pdf_temp(library, temporary, ident, filename, *, restricted=False, uploader_name=''):
    relative = 'library/uploads/' + ident + '.pdf'
    with library.lock(), library.db() as db:
        if db.execute('SELECT 1 FROM papers WHERE id=?', (ident,)).fetchone():
            return ident, False
        dest = library.safe(relative)
        dest.parent.mkdir(parents=True, exist_ok=True)
        os.replace(temporary, dest)
        stamp = now()
        title = Path(filename).stem
        authors = []
        try:
            from pypdf import PdfReader
            meta = PdfReader(str(dest)).metadata
            if meta:
                title = str(meta.title or title).strip()[:600] or title
                authors = [str(meta.author).strip()[:600]] if meta.author else []
        except (ImportError, OSError, ValueError, TypeError):
            pass
        except Exception:
            # Encrypted or unusual PDFs may provide no readable metadata.
            pass
        provenance_label = f'成员上传的 PDF（{uploader_name}）' if uploader_name else '成员上传的 PDF（题录待核对）'
        record = {'title': title, 'authors': authors, 'tags': [], 'category': '',
                  'review_state': 'bibliography_only',
                  'fulltext_policy': 'restricted' if restricted else 'public',
                  'provenance': [{'label': provenance_label, 'sha256': ident}]}
        db.execute('INSERT INTO papers(id,filename,source,status,created,updated) VALUES(?,?,?,?,?,?)',
                   (ident, filename, relative, 'bibliography', stamp, stamp))
        db.execute('INSERT INTO bibliographic_imports(paper_id,collection_id,metadata,manifest_sha256,imported_at) VALUES(?,?,?,?,?)',
                   (ident, 'member-upload', json.dumps(record, ensure_ascii=False), ident, stamp))
    return ident, True


def store_upload(library, stream, length, filename, *, restricted=False, uploader_name=''):
    if not 0 < length <= MAX_UPLOAD:
        raise ValueError('单份 PDF 须在 64 MiB 以内')
    if (not filename.lower().endswith('.pdf') or len(filename) > 250 or
            re.search(r'[/\\\x00-\x1f]', filename)):
        raise ValueError('请选择名称有效的 PDF 文件')
    fd, tmp = tempfile.mkstemp(suffix='.part', dir=library.safe('.paperlib'))
    temporary = Path(tmp)
    digest = hashlib.sha256()
    try:
        with os.fdopen(fd, 'wb') as out:
            remaining = length
            while remaining:
                chunk = stream.read(min(remaining, 65536))
                if not chunk:
                    raise ValueError('PDF 上传中断，请重试')
                if remaining == length and not chunk.startswith(b'%PDF-'):
                    raise ValueError('文件内容不是 PDF')
                out.write(chunk)
                digest.update(chunk)
                remaining -= len(chunk)
        ident = digest.hexdigest()
        return _commit_pdf_temp(library, temporary, ident, filename,
                                restricted=restricted, uploader_name=uploader_name)
    finally:
        temporary.unlink(missing_ok=True)


def store_zip_upload(library, stream, length, filename, *, restricted=False, uploader_name=''):
    if not 0 < length <= MAX_ZIP_UPLOAD:
        raise ValueError('ZIP 压缩包须在 128 MiB 以内')
    if (not filename.lower().endswith('.zip') or len(filename) > 250 or
            re.search(r'[/\\\x00-\x1f]', filename)):
        raise ValueError('请选择名称有效的 ZIP 文件')
    work_dir = library.safe('.paperlib')
    fd, tmp_zip_path = tempfile.mkstemp(suffix='.zip.part', dir=work_dir)
    zip_temp = Path(tmp_zip_path)
    results = []
    skipped = []
    try:
        with os.fdopen(fd, 'wb') as out:
            remaining = length
            while remaining:
                chunk = stream.read(min(remaining, 65536))
                if not chunk:
                    raise ValueError('ZIP 上传中断，请重试')
                out.write(chunk)
                remaining -= len(chunk)
        try:
            zf = zipfile.ZipFile(zip_temp, 'r')
        except (zipfile.BadZipFile, OSError):
            raise ValueError('上传的文件不是有效的 ZIP 压缩包') from None

        total_uncompressed = 0
        pdf_count = 0
        with zf:
            for info in zf.infolist():
                if info.is_dir():
                    continue
                normalized_path = info.filename.replace('\\', '/')
                if normalized_path.startswith('__MACOSX/') or '/__MACOSX/' in normalized_path:
                    continue
                base = Path(normalized_path).name
                if not base or base.startswith('._') or base == '.DS_Store':
                    continue
                # Reject symlinks inside archives cleanly.
                if ((info.external_attr >> 16) & 0o170000) == 0o120000:
                    skipped.append({'filename': normalized_path, 'reason': '跳过符号链接'})
                    continue
                if not base.lower().endswith('.pdf'):
                    skipped.append({'filename': normalized_path, 'reason': '非 PDF 文件已跳过'})
                    continue
                if len(base) > 250 or re.search(r'[/\\\x00-\x1f]', base):
                    skipped.append({'filename': normalized_path, 'reason': '文件名包含非法字符或过长'})
                    continue
                pdf_count += 1
                if pdf_count > MAX_ZIP_FILES:
                    raise ValueError(f'单个 ZIP 最多支持 {MAX_ZIP_FILES} 份 PDF，请分批上传')
                if info.file_size <= 0 or info.file_size > MAX_UPLOAD:
                    skipped.append({'filename': base, 'reason': '单份 PDF 须在 64 MiB 以内且非空'})
                    continue
                inner_fd, inner_tmp = tempfile.mkstemp(suffix='.part', dir=work_dir)
                inner_path = Path(inner_tmp)
                digest = hashlib.sha256()
                try:
                    extracted = 0
                    first_chunk = True
                    invalid_pdf = False
                    with os.fdopen(inner_fd, 'wb') as out, zf.open(info, 'r') as entry_stream:
                        while chunk := entry_stream.read(65536):
                            if first_chunk:
                                first_chunk = False
                                if not chunk.startswith(b'%PDF-'):
                                    invalid_pdf = True
                                    break
                            extracted += len(chunk)
                            total_uncompressed += len(chunk)
                            if extracted > MAX_UPLOAD:
                                raise ValueError(f'{base} 解压后超过 64 MiB 上限')
                            if total_uncompressed > MAX_ZIP_UNCOMPRESSED:
                                raise ValueError('压缩包累计解压体积超过 512 MiB 安全上限')
                            out.write(chunk)
                            digest.update(chunk)
                    if invalid_pdf or extracted == 0:
                        skipped.append({'filename': base, 'reason': '文件内容不是有效 PDF'})
                        continue
                    ident = digest.hexdigest()
                    committed_id, added = _commit_pdf_temp(
                        library, inner_path, ident, base,
                        restricted=restricted, uploader_name=uploader_name,
                    )
                    results.append({'filename': base, 'paper_id': committed_id, 'added': added})
                except zipfile.BadZipFile:
                    skipped.append({'filename': base, 'reason': '压缩包条目损坏或加密'})
                finally:
                    inner_path.unlink(missing_ok=True)
        if not results and not skipped:
            raise ValueError('压缩包内未找到任何 PDF 文件')
        return results, skipped
    finally:
        zip_temp.unlink(missing_ok=True)


class CommunityRoutes:
    def __init__(self, library):
        self.library = library
        self.store = Community(library)
        self.reader = LensReader(library)
        self.screener = ScreeningAgent(library)
        self.radar = DiscoveryRadar(library)

    def _attach_uploaded(self, ident, added, folder_id, subject, name, star=False, note=''):
        warning = ''
        if added:
            classification = self.store.assign_uploaded(ident, folder_id, subject, name)
            if classification['source'] == 'unclassified':
                warning = '已收录，待归类，可在卡片中调整分类。'
        else:
            existing = self.store.snapshot(subject)['papers'].get(ident)
            memberships = existing['folders'] if existing else []
            if not existing:
                warning = '同一份 PDF 已在待整理区，完成整理后可加入专题。'
            else:
                if folder_id and not memberships:
                    target = self.store.folder(folder_id, subject)
                    if target['kind'] == 'custom':
                        self.store.assign_uploaded(ident, folder_id, subject, name)
                    else:
                        self.store.dispatch('assign', {'paper_id': ident, 'folder_ids': [folder_id]}, subject, name)
                elif folder_id and folder_id not in {link['id'] for link in memberships}:
                    report = self.store.dispatch('backfill', {'folder_id': folder_id, 'paper_ids': [ident]}, subject, name)
                    if not report['added']:
                        warning = '已在库中，未加入专题，请查看现有分类。'
        if star and self.store.snapshot(subject)['papers'].get(ident):
            self.store.dispatch('star', {'paper_id': ident, 'active': True, 'note': note[:140]}, subject, name)
        return warning

    def handle(self, handler, method, path, query):
        subject, name = member_for(handler)
        if method == 'GET' and path == '/api/community':
            snapshot = self.store.snapshot(subject)
            snapshot['lens_states'] = self.reader.catalog_states(snapshot)
            snapshot['external_discovery'] = self.radar.snapshot(subject)
            snapshot['literature_digest'] = literature_digest.read(self.library, subject=subject, name=name)
            snapshot['member'] = {
                'name': name,
                'authenticated': bool(subject),
                'key': subject[:12] if subject else '',
            }
            return handler.json(snapshot, extra={'Cache-Control': 'private, no-store', 'Vary': 'Cookie'})
        if not subject:
            return handler.json({'error': '此操作需要已验证的团队成员身份。'}, 403)
        if method == 'GET' and path == '/api/community/literature-digest':
            if query:
                raise ValueError('个人文献简报从当前已验证的会话读取')
            return handler.json(literature_digest.read(self.library, subject=subject, name=name),
                                extra={'Cache-Control': 'private, no-store', 'Vary': 'Cookie'})
        params = {k: vs[0] for k, vs in parse_qs(query).items()}
        if path == '/api/community/upload' and method == 'POST':
            ctype = (handler.headers.get_content_type() or '').lower()
            filename = params.get('filename', '')
            folder_id = params.get('folder_id', '')
            restricted = params.get('restricted', '') in ('1', 'true', 'yes')
            star = params.get('star', '') in ('1', 'true', 'yes')
            note = params.get('note', '').strip()[:140]
            if folder_id:
                self.store.folder(folder_id, subject)
            length = int(handler.headers.get('Content-Length', 0))
            is_zip = ctype in ('application/zip', 'application/x-zip-compressed') or (
                ctype == 'application/octet-stream' and filename.lower().endswith('.zip'))
            if is_zip:
                entries, skipped = store_zip_upload(
                    self.library, handler.rfile, length, filename,
                    restricted=restricted, uploader_name=name,
                )
                added_count = 0
                reused_count = 0
                items = []
                for entry in entries:
                    warning = self._attach_uploaded(
                        entry['paper_id'], entry['added'], folder_id, subject, name, star=star, note=note,
                    )
                    if entry['added']:
                        added_count += 1
                    else:
                        reused_count += 1
                    items.append({**entry, 'warning': warning})
                return handler.json({
                    'archive': True,
                    'total': len(entries) + len(skipped),
                    'added': added_count,
                    'reused': reused_count,
                    'skipped': len(skipped),
                    'items': items,
                    'skipped_items': skipped,
                })
            if ctype != 'application/pdf':
                raise ValueError('仅支持 PDF 或 ZIP 压缩包上传')
            ident, added = store_upload(
                self.library, handler.rfile, length, filename,
                restricted=restricted, uploader_name=name,
            )
            warning = self._attach_uploaded(ident, added, folder_id, subject, name, star=star, note=note)
            return handler.json({'paper_id': ident, 'added': added, 'warning': warning})
        if path == '/api/community/screening':
            private_headers = {'Cache-Control': 'private, no-store', 'Vary': 'Cookie'}
            if method == 'GET':
                if params.get('id'):
                    return handler.json(self.screener.get_run(params['id'], subject), extra=private_headers)
                return handler.json({'runs': self.screener.list_runs(subject), 'model_info': self.screener.model_info()}, extra=private_headers)
            if method == 'POST':
                body = handler.body()
                return handler.json(self.screener.start(body.get('query'), body.get('options'), subject, name), extra=private_headers)
        if path == '/api/community/screening/import' and method == 'POST':
            body = handler.body()
            return handler.json(self.screener.import_candidates(
                body.get('run_id'),
                body.get('candidate_ids'),
                subject,
                name,
                self.store,
                folder_id=body.get('folder_id', ''),
                new_topic=body.get('new_topic'),
            ), extra={'Cache-Control': 'private, no-store', 'Vary': 'Cookie'})
        if path == '/api/community/screening/delete' and method == 'POST':
            body = handler.body()
            return handler.json(self.screener.delete_run(body.get('id'), subject), extra={'Cache-Control': 'private, no-store', 'Vary': 'Cookie'})
        if path in ('/api/community/lens', '/api/community/reading') and method in ('GET', 'POST'):
            args = handler.body() if method == 'POST' else params
            paper_id = args.get('paper_id')
            if not isinstance(paper_id, str) or not paper_id.strip():
                raise ValueError('缺少论文编号')
            reading = self.reader.read(
                paper_id.strip(),
                generate=method == 'POST',
                force=method == 'POST' and bool(args.get('force')),
            )
            if (path == '/api/community/lens' and ('folder_id' in params or 'folder_id' in args)
                    and reading['status'] == 'ready' and reading.get('markdown')):
                reading = {**reading, 'answers': _legacy_lens_answers(reading['markdown'])}
            return handler.json(reading)
        if path == '/api/community/frontier-lens' and method in ('GET', 'POST'):
            args = handler.body() if method == 'POST' else params
            item_id = args.get('item_id')
            if not isinstance(item_id, str) or not item_id.strip():
                raise ValueError('缺少前沿条目编号')
            reading = self.reader.read_frontier(
                item_id.strip(),
                generate=method == 'POST',
                force=method == 'POST' and bool(args.get('force')),
            )
            return handler.json(reading, extra={'Cache-Control': 'private, no-store', 'Vary': 'Cookie'})
        if path == '/api/community/frontier-import' and method == 'POST':
            body = handler.body()
            item_id = str(body.get('item_id') or '').strip()
            if not item_id:
                raise ValueError('缺少前沿条目编号')
            folder_id = str(body.get('folder_id') or '').strip()
            if folder_id:
                self.store.folder(folder_id, subject)
            item = find_frontier_item(self.library, item_id)
            if not item:
                raise ValueError('未找到该前沿条目，请刷新研究前沿后再试')
            core_hint = str(item.get('core_folder_id') or item.get('direction_id') or '').strip()
            target_folder = folder_id or (core_hint if core_hint in CORE else '')
            candidate = {
                'title': item.get('original_title') or item.get('title') or '',
                'authors': list(item.get('authors') or []),
                'year': item.get('year'),
                'venue': item.get('venue') or item.get('source') or '',
                'doi': item.get('doi') or '',
                'abstract': item.get('abstract') or item.get('reason') or item.get('note') or '',
                'landing_url': item.get('landing_url') or item.get('url') or '',
                'oa_pdf_url': item.get('oa_pdf_url') or '',
                'sources': list(item.get('corroborated_by') or item.get('sources') or ['frontier']),
            }
            res = screening_mod.import_external_candidate(
                self.library,
                self.store,
                candidate,
                subject,
                name,
                target_folder=target_folder,
                collection_id='member-frontier-import',
            )
            return handler.json({**res, 'item_id': item_id}, extra={'Cache-Control': 'private, no-store', 'Vary': 'Cookie'})
        if path == '/api/community/external-import' and method == 'POST':
            body = handler.body()
            return handler.json(
                self.radar.import_item(body.get('id'), subject, name, self.store, folder_id=body.get('folder_id', '')),
                extra={'Cache-Control': 'private, no-store', 'Vary': 'Cookie'},
            )
        if path == '/api/community/external-dismiss' and method == 'POST':
            body = handler.body()
            return handler.json(
                self.radar.dismiss(body.get('id'), subject),
                extra={'Cache-Control': 'private, no-store', 'Vary': 'Cookie'},
            )
        if path == '/api/community/external-refresh' and method == 'POST':
            handler.body()
            return handler.json(
                self.radar.trigger_refresh(manual=True),
                extra={'Cache-Control': 'private, no-store', 'Vary': 'Cookie'},
            )
        if not path.startswith('/api/community/') or method != 'POST':
            return handler.json({'error': '接口不存在'}, 404)
        action = path.rsplit('/', 1)[-1]
        body = handler.body()
        if action == 'propose-questions':
            questions = self.reader.draft_questions(body.get('name', ''), body.get('scope_rule', ''))
            return handler.json({'reading_questions': questions})
        if action not in ('star','tags','folder','archive','assign','candidates','backfill'):
            return handler.json({'error': '操作不存在'}, 404)
        return handler.json(self.store.dispatch(action, body, subject, name))
