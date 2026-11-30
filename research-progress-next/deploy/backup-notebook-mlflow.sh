#!/bin/bash
# Cold snapshot of this dedicated service. The trap restores its original running state.
set -euo pipefail
umask 077
[ "$(id -u)" = 0 ]
unit=rmp-notebook-mlflow.service
state=/var/lib/rmp-notebook-mlflow
dest=/var/backups/rmp-notebook-mlflow
exec 9>"$dest/.backup.lock"; flock -n 9
stage=$(mktemp -d "$dest/.pending.XXXXXXXX")
active=0
if systemctl is-active --quiet "$unit"; then active=1; fi
recover() { if [ "$active" = 1 ]; then systemctl start "$unit"; fi; }
trap recover EXIT
if [ "$active" = 1 ]; then systemctl stop "$unit"; fi
/opt/rmp-notebook-mlflow/venv/bin/python - "$state" "$stage" <<'PY'
import sqlite3,sys
from contextlib import closing
from pathlib import Path
source, dest = map(Path,sys.argv[1:])
with closing(sqlite3.connect(f'file:{source}/mlflow.db?mode=ro',uri=True)) as src,closing(sqlite3.connect(dest/'mlflow.db')) as out:
    src.backup(out)
    assert out.execute('PRAGMA integrity_check').fetchone()==('ok',)
PY
tar -czf "$stage/artifacts.tar.gz" -C "$state" artifacts
cp "$state/ops-validation.json" "$stage/" 2>/dev/null || :
install -m 0600 /etc/systemd/system/rmp-notebook-mlflow.service /opt/rmp-notebook-mlflow/requirements.lock "$stage/"
(cd "$stage" && sha256sum mlflow.db artifacts.tar.gz rmp-notebook-mlflow.service requirements.lock >SHA256SUMS && sha256sum -c SHA256SUMS)
target="$dest/$(date -u +%Y%m%dT%H%M%SZ)-${stage##*.}"
mv -T "$stage" "$target"
echo "BACKUP $target"
