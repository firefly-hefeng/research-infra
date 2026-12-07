import importlib.util
import hashlib
import json
import os
from pathlib import Path
import pwd
import re
import sqlite3
import subprocess
import sys
import tempfile
from types import SimpleNamespace

import pytest

from research_weekly.mlflow_record import appendix
from research_weekly.mlflow_reader import TrackingUnavailable

SKILL = Path(__file__).resolve().parents[1]/"skills/lab-mlflow/scripts/lab_mlflow.py"
spec = importlib.util.spec_from_file_location("lab_mlflow",SKILL)
cli = importlib.util.module_from_spec(spec)
spec.loader.exec_module(cli)


@pytest.fixture
def tmp_path():
    # Service accounts may put TMPDIR under a real private member root. Keep
    # synthetic projects separate from actual, policy-controlled account trees.
    # The markers and repositories created under this private container model
    # team-readable files, even when another CLI test inherited a private umask.
    original_mask = os.umask(0o022)
    try:
        with tempfile.TemporaryDirectory(dir="/tmp",prefix="sounex-mlflow-test-") as directory:
            yield Path(directory)
    finally:
        os.umask(original_mask)


@pytest.fixture(autouse=True)
def isolated_private_workspace(tmp_path,monkeypatch):
    area=tmp_path/"service"
    area.mkdir(mode=0o711)
    folder=area/str(os.getuid())
    folder.mkdir(mode=0o700)
    monkeypatch.setattr(cli,"PRIVATE_ROOT",area)
    monkeypatch.setattr(cli,"SYSTEM_UID",os.getuid())
    monkeypatch.setattr(cli,"SYSTEM_GID",os.getgid())
    monkeypatch.setattr(cli,"local_filesystem",lambda path: path == area or area in path.parents)
    for key in ("MLFLOW_TRACKING_URI","MLFLOW_REGISTRY_URI","MLFLOW_RUN_ID","MLFLOW_WORKSPACE",
                "MLFLOW_EXPERIMENT_ID","MLFLOW_EXPERIMENT_NAME","_MLFLOW_SERVER_ARTIFACT_ROOT",
                "LAB_MLFLOW_INTEGRATION","LAB_MLFLOW_WRAPPED_PID","LAB_MLFLOW_MEMBER",
                "RESEARCH_PROJECT_ID","RESEARCH_MEMBER_ID"):
        monkeypatch.delenv(key,raising=False)
    return folder


@pytest.mark.parametrize("module", [None, "package.train"])
def test_bound_entrypoint_preserves_command_and_runs_once(tmp_path, monkeypatch, module):
    script = tmp_path / "package" / "train.py"
    script.parent.mkdir()
    script.touch()
    cli.once(tmp_path / cli.BINDING, {"project_id": "P"})
    monkeypatch.delenv("LAB_MLFLOW_WRAPPED_PID", raising=False)
    monkeypatch.setattr(cli.sys.modules["__main__"], "__spec__", SimpleNamespace(name=module))
    monkeypatch.setattr(cli.sys, "argv", [str(script), "--seed", "17"])
    calls = []
    monkeypatch.setattr(cli.os, "execv", lambda program, argv: calls.append((program, argv)))
    cli.track_entrypoint(script)
    monkeypatch.setenv("LAB_MLFLOW_WRAPPED_PID", str(cli.os.getpid()))
    cli.track_entrypoint(script)
    target = ["-m", module] if module else [str(script)]
    assert calls == [(cli.sys.executable, [cli.sys.executable, str(SKILL), "run", "--root",
                                           str(script.parent), "--", *target, "--seed", "17"])]


