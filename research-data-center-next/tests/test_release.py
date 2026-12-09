import hashlib
import http.client
import json
from pathlib import Path
import shutil
import socket
import subprocess
import sys
import tarfile
import tempfile
import time
import unittest


ROOT = Path(__file__).resolve().parents[1]


class ReleaseTests(unittest.TestCase):
    def test_installed_release_serves_classified_resources(self):
        with tempfile.TemporaryDirectory(prefix='portal-release-test-') as temporary:
            scratch = Path(temporary)
            source = scratch / 'source'
            ignored = {'.git', '.pytest_cache', '.test-node', '.venv-mcp', '__pycache__',
                       'experiments', 'var', 'release.tar.gz', 'release-manifest.json'}
            shutil.copytree(ROOT, source, ignore=lambda _directory, names: ignored.intersection(names))
            # Hash-named evidence is immutable LF content; repair Windows checkout
            # line endings only in this disposable packaging copy.
            for evidence in (source / 'data/migration-evidence/objects').glob('*.json'):
                raw = evidence.read_bytes()
                if hashlib.sha256(raw).hexdigest() != evidence.stem:
                    normalized = raw.replace(b'\r\n', b'\n')
                    self.assertEqual(hashlib.sha256(normalized).hexdigest(), evidence.stem)
                    evidence.write_bytes(normalized)
            subprocess.run([sys.executable, 'tools/package_release.py'], cwd=source,
                           check=True, capture_output=True, text=True)
            archive = source / 'release.tar.gz'
            self.assertTrue(archive.is_file())
            with tarfile.open(archive, 'r:gz') as bundle:
                names = set(bundle.getnames())
            self.assertTrue({
                'sounex_assistant.py', 'static/sounex-assistant.js', 'static/sounex-assistant.css',
                'tools/team_updates.py', 'tools/platform_mcp.py', 'tools/platform_mcp_brief.py', 'tools/platform_mcp_bundle.py', 'tools/platform_mcp_progress.py',
                'tools/platform_mcp_http.py', 'tools/platform_mcp_source.py',
                'tools/requirements-platform-mcp.txt',
            } <= names)

            installed = scratch / 'installed'
            (installed / 'tools').mkdir(parents=True)
            shutil.copy2(source / 'tools/install_release.py', installed / 'tools/install_release.py')
            subprocess.run([sys.executable, 'tools/install_release.py', str(archive)], cwd=installed,
                           check=True, capture_output=True, text=True)
            subprocess.run([sys.executable, 'catalog.py', 'import', '--db', 'var/catalog.sqlite3',
                            '--input', 'data/catalog.json'], cwd=installed,
                           check=True, capture_output=True, text=True)

            with socket.socket() as listener:
                listener.bind(('127.0.0.1', 0))
                port = listener.getsockname()[1]
            process = subprocess.Popen(
                [sys.executable, 'server.py', '--db', 'var/catalog.sqlite3',
                 '--host', '127.0.0.1', '--port', str(port)],
                cwd=installed, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
            try:
                deadline = time.monotonic() + 15
                while True:
                    if process.poll() is not None:
                        stdout, stderr = process.communicate()
                        self.fail(f'Installed server exited before serving requests:\n{stdout}\n{stderr}')
                    try:
                        connection = http.client.HTTPConnection('127.0.0.1', port, timeout=2)
                        connection.request('GET', '/api/classified-resources')
                        response = connection.getresponse()
                        body = response.read()
                        status = response.status
                        connection.close()
                        break
                    except OSError:
                        if time.monotonic() >= deadline:
                            self.fail('Installed server did not start within 15 seconds')
                        time.sleep(0.1)

                self.assertEqual(status, 200, body.decode('utf-8', errors='replace'))
                payload = json.loads(body)
                self.assertGreater(payload['total'], 0)
                self.assertEqual(payload['total'], len(payload['items']))
                self.assertTrue(payload['taxonomy']['categories'])
                identity = payload['items'][0]['id']

                connection = http.client.HTTPConnection('127.0.0.1', port, timeout=2)
                connection.request('GET', f'/api/classified-resources/{identity}/README.md')
                response = connection.getresponse()
                readme = response.read().decode('utf-8')
                content_type = response.getheader('Content-Type')
                connection.close()
                self.assertEqual(response.status, 200, readme)
                self.assertTrue(content_type.startswith('text/markdown'))
                self.assertIn('Resource card / Agent README', readme)
                self.assertIn(identity, readme)
            finally:
                process.terminate()
                try:
                    process.communicate(timeout=5)
                except subprocess.TimeoutExpired:
                    process.kill()
                    process.communicate(timeout=5)


if __name__ == '__main__':
    unittest.main()
