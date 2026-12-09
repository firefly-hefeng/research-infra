#!/usr/bin/env python3
"""Repeatable Linux scenario checks after an Agent reviews the stage instructions.

All writes stay under a NEW --work directory. This is service/fixture validation,
not a claim of independent LLM evaluations or production publication.
"""
import argparse
from datetime import datetime, timezone
import hashlib
import importlib.util
import json
import os
from pathlib import Path
import pwd
import shutil
import socket
import subprocess
import sys
import time


def load(name, path):
    spec=importlib.util.spec_from_file_location(name,path)
    module=importlib.util.module_from_spec(spec);spec.loader.exec_module(module)
    return module


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--work',type=Path,required=True)
    p.add_argument('--bundle',type=Path,required=True)
    p.add_argument('--repo',type=Path,required=True)
    p.add_argument('--node',required=True)
    p.add_argument('--ml-python',type=Path,default=Path('/opt/rmp-notebook-mlflow/venv/bin/python'))
    args=p.parse_args();work=args.work.resolve();work.mkdir(parents=True,exist_ok=False)
    bundle=load('bundle',args.bundle/'scripts/bundle.py');bundle.validate(args.bundle)
    manifest=bundle.read(args.bundle/'manifest.json')
    project=work/'project';project.mkdir();reports=project/'.sounex-skill/reports';reports.mkdir(parents=True)
    results=[]
    def write(path,value):
        path.parent.mkdir(parents=True,exist_ok=True)
        path.write_text(json.dumps(value,ensure_ascii=False,indent=2)+'\n')
    def run(name,command,**kwargs):
        result=subprocess.run([str(v) for v in command],cwd=project,capture_output=True,text=True,timeout=90,**kwargs)
        (work/(name+'.log')).write_text(result.stdout+'\n'+result.stderr)
        if result.returncode:raise RuntimeError(name+' failed: '+str(result.returncode)+'; see '+str(work/(name+'.log')))
        return result.stdout
    def record(stage,detail,paths):
        value=dict(schema_version=1,policy_revision=manifest['policy_revision'],stage=stage,
                   project_id='WORKFLOW-SMOKE',member_id='fixture-member',observed_at=datetime.now(timezone.utc).isoformat(),
                   status='complete',scope=['Isolated synthetic fixture only; '+args.node],
                   evidence=[dict(check=detail,reference=str(path),result='pass') for path in paths],
                   findings=[],outputs=[str(p) for p in paths],next_owner=None)
        bundle.check_receipt(value,args.bundle);write(reports/(stage+'.json'),value)
        results.append(dict(stage=stage,status='passed',detail=detail,evidence=[str(p) for p in paths]))
        write(work/'results.json',dict(node=args.node,kind='isolated_service_scenarios',results=results))
        print(stage+': passed',flush=True)
    config=bundle.read(args.bundle/'assets/project-config.example.json')
    config.update(project_root=str(project),project_id='WORKFLOW-SMOKE',member_id='fixture-member',
                  linux_user=pwd.getpwuid(os.getuid()).pw_name,node=args.node,report_dir=str(reports))
    share=work/'share'
    config['paths']={k:str(share/k) for k in ['incoming','datasets','models','bench']}
    for path in config['paths'].values():Path(path).mkdir(parents=True)
    config['checkpoint_policy'].update(save_trigger='final fixture step',max_count=2,max_total_bytes=1048576,
          roles=['final','recovery'],recovery_requirements='reload JSON slope and repeat prediction',
          retention_and_review='test evidence retained; no production cleanup')
    write(project/'workflow.json',config);bundle.check_config(config,training=True)
    (project/'README.md').write_text('# Isolated workflow smoke fixture\nSynthetic y=2x regression; no real project registration or data.\n')
    if shutil.which('git'):
        run('git-init',['git','init',project])
    else:
        (work/'git-init.log').write_text('Git unavailable on this node; fixture has no Git revision. No successful Git check claimed.\n')
    record('project-init','配置校验、独立项目目录和真实 Linux 账号核对；Git 状态按节点记录',[project/'workflow.json',project/'README.md',work/'git-init.log'])

    # Reuse the actual paper library, with its root strictly inside the fixture.
    paper_code=args.repo/'paper-library-next';sys.path.insert(0,str(paper_code))
    fixture=load('paper_fixture',paper_code/'tests/test_library.py')
    papers=work/'papers';manage=paper_code/'manage.py'
    run('paper-init',[sys.executable,manage,'--root',papers,'init'])
    text='Workflow Fixture Paper. Fixture Author. 2026. This synthetic document tests evidence validation. It makes no scientific performance claim.'
    pdf=papers/'inbox/fixture.pdf';pdf.write_bytes(fixture.pdf_bytes(text));os.utime(pdf,(time.time()-10,time.time()-10))
    identity=hashlib.sha256(pdf.read_bytes()).hexdigest()
    run('paper-scan',[sys.executable,manage,'--root',papers,'scan'])
    extracted=run('paper-extract',[sys.executable,manage,'--root',papers,'extract',identity]).strip()
    card=dict(title='Workflow Fixture Paper',authors=['Fixture Author'],year=2026,venue='',category='其他',
              tags=['安装测试','合成材料'],summary='用于验证引用与归档流程的合成测试材料，不包含科研结论。',
              contributions=['验证资料卡引用和归档流程。'],limitations=['不提供科学性能结论。'],
              needs_review=False,review_reason='',evidence=[dict(field=k,page=1,quote=extracted)
                for k in ['title','authors','year','summary','contributions','limitations']])
    write(work/'paper-card.json',card)
    run('paper-commit',[sys.executable,manage,'--root',papers,'commit',identity,work/'paper-card.json'])
    listed=json.loads(run('paper-list',[sys.executable,manage,'--root',papers,'list']))
    assert len(listed)==1 and listed[0]['status']=='ready'
    record('literature','真实 CLI 完成合成 PDF 提取、页码证据校验及隔离归档',[work/'paper-extract.log',work/'paper-list.log'])

    source=share/'datasets/fixture-v1';source.mkdir();(source/'samples.csv').write_text('x,y\n1,2\n2,4\n3,6\n')
    write(source/'metadata.json',dict(id='fixture-v1',license='synthetic-test-only',version='v1',samples=3,split='fixture-training'))
    assert len((source/'samples.csv').read_text().splitlines())==4
    record('resource-prepare','核对合成资料卡、固定 v1 和可读的三条样本，未重复下载',[source/'metadata.json',source/'samples.csv'])

    sys.path.insert(0,str(args.repo/'research-data-center-next'));import ingestion as ing
    username=pwd.getpwuid(os.getuid()).pw_name;bucket=share/'incoming'/username;bucket.mkdir(mode=0o750)
    submission=bucket/'workflow-fixture-v1';(submission/'payload').mkdir(parents=True)
    (submission/'payload/samples.csv').write_bytes((source/'samples.csv').read_bytes())
    (submission/'README.md').write_text('# 名称\n工作流测试数据\n# 来源\n本次人工合成\n# 用途\n隔离安装测试\n# 内容\n3 条 x,y 样本\n# 使用限制\n仅供测试，不代表科研成果\n\n传输完成\n')
    record('asset-submit','新提交、payload、五项 README 与传输完成标记，源样本保留',[submission/'README.md',submission/'payload/samples.csv'])

    # Same production implementation, explicit isolated policy; no production DB/paths.
    policy=ing.Policy(state_db=work/'ingestion/state.sqlite3',incoming=share/'incoming',
        datasets=share/'datasets/managed',models=share/'models/managed',share=share,
        coordinator_uid=os.getuid(),coordinator_host=socket.gethostname(),check_mounts=False,
        max_bytes=1048576,max_files=100,max_entries=200)
    policy.datasets.mkdir();policy.models.mkdir()
    doc=dict(schema_version='2.0',type='dataset',title='Workflow fixture',summary='Synthetic test only',
        source={'description':'Generated in isolated smoke test'},rights={'team_use':'allowed','external_distribution':'prohibited'},
        contributor={'name':'fixture-member'})
    write(submission/'submission.json',doc);ing.prepare(submission,policy)
    with ing.Coordinator(policy.state_db,policy) as worker:
        worker.scan();jid=username+'/workflow-fixture-v1';job=worker.verify(jid)
        worker.plan(jid,'dataset','workflow-fixture','v1')
        try:worker.publish(jid)
        except ing.IngestionError:pass
        else:raise AssertionError('Unapproved publication accepted')
        worker.approve(jid,job['content_digest'],'dataset','workflow-fixture','v1')
        assert worker.publish(jid)['status']=='published'
    asset=ing.published_assets(policy.state_db)[0];assert asset['curation_status']=='team_card_pending'
    write(work/'publication.json',asset)
    record('asset-publish','隔离库验证→计划→未授权拒绝→精确授权→发布；资料卡仍待编目',[work/'publication.json',submission/'READY.json'])

    for name,cmd in [('findmnt',['findmnt','-T',project]),('space',['df','-hT',project]),('inodes',['df','-i',project])]:run(name,cmd)
    train=project/'train.py'
    train.write_text('''import json, os
from pathlib import Path
import mlflow
w=0.0
for step in range(5):
    grad=sum(2*x*(w*x-2*x) for x in (1,2,3))/3
    w-=0.05*grad
    mlflow.log_metric("fixture_mse",sum((w*x-2*x)**2 for x in (1,2,3))/3,step=step)
mlflow.log_param("fixture_steps",5)
mlflow.set_tags({"research.data_version":"fixture-v1","research.data_split":"fixture-training","research.evaluation_protocol":"synthetic CPU smoke; not scientific evaluation"})
Path("final.json").write_text(json.dumps({"slope":w,"prediction_at_4":w*4}))
Path("run-id.txt").write_text(mlflow.active_run().info.run_id)
''')
    run('syntax',[sys.executable,'-m','py_compile',train]);bundle.check_config(config,training=True)
    record('training-preflight','Linux 挂载、容量、inode、配置预算及短训练语法检查',[work/'findmnt.log',work/'space.log',work/'inodes.log',project/'workflow.json'])
    env=os.environ.copy();uri='sqlite:///'+str(work/'mlflow.sqlite3')
    env.update(MLFLOW_TRACKING_URI=uri,LAB_MLFLOW_INTEGRATION='lab-mlflow/v1',CUDA_VISIBLE_DEVICES='')
    run('training',[args.ml_python,'/opt/lab-mlflow/scripts/tracking.py','--project','WORKFLOW-SMOKE','--member','fixture-member',
                    '--repository',project,'--',train],env=env)
    rid=(project/'run-id.txt').read_text();assert len(rid)==32
    verify='import mlflow,json; r=mlflow.get_run('+repr(rid)+'); assert r.info.status=="FINISHED"; assert "fixture_mse" in r.data.metrics; print(json.dumps({"run_id":r.info.run_id,"status":r.info.status,"metrics":r.data.metrics}))'
    run('run-readback',[args.ml_python,'-c',verify],env=env)
    assert (project/'.lab-mlflow/notebooks'/(rid+'.ipynb')).is_file()
    record('training-run','实际已部署追踪器执行 5 步 CPU 合成训练，隔离 MLflow 回读与本地实验本通过',[work/'run-readback.log',project/'.lab-mlflow/notebooks'/(rid+'.ipynb')])

    final=json.loads((project/'final.json').read_text());assert abs(final['slope']*4-final['prediction_at_4'])<1e-12
    (project/'recovery.json').write_bytes((project/'final.json').read_bytes())
    write(work/'closeout.json',dict(run_id=rid,status='FINISHED',reload_check=True,roles={'final.json':'final','recovery.json':'independent fixture recovery'},delete=[]))
    record('training-closeout','重载最终参数并复算预测；保留独立恢复副本，没有自动删除',[work/'closeout.json'])
    before=(project/'recovery.json').read_bytes();hashes={p.name:hashlib.sha256(p.read_bytes()).hexdigest() for p in [project/'final.json',project/'recovery.json']}
    assert len(set(hashes.values()))==1 and (project/'recovery.json').read_bytes()==before
    write(work/'review.json',dict(scope=str(project),sha256=hashes,decision='相同内容但角色不同，保留并交负责人确认',source_review='5-step bounded loop, one final save, no download or model reload loop',deleted=[]))
    record('project-review','检查真实短训练代码；识别同摘要副本并区分角色，不把候选当可删除空间',[work/'review.json',work/'syntax.log'])
    report=reports/'weekly.md';report.write_text('# 隔离演练周报\n\n## 本周完成\n完成合成数据投递和 5 步 CPU 训练。\n\n## 结果与证据\n运行 '+rid+'；证据见 '+str(work/'run-readback.log')+'。只验证工程链路，无科学性能结论。\n\n## 问题与阻塞\n正式项目登记、生产授权、GPU/多卡及管理端实验本尚未在本演练验证。\n\n## 下周计划\n成员按真实项目配置开展首次短运行。\n\n周检：'+str(work/'review.json')+'。\n交付：仅本地生成，未提交正式团队报告。\n')
    record('progress-report','按证据生成四栏报告并关联周检，明确未提交正式团队汇总',[report])
    sys.path.insert(0, str(args.bundle/'dependencies/resource-maintenance'))
    from resource_curation import prepare, draft
    from resource_reconcile import reconcile
    overrides = {'schema_version':'1.0','cards':{}}
    card_item = dict(id='smoke-card',kind='dataset',title='Synthetic fixture',summary='Fixture',card={'metadata':{}})
    evidence = prepare(card_item, overrides, project, ['README.md'])
    proposal = dict(card_id='smoke-card',fields={'description':dict(value='合成训练工程的演练资料。',source_ids=['file-1'])})
    candidate = draft(overrides,evidence,proposal,'deterministic fixture; no model invocation')
    assert candidate['candidate']['cards']['smoke-card']['provenance']['description']['origin']=='llm'
    write(work/'resource-card-draft.json',candidate)
    record('resource-curate','隔离草稿 CLI 内核：真实短文件引用、模型标记和未发布状态；未声称调用真实模型',[work/'resource-card-draft.json'])
    at=datetime.now(timezone.utc).isoformat()
    feed=dict(schema='sounex.ledger-snapshot.v1',tables=[dict(kind=k,table_id='fixture-'+k,observed_at=at,status='complete',records=[]) for k in ('dataset','model','bench')])
    inv=dict(assets=[dict(kind='dataset',key='share:/data/share/datasets/fixture',path='/data/share/datasets/fixture',node='share',observed_at=at)],coverage=[],gaps=[],member_candidates=[])
    report=reconcile(inv,feed,as_of=at)
    assert len(report['findings'])==1 and report['findings'][0]['code']=='unregistered'
    unavailable=reconcile(inv,None,previous=report,as_of=at)
    assert unavailable['status']=='skipped' and unavailable['findings'][0]['observation']=='not_rechecked'
    write(work/'resource-reconcile.json',unavailable)
    record('resource-reconcile','隔离快照核对识别未登记条目；台账不可用时保留旧问题，不误关闭',[work/'resource-reconcile.json'])
    assert {r['stage'] for r in results}=={s['id'] for s in manifest['stages']}
    print(json.dumps(dict(node=args.node,passed=len(results),work=str(work)),ensure_ascii=False))


if __name__=='__main__':main()