def test_roles_and_immutable_project_binding(tmp_path):
    root = tmp_path/"team"
    root.mkdir()
    catalog = {"accounts":{"alice":["A"],"bob":["B"]},
               "projects":[{"id":p,"name":p,"members":[{"id":m,"name":m} for m in "AB"]} for p in ["P","Q"]],
               "roots":[{"node":"47","project_id":"Q","path":str(root)}]}
    settings={"node":"47"}
    identity=tmp_path/"member.json"
    assert cli.resolve(root,settings,catalog,"bob",identity)==("Q","B")
    with pytest.raises(ValueError):
        cli.resolve(root,settings,catalog,"bob",identity,member="A")
    with pytest.raises(ValueError):
        cli.resolve(tmp_path,settings,catalog,"alice",identity)
    path=root/cli.BINDING
    cli.once(path,{"project_id":"Q"})
    before=path.stat().st_mtime_ns
    cli.once(path,{"project_id":"Q"})
    assert path.stat().st_mtime_ns == before
    with pytest.raises(ValueError):
        cli.once(path,{"project_id":"P"})
    original = "项目自己的既有协作约定。\n"
    (root/"AGENTS.md").write_text(original,encoding="utf-8")
    cli.persist_guidance(root)
    cli.persist_guidance(root)
    guide = (root/"AGENTS.md").read_text(encoding="utf-8")
    assert guide.startswith(original) and guide.count("<!-- lab-mlflow:v1 -->")==1


def test_legacy_python_preserves_original_interpreter_and_arguments(monkeypatch, capsys):
    monkeypatch.setattr(cli.sys, "version_info", (3, 6, 8))
    monkeypatch.setenv("MLFLOW_TRACKING_URI","http://team.invalid")
    command = ["-m", "training.entry", "--label", "test value"]
    calls = []
    monkeypatch.setattr(cli.os, "execv", lambda program, argv: calls.append((program, argv)))
    assert cli.main(["run", "--", *command]) == 0
    assert calls == [(cli.sys.executable, [cli.sys.executable, *command])]
    assert "Python 3.10" in capsys.readouterr().err
    assert os.environ["MLFLOW_TRACKING_URI"].startswith("sqlite:///")


def test_source_and_installed_runtime_resolution(tmp_path, monkeypatch):
    assert cli.runtime_file("tracking.py").resolve() == SKILL.parents[3]/"research_weekly"/"tracking.py"
    installed = tmp_path/"sounex-skill"/"dependencies"/"lab-mlflow"/"scripts"
    installed.mkdir(parents=True)
    monkeypatch.setattr(cli, "__file__", str(installed/"lab_mlflow.py"))
    assert cli.runtime_file("tracking.py") == installed/"tracking.py"


def test_incomplete_package_runs_the_original_program_once(tmp_path, monkeypatch, capsys):
    user = pwd.getpwuid(os.getuid())
    project = tmp_path/"team-project"
    project.mkdir(mode=0o755)
    script = project/"train.py"
    script.write_text("pass\n")
    catalog = {"version": 1, "accounts": {user.pw_name: ["member"]},
               "roots": [{"node": "test", "project_id": "project", "path": str(project)}],
               "projects": [{"id": "project", "name": "Project", "members": [{"id": "member", "name": "Member"}]}]}
    (tmp_path/"directory").write_text(json.dumps(catalog))
    cfg = tmp_path/"config"
    cfg.write_text(json.dumps({"node": "test", "directory": str(tmp_path/"directory")}))
    monkeypatch.setattr(cli, "CONFIG", cfg)
    real_runtime = cli.runtime_file
    monkeypatch.setattr(cli, "runtime_file", lambda name: tmp_path/"missing" if name=="tracking.py" else real_runtime(name))
    calls = []
    monkeypatch.setattr(cli.os, "execv", lambda program, argv: calls.append((program, argv)))
    monkeypatch.chdir(project)
    command = [str(script), "--seed", "17"]
    assert cli.main(["run", "--member", "member", "--", *command]) == 0
    assert calls == [(cli.sys.executable, [cli.sys.executable, *command])]
    assert "tracking.py" in capsys.readouterr().err


def candidate_directory(root, user, *, node="101"):
    key = hashlib.sha256((node+"\0"+str(root)).encode()).hexdigest()
    pid = "auto-"+key[:22]
    row = {"scope":node, "path_hash":key, "account":user.pw_name, "uid":user.pw_uid,
           "project_id":pid, "member_id":"M", "basis":"team_manifest"}
    def project(name):
        return {"id":name,"name":name,"members":[{"id":m,"name":m} for m in ("M","N")]}
    return {"version":1,"accounts":{},"projects":[project("formal"), project(pid)],"roots":[],
            "auto_bindings":[row]}, pid


