"""Run an isolated local storage-tree demo; nothing is sent to production."""
import argparse
import json
from pathlib import Path
import sys
import threading
import time

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from catalog import import_catalog
from server import create_server
from storage_tree import digest, enqueue, write
from tools.storage_tree_worker import run_once


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--base',type=Path,default=ROOT.parent/'.local-dev/storage-demo')
    parser.add_argument('--port',type=int,default=18771)
    parser.add_argument('--progress-code',type=Path,default=ROOT.parent/'research-progress-next')
    args=parser.parse_args()
    sys.path.insert(0,str(args.progress_code.resolve()))
    from research_weekly.project_storage import measure, entries_at, tree_entry
    base=args.base.resolve()
    data=base/'example-project'
    for name, content in [('README.md','# 本地演示项目\n用于测试文件树，不是线上研究数据。\n'),
                          ('reports/weekly.md','# 本周进度\n完成数据清洗，下一步训练。\n'),
                          ('checkpoints/demo.weights','local fixture\n'*1024),
                          ('datasets/sample.csv','id,label\n1,example\n')]:
        target=data/name; target.parent.mkdir(parents=True,exist_ok=True)
        if not target.exists(): target.write_text(content,encoding='utf-8')
    state=base/'state'
    root=dict(node='local',path=str(data),projects=['本地演示'],shared=False,aliases=['local'])
    root['id']=digest('local:'+str(data))
    write(state/'settings.json',dict(enabled=True,demo=True,scan_mode='full',roots=[root]))
    def step():
        return run_once(state,'local',measure,work_dir=base/'work',full_helpers=(entries_at,tree_entry))
    step()
    enqueue(state,root['id'],'')
    step()
    stop=threading.Event()
    def worker():
        while not stop.wait(5):
            step()
    threading.Thread(target=worker,daemon=True).start()
    db=base/'catalog.sqlite3'
    if not db.exists(): import_catalog(json.loads((ROOT/'data/catalog.json').read_text()),db)
    server=create_server(db,port=args.port,root=ROOT,storage_state=state)
    print(f'http://127.0.0.1:{args.port}/?storage=1#servers',flush=True)
    try: server.serve_forever()
    except KeyboardInterrupt: pass
    finally: stop.set(); server.server_close()


if __name__=='__main__': main()