def test_discovered_project_requires_local_identity_visible_root_and_valid_pair(tmp_path):
    root = tmp_path/"nested"
    leaf = root/"src"
    leaf.mkdir(parents=True)
    root.chmod(0o755)
    marker = root/"sounex-project.json"
    marker.write_text('{"visibility":"team"}')
    user = pwd.getpwuid(os.getuid())
    catalog, pid = candidate_directory(root,user)
    catalog["roots"].append({"node":"101","path":str(tmp_path),"project_id":"formal"})
    def resolve(**kwargs):
        return cli.resolve(leaf, {"node":kwargs.pop("node","101"),"shared_accounts":kwargs.pop("shared",[])},
                           catalog, user.pw_name, tmp_path/"identity",linux_uid=kwargs.pop("uid",user.pw_uid),**kwargs)
    assert resolve() == (pid,"M")
    for inputs in ({"uid":user.pw_uid+1},{"node":"47"},{"project":"formal"},{"member":"N"},
                   {"shared":[user.pw_name]}):
        with pytest.raises(ValueError):
            resolve(**inputs)
    with pytest.raises(ValueError,match="共享 Linux 登录"):
        resolve(shared=[user.pw_name],member="M")
    catalog["auto_bindings"].append({**catalog["auto_bindings"][0],"member_id":"N","project_id":"formal"})
    with pytest.raises(ValueError):
        resolve(project=pid,member="N")
    marker.write_text('{"visibility":"private"}')
    with pytest.raises(ValueError):
        resolve(project=pid,member="M")
    marker.unlink()
    with pytest.raises(ValueError):
        resolve(project=pid,member="M")
    marker.write_text('{"visibility":"team"}')
    root.chmod(0o700)
    with pytest.raises(ValueError):
        resolve(project=pid,member="M")


def test_approved_directory_checks_current_numeric_uid(tmp_path):
    user = pwd.getpwuid(os.getuid())
    catalog, _ = candidate_directory(tmp_path,user)
    catalog["auto_bindings"][0].update(basis="registered_root",project_id="formal")
    catalog["accounts"][user.pw_name] = ["M"]
    assert cli.resolve(tmp_path,{"node":"101"},catalog,user.pw_name,tmp_path/"id",
                       linux_uid=user.pw_uid)==("formal","M")
    with pytest.raises(ValueError,match="UID"):
        cli.resolve(tmp_path,{"node":"101"},catalog,user.pw_name,tmp_path/"id",linux_uid=user.pw_uid+1)


@pytest.mark.parametrize("member",["linux-user-1100","linux-0123456789abcdef01234567"])
def test_technical_member_id_never_publishes_to_team(tmp_path,member):
    user=pwd.getpwuid(os.getuid())
    catalog,_=candidate_directory(tmp_path,user)
    catalog["auto_bindings"][0].update(basis="registered_root",project_id="formal",member_id=member)
    catalog["accounts"][user.pw_name]=[member]
    catalog["projects"][0]["members"].append({"name":"Linux account","id":member})
    with pytest.raises(ValueError,match="团队成员归属"):
        cli.resolve(tmp_path,{"node":"101"},catalog,user.pw_name,tmp_path/"id",
                    member=member,linux_uid=user.pw_uid)


def test_run_without_binding_uses_real_script_and_falls_back_once(tmp_path,monkeypatch,capsys):
    root = tmp_path/"checkout"
    script = root/"src"/"train.py"
    script.parent.mkdir(parents=True)
    script.touch()
    root.chmod(0o755)
    marker = root/"sounex-project.json"
    marker.write_text('{"visibility":"team"}')
    user = pwd.getpwuid(os.getuid())
    catalog, pid = candidate_directory(root,user)
    settings = tmp_path/"config.json"
    directory = tmp_path/"directory.json"
    settings.write_text(json.dumps({"node":"101","directory":str(directory),"tracking_uri":"http://127.0.0.1:5050"}))
    directory.write_text(json.dumps(catalog))
    monkeypatch.setattr(cli,"CONFIG",settings)
    monkeypatch.chdir(tmp_path)
    monkeypatch.delenv("LAB_MLFLOW_MEMBER",raising=False)
    monkeypatch.setenv("LAB_MLFLOW_WRAPPED_PID","")
    monkeypatch.setenv("MLFLOW_TRACKING_URI","")
    monkeypatch.setenv("LAB_MLFLOW_INTEGRATION","")
    calls = []
    monkeypatch.setattr(cli.os,"execv",lambda prog,cmd: calls.append(cmd))
    args = ["run","--",str(script),"--seed","9"]
    assert cli.main(args) == 0
    assert len(calls)==1 and calls[0][2:8]==["--project",pid,"--member","M","--repository",str(root)]
    marker.write_text('{"visibility":"private"}')
    assert cli.main(args) == 0
    assert len(calls)==2 and "--private-store" in calls[-1]
    assert calls[-1][calls[-1].index("--")+1:]==[str(script),"--seed","9"]
    assert os.environ["MLFLOW_TRACKING_URI"].startswith("sqlite:///")
    assert "未归档" in capsys.readouterr().err
    assert not (root/cli.BINDING).exists() and not (root/"AGENTS.md").exists()


def test_export_only_opaque_verified_candidate_paths(tmp_path,monkeypatch):
    from research_weekly import training_directory as td
    state = tmp_path/"s"
    registry = state/"automatic-reports"
    registry.mkdir(parents=True)
    config = {"roots":{"state":state}}
    pid = "auto-deadbeef"
    path = "/data/share/public/alice/science"
    row = {"root_id":pid,"node":"101","path":path,"linux_account":"alice","linux_uid":1001,
           "member_id":"A","project_id":pid,"observed_at":"2026-12-07T12:00:00+08:00","shared":True,"basis":"public_project"}
    entries = [row,dict(row,member_id="wrong"),dict(row,path="/data/users/alice/private"),
               dict(row,path="/data/share/public/bob/other"),dict(row,node="unknown")]
    (registry/"bindings.json").write_text(json.dumps({"schema_version":1,"bindings":entries}))
    monkeypatch.setattr(td,"notebook_memberships",lambda cfg:[{"id":pid,"name":"Science","members":[{"id":"A","name":"Alice"}]}])
    monkeypatch.setattr(td,"registry",lambda file:[])
    out = tmp_path/"published.json"
    td.export(config,None,out)
    data = json.loads(out.read_bytes())
    assert path not in out.read_text() and len(data["auto_bindings"])==1
    expected = hashlib.sha256(("shared\0"+path).encode()).hexdigest()
    for node in ("101","47"):
        assert cli.nearest(Path(path)/"src",{"node":node},data)[1]=={pid}
    assert data["auto_bindings"][0]["path_hash"]==expected


def test_export_omits_withdrawn_identity_and_nested_legacy_roots(tmp_path,monkeypatch):
    from research_weekly import training_directory as td
    from research_weekly.experiment_observations import _schema
    state = tmp_path/"state"
    reporting = state/"automatic-reports"
    reporting.mkdir(parents=True)
    path = Path("/data/share/public/alice/work")
    cfg = {"roots":{"state":state}}
    with sqlite3.connect(td._database(cfg)) as db:
        _schema(db)
        db.execute("INSERT INTO roots(id,node,path,active) VALUES(?,?,?,0)",("receipt","101",str(path)))
        db.execute("INSERT INTO visibility_receipts VALUES(?,?,1)",("receipt","hash"))
    rule = {"root_id":"receipt","node":"101","path":str(path),"member_id":"A","project_id":"P"}
    rows = [rule,dict(rule,path=str(path/"src"),node="47")]
    (reporting/"bindings.json").write_text(json.dumps({"schema_version":1,"bindings":[dict(rule,shared=True,
            linux_uid=1014,linux_account="alice",observed_at="today",basis="registered_root")]}))
    monkeypatch.setattr(td,"notebook_memberships",lambda cfg:[{"id":"P","name":"P","members":[{"id":"A","name":"A"}]}])
    monkeypatch.setattr(td,"registry",lambda _:rows)
    outfile = tmp_path/"directory.json"
    td.export(cfg,None,outfile)
    d=json.loads(outfile.read_bytes())
    assert str(path) not in outfile.read_text() and d["roots"]==[] and d["auto_bindings"]==[] and d["accounts"]=={}
    assert d["withheld_roots"]==[hashlib.sha256(("shared\0"+str(path)).encode()).hexdigest()]
    for node in ("101","47"):
        with pytest.raises(ValueError,match="撤回"):
            cli.nearest(path/"src",{"node":node},d)


@pytest.mark.parametrize("case",["withdrawn","missing","private_name","private_acl","marker","module","cwd","script_acl"])
def test_private_boundaries_block_legacy_and_explicit_tracking_once(tmp_path,monkeypatch,capsys,case):
    user=pwd.getpwuid(os.getuid())
    approved=tmp_path/"approved"
    inner=approved/("private" if case=="private_name" else "training")
    inner.mkdir(parents=True)
    approved.chmod(0o755);inner.chmod(0o755)
    script=inner/"entry.py";script.write_text("pass");script.chmod(0o644)
    (inner/cli.BINDING).write_text('{"project_id":"P"}')
    row={"path":str(approved),"node":"101","project_id":"P"}
    d={"version":1,"roots":[row],"projects":[{"id":"P","name":"P","members":[{"id":"M","name":"M"}]}],
       "accounts":{user.pw_name:["M"]},"withheld_roots":[]}
    if case=="withdrawn":
        d["roots"].append(dict(row,path=str(inner)))
        d["withheld_roots"]=[hashlib.sha256(("101\0"+str(inner)).encode()).hexdigest()]
    elif case=="missing":
        d["roots"]=[]
    elif case in ("private_acl","cwd"):
        inner.chmod(0o700)
    elif case in ("marker","module"):
        (inner/"sounex-project.json").write_text('{"visibility":"private"}')
    elif case=="script_acl":
        script.chmod(0o600)
    spec=tmp_path/"site.json";directory=tmp_path/"directory.json"
    directory.write_text(json.dumps(d))
    spec.write_text(json.dumps({"node":"101","directory":str(directory),"tracking_uri":"never-called"}))
    monkeypatch.setattr(cli,"CONFIG",spec)
    monkeypatch.setenv("LAB_MLFLOW_WRAPPED_PID","")
    monkeypatch.chdir(inner if case=="cwd" else approved)
    if case=="cwd":
        script=approved/"entry.py";script.write_text("pass");script.chmod(0o644)
    target=["-m","training.entry"] if case=="module" else [str(script),"xyz"]
    calls=[]
    monkeypatch.setattr(cli.os,"execv",lambda prog,cmd:calls.append(cmd))
    if case != "script_acl":
        with pytest.raises((ValueError,OSError)):
            cli.main(["bind","--root",str(inner),"--project","P","--member","M"])
    cli.main(["run","--root",str(approved),"--project","P","--member","M","--",*target])
    assert len(calls)==1 and "--private-store" in calls[0] and calls[0][calls[0].index("--")+1:]==target
    assert os.environ["LAB_MLFLOW_INTEGRATION"]=="node-private"
    assert "never-called" not in os.environ["MLFLOW_TRACKING_URI"] and "未归档" in capsys.readouterr().err


def test_private_status_is_read_only_and_rejects_redirected_store(tmp_path, isolated_private_workspace, monkeypatch, capsys):
    monkeypatch.setattr(cli,"CONFIG",tmp_path/"absent")
    assert cli.main(["status"])==0
    status=json.loads(capsys.readouterr().out)
    folder=isolated_private_workspace
    assert status["scope"]=="private" and not status["experiment_exists"] and not list(folder.iterdir())
    folder.rmdir()
    folder.symlink_to(tmp_path,target_is_directory=True)
    with pytest.raises(ValueError,match="权限或挂载异常"):
        cli.main(["status","--store","private"])
    assert not (tmp_path/"tracking.sqlite3").exists()


@pytest.mark.parametrize("misconfigured", ["missing_uid","open_uid","open_root","wrong_owner","network_root"])
def test_unprovisioned_or_untrusted_disk_never_uses_home_or_workspace(
        tmp_path,isolated_private_workspace,monkeypatch,capsys,misconfigured):
    folder=isolated_private_workspace
    if misconfigured=="missing_uid":
        folder.rmdir()
    elif misconfigured=="open_uid":
        folder.chmod(0o755)
    elif misconfigured=="open_root":
        folder.parent.chmod(0o777)
    elif misconfigured=="wrong_owner":
        monkeypatch.setattr(cli,"SYSTEM_UID",os.getuid()+1)
    else:
        monkeypatch.setattr(cli,"local_filesystem",lambda _:False)
    monkeypatch.setenv("MLFLOW_TRACKING_URI","http://team.invalid")
    calls=[]
    monkeypatch.setattr(cli.os,"execv",lambda prog,cmd:calls.append(cmd))
    cli.main(["run","--store","private","--","train.py","arg"])
    assert calls==[[sys.executable,"train.py","arg"]] and "自动跟踪不可用" in capsys.readouterr().err
    assert os.environ["MLFLOW_TRACKING_URI"].startswith("sqlite:////dev/null/")
    assert not any(tmp_path.rglob("tracking.sqlite3")) and not (tmp_path/"mlruns").exists()


def test_real_private_mlflow_concurrency_failure_outage_and_notebook(tmp_path,isolated_private_workspace):
    pytest.importorskip("mlflow")
    pytest.importorskip("sqlalchemy")
    project=tmp_path/"unregistered"
    project.mkdir()
    script=project/"train.py"
    tracker=SKILL.parents[3]/"research_weekly/tracking.py"
    script.write_text("import sys, mlflow, runpy\nfrom pathlib import Path\n"
                      "counter=Path('started-'+sys.argv[-1]); counter.write_text(counter.read_text()+'x' if counter.exists() else 'x')\n"
                      "current=mlflow.active_run().info.run_id\n"
                      "with runpy.run_path("+repr(str(tracker))+")['notebook_run']('legacy-project','legacy-member') as existing:\n"
                      " assert existing.info.run_id==current\n mlflow.log_metric('val_mae', 0.25, step=1)\n"
                      "mlflow.log_text('aggregate','results/metric.txt')\n"
                      "raise SystemExit(int(sys.argv[-1]))\n",encoding="utf-8")
    # Invoke the actual entry point and os.execv; only its account-disk base and node
    # configuration are relocated into the fixture. The train script uses native MLflow.
    driver=("import runpy,sys;from pathlib import Path;"
            "ns=runpy.run_path("+repr(str(SKILL))+");m=ns['main'];"
            "import os;area=Path("+repr(str(isolated_private_workspace.parent))+");"
            "m.__globals__.update(PRIVATE_ROOT=area,SYSTEM_UID=os.getuid(),SYSTEM_GID=os.getgid(),"
            "local_filesystem=lambda p:p==area or area in p.parents,"
            "CONFIG=Path("+repr(str(tmp_path/"absent"))+"));sys.exit(m())")
    env={**os.environ,"MLFLOW_TRACKING_URI":"http://127.0.0.1:1","MLFLOW_REGISTRY_URI":"http://127.0.0.1:1",
         "MLFLOW_RUN_ID":"e"*32,"MLFLOW_HTTP_REQUEST_MAX_RETRIES":"0","MLFLOW_DISABLE_TELEMETRY":"true",
         "MLFLOW_DISABLE_AGENT_HINT":"1","DO_NOT_TRACK":"true","PYTHONDONTWRITEBYTECODE":"1"}
    def launch(code):
        return subprocess.Popen([sys.executable,"-c",driver,"run","--",str(script),"--seed","17",str(code)],
                                cwd=project,env=env,stdout=subprocess.PIPE,stderr=subprocess.PIPE,text=True)
    jobs=[(code,launch(code)) for code in (0,7)]
    # A valid team selection with an unavailable endpoint must switch before the program starts.
    fixture_cli=tmp_path/"provisioned_cli.py"
    fixture_cli.write_text(driver)
    outage=subprocess.Popen([sys.executable,str(tracker),"--project","P","--member","M",
                             "--repository",str(project),"--account-fallback",str(fixture_cli),
                             "--",str(script),"--seed","17","3"],
                            cwd=project,env=env,stdout=subprocess.PIPE,stderr=subprocess.PIPE,text=True)
    jobs.append((3,outage))
    ids=set()
    for code,job in jobs:
        _,err=job.communicate(timeout=100)
        assert job.returncode==code and (project/("started-"+str(code))).read_text()=="x",err
        if code==3:
            assert "团队跟踪初始化未获确认" in err
        rid=re.search(r"实验运行 ([0-9a-f]{32})",err)
        assert rid,err
        ids.add(rid[1])
        automatic=isolated_private_workspace/"notebooks"/(rid[1]+".ipynb")
        assert automatic.is_file() and "本节点账号私有实验本" in err,err
        data=json.loads(automatic.read_text())
        assert json.loads(data["cells"][1]["source"])["status"]==("FINISHED" if code==0 else "FAILED")
        automatic.unlink()
        cmd=[sys.executable,"-c",driver,"verify",rid[1],"--save"]
        read=subprocess.run(cmd,cwd=project,env=env,capture_output=True,text=True,check=True)
        record=json.loads(read.stdout)
        assert record["scope"]=="private" and record["status"]==("FINISHED" if code==0 else "FAILED")
        assert record["linux_uid"]==os.getuid() and record["params"]["launch.seed"]=="17"
        assert record["metrics"]=={"val_mae":0.25} and "results/metric.txt" in record["artifacts"]
        note=Path(record["notebook_path"])
        assert note.parent==isolated_private_workspace/"notebooks" and note.stat().st_mode & 0o777==0o600
        assert json.loads(note.read_text())["metadata"]["research"]["run_id"]==rid[1]
        denied=subprocess.run([*cmd,"--output-dir",str(project)],cwd=project,env=env,capture_output=True,text=True)
        assert denied.returncode!=0 and not (project/(rid[1]+".ipynb")).exists()
    folder=isolated_private_workspace
    assert len(ids)==3 and folder.stat().st_mode & 0o777==0o700
    with sqlite3.connect(folder/"tracking.sqlite3") as db:
        assert db.execute("SELECT count(*) FROM runs").fetchone()==(3,)
        assert db.execute("SELECT count(*) FROM tags WHERE key IN ('research.project_id','research.member_id')").fetchone()==(0,)
    assert not (project/"mlruns").exists() and not (project/".lab-mlflow").exists()


class Pages:
    def __init__(self, duplicate=False):
        self.duplicate = duplicate

    def experiment_id(self):
        return "1"

    def request(self, endpoint, fields):
        if endpoint=="runs/get":
            return {"run":{"info":{"run_id":"abc","experiment_id":"1"},
                           "inputs":{"dataset_inputs":[{"dataset":{"digest":"raw123"}}]},
                           "outputs":{"model_outputs":[{"model_id":"model1"}]},
                           "data":{"tags":[{"key":"api_key","value":"private-test"}],
                                   "metrics":[{"key":"diverged","value":float("nan")}]}}}
        if endpoint=="metrics/get-history":
            more="page_token" not in fields or self.duplicate
            return {"metrics":[{"key":fields["metric_key"],"step":1 if more else 2,"value":1.5}],
                    "next_page_token":"page2" if more else ""}
        assert endpoint=="artifacts/list"
        if fields["path"]=="reports":
            return {"files":[{"path":"reports/summary.csv","file_size":28}]}
        return {"files":[{"path":"reports","is_dir":True},{"path":"lab-eln","is_dir":True}]}


def test_appendix_all_metrics_native_fields_and_nested_artifacts():
    record=appendix(Pages(),"abc",["metric"+str(i) for i in range(7)])
    assert len(record["metric_history"])==8
    assert record["run"]["data"]["metrics"][0]["value"]=="nan"
    assert all([p["step"] for p in points]==[1,2] for points in record["metric_history"].values())
    assert record["run"]["outputs"]["model_outputs"][0]["model_id"]=="model1"
    assert record["run"]["inputs"]["dataset_inputs"][0]["dataset"]["digest"]=="raw123"
    assert "private-test" not in str(record)
    assert [row["path"] for row in record["artifacts"]]==["reports","reports/summary.csv"]
    with pytest.raises(TrackingUnavailable):
        appendix(Pages(duplicate=True),"abc",["loss"])
