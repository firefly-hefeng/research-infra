"""Bind a checkout and run its training with the shared laboratory tracking server."""
import argparse
import fcntl
from functools import lru_cache
import hashlib
from importlib.machinery import PathFinder
import json
import os
import pwd
import re
import runpy
import stat
import sys
import tempfile
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.parse import quote, urlencode
from urllib.request import Request, urlopen

CONFIG = Path("/etc/lab-mlflow.json")
BINDING = ".research-notebook.json"
BASE = "https://rmp.wuwangwo.top/progress"
GUIDANCE = """<!-- lab-mlflow:v1 -->
## 团队实验记录

本项目已接入团队 MLflow。新增或修改训练、评估及作业入口时，读取 /opt/lab-mlflow/SKILL.md，沿用项目已接好的训练命令，在实际计算处记录自定义指标，并按 Run ID 核对成员实验本。项目编号见 .research-notebook.json，成员归属按实际运行账号核对。
"""


def persist_guidance(root):
    path = root/"AGENTS.md"
    marker = GUIDANCE.splitlines()[0].encode()
    if path.is_file() and marker in path.read_bytes():
        return
    fd = os.open(path,os.O_RDWR | os.O_CREAT | os.O_APPEND | os.O_NOFOLLOW,0o644)
    with os.fdopen(fd,"a+b") as stream:
        fcntl.flock(stream,fcntl.LOCK_EX)
        stream.seek(0)
        existing = stream.read()
        if marker not in existing:
            stream.write((b"\n\n" if existing else b"")+GUIDANCE.encode())
            stream.flush()
            os.fsync(stream.fileno())


def api(uri, endpoint, fields, post=False):
    url = uri + "/api/2.0/mlflow/" + endpoint
    data = json.dumps(fields).encode() if post else None
    if not post:
        url += "?" + urlencode(fields)
    with urlopen(Request(url, data=data, headers={"Content-Type": "application/json"}), timeout=12) as res:
        return json.load(res)


def experiment(uri, name, enroll=False):
    def lookup():
        try:
            return api(uri, "experiments/get-by-name", {"experiment_name": name})["experiment"]
        except HTTPError as exc:
            if exc.code not in (400, 404) or json.load(exc).get("error_code") != "RESOURCE_DOES_NOT_EXIST":
                raise
    exp = lookup()
    if exp is None and enroll:
        try:
            api(uri, "experiments/create", {"name": name, "tags": [{"key":"research.integration","value":"lab-mlflow/v1"}]}, True)
        except HTTPError as exc:
            if json.load(exc).get("error_code") != "RESOURCE_ALREADY_EXISTS":
                raise
        exp = lookup()
    if exp and exp.get("lifecycle_stage") != "active":
        raise ValueError("团队实验已归档，请核对项目。")
    return exp


def once(path, value):
    """Publish a new binding atomically; concurrent users cannot replace each other's selection."""
    def check():
        existing = json.loads(path.read_text(encoding="utf-8"))
        if not all(existing.get(k) == v for k, v in value.items()):
            raise ValueError("已有绑定与本次选择冲突：" + str(path))
    if path.exists():
        check()
        return
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as f:
        tmp = Path(f.name)
        try:
            f.write((json.dumps(value, ensure_ascii=False, indent=2) + "\n").encode())
            f.flush()
            os.fchmod(f.fileno(), 0o644 if path.name == BINDING else 0o600)
        except BaseException:
            tmp.unlink()
            raise
    try:
        try:
            os.link(tmp, path)
        except FileExistsError:
            check()
    finally:
        tmp.unlink()


def nearest(root, spec, directory):
    ancestors = (root, *root.parents)
    keys = []
    withheld = set(directory.get("withheld_roots", ()))
    for parent in ancestors:
        scope = "shared" if Path("/data/share/public") in parent.parents else spec["node"]
        key = hashlib.sha256((scope+"\0"+str(parent)).encode()).hexdigest()
        if key in withheld:
            raise ValueError("此目录的团队共享权限已撤回。")
        keys.append((scope,key))
    reviewed = {}
    for row in directory["roots"]:
        if row["node"] == spec["node"]:
            reviewed.setdefault(Path(row["path"]),set()).add(row["project_id"])
    observed = {}
    for row in directory.get("auto_bindings", ()):
        if row["scope"] in ("shared",spec["node"]):
            observed.setdefault((row["scope"],row["path_hash"]),[]).append(row)
    for parent,(scope,key) in zip(ancestors,keys):
        rows = observed.get((scope,key), [])
        ids = reviewed.get(parent,set()) | {r["project_id"] for r in rows}
        if ids:
            return parent,ids,rows
    return None,set(),[]


def runtime_file(name):
    code = Path(__file__).resolve()
    target = code.with_name(name)
    if not target.is_file() and code.parents[2].name == "skills":
        target = code.parents[3] / "research_weekly" / name
    return target


@lru_cache(maxsize=1)
def access_policy():
    return runpy.run_path(str(runtime_file("team_access.py")))


def check_location(path, spec, directory, *, expected=None, filename=None):
    match,_,_ = nearest(path,spec,directory)
    if not match or (expected is not None and match != expected):
        raise ValueError("当前节点没有该训练位置的可核实项目归属。")
    access = access_policy()
    fd = access["open_team_root"](match)
    try:
        for part in path.relative_to(match).parts:
            if not access["team_name"](part):
                raise PermissionError("训练目录含受限项目边界")
            child = os.open(part,os.O_DIRECTORY | os.O_RDONLY | os.O_NOFOLLOW,dir_fd=fd)
            os.close(fd)
            fd = child
            if not access["shared_directory"](fd):
                raise PermissionError("训练目录未对团队开放")
        if filename:
            os.close(access["open_team_file"](fd,filename))
    finally:
        os.close(fd)
    return match


def target_script(command):
    if command[0] != "-m":
        return Path(command[0]).absolute()
    # Match python -m without importing the member's package during preflight.
    parts = command[1].split(".")
    search = [str(Path.cwd()),*sys.path[1:]]
    for index,part in enumerate(parts):
        if not part.isidentifier():
            raise ValueError("无法核对 Python 模块入口")
        found = PathFinder.find_spec(".".join(parts[:index+1]),search)
        if found is None:
            raise ValueError("无法定位本次训练模块")
        search = found.submodule_search_locations
        if search is None and index+1 < len(parts):
            raise ValueError("无法定位本次训练包")
    if search is not None:
        found = PathFinder.find_spec(command[1]+".__main__",search)
    if found is None or not found.origin:
        raise ValueError("无法核对本次训练模块的文件")
    return Path(found.origin).absolute()


def resolve(root, spec, directory, user, identity_file, project=None, member=None, *, linux_uid=None):
    saved = root / BINDING
    matched_root,inferred,observed = nearest(root,spec,directory)
    if matched_root is None:
        raise ValueError("当前节点没有该目录的已发布团队归属。")
    previous = None
    if os.path.lexists(saved):
        with os.fdopen(os.open(saved,os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK),'rb') as marker:
            info = os.fstat(marker.fileno())
            if not stat.S_ISREG(info.st_mode) or info.st_size > 4096:
                raise ValueError("本地绑定文件无效。")
            previous = json.loads(marker.read(4097)).get("project_id")
    if previous and project and previous != project:
        raise ValueError("此项目目录已绑定 " + previous + "。请核对所选目录。")
    ids = set(directory["accounts"].get(user, []))
    shared = user in spec.get("shared_accounts", [])
    discovered = [row for row in observed if row["basis"] != "registered_root"]
    local = [r for r in (discovered or observed) if r["account"] == user and r["uid"] == linux_uid]
    if discovered:
        if (not local or matched_root.stat().st_uid != linux_uid
                or (local[0]["scope"]!="shared" and not (matched_root/"sounex-project.json").is_file())):
            raise ValueError("当前 Linux 身份、目录归属或共享声明与已发布的项目依据不符。")
        try:
            check_location(root,spec,directory)
        except OSError as exc:
            raise ValueError("项目目录的团队权限已变化。") from exc
    if observed and not shared and not local:
        raise ValueError("当前 Linux 登录名和 UID 与该目录的已发布归属不符。")
    if local:
        ids.update(r["member_id"] for r in local)
    # A human may use a shared login. Keep explicit identity per agent/session in that case.
    if not ids and not shared:
        raise ValueError("本 Linux 账号尚无可核对的团队成员归属。")
    remembered = None
    if identity_file.exists() and not shared:
        remembered = json.loads(identity_file.read_text(encoding="utf-8")).get("member_id")
    member = member or (None if shared else remembered or (next(iter(ids)) if len(ids) == 1 else None))
    if ids and member and member not in ids and (not shared or discovered):
        raise ValueError("选择的成员与已登记 Linux 账号不符。")
    projects = {p["id"]: p for p in directory["projects"]}
    chosen = project or previous or (next(iter(inferred)) if len(inferred) == 1 else None)
    if chosen and inferred and chosen not in inferred:
        raise ValueError("所选项目与本节点最近的已发布目录归属不一致。")
    if chosen and chosen.startswith("auto-") and not observed:
        raise ValueError("本节点当前没有该候选目录的有效归属。")
    if not chosen:
        options = [p["id"]+" "+p["name"] for p in projects.values() if
                   (not inferred or p["id"] in inferred) and (not member or member in {m["id"] for m in p["members"]})]
        raise ValueError("请选择 --project；可选项目：\n" + "\n".join(options))
    if chosen not in projects:
        raise ValueError("项目未在团队登记：" + chosen)
    roster = {m["id"]:m["name"] for m in projects[chosen]["members"]}
    if not member or member not in roster:
        raise ValueError("请按实际身份核对 --member；项目成员：" + json.dumps(roster, ensure_ascii=False))
    if (discovered or observed and not shared) and not any(
            (row["project_id"],row["member_id"]) == (chosen,member) for row in local):
        raise ValueError("最近的目录未发布所选项目与成员的共同归属。")
    return chosen, member


def track_entrypoint(file, project_root=None):
    """At an existing __main__ boundary, enter tracking once without changing its public command."""
    if os.environ.get("LAB_MLFLOW_WRAPPED_PID") == str(os.getpid()):
        return
    script = Path(file).absolute()
    root = Path(project_root).absolute() if project_root else script.parent
    module = getattr(getattr(sys.modules.get("__main__"),"__spec__",None),"name",None)
    target = ["-m",module] if module else [str(script)]
    os.execv(sys.executable,[sys.executable,str(Path(__file__).resolve()),"run","--root",str(root),"--",*target,*sys.argv[1:]])


def main(argv=None):
    args = list(sys.argv[1:] if argv is None else argv)
    sep = args.index("--") if "--" in args else len(args)
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("status","bind","run","verify"))
    parser.add_argument("run_id", nargs="?")
    parser.add_argument("--root")
    parser.add_argument("--project")
    parser.add_argument("--member", default=os.getenv("LAB_MLFLOW_MEMBER"))
    parser.add_argument("--save", action="store_true")
    parser.add_argument("--output-dir", help="Save the verified notebook to a writable personal directory")
    opts = parser.parse_args(args[:sep])
    command = args[sep+1:]
    if opts.action == "run" and (not command or (command[0].startswith("-") and
                              (command[0]!="-m" or len(command)<2))):
        raise ValueError("在 -- 后给出训练脚本或 -m 模块。")
    try:
        if opts.action == "run" and sys.version_info < (3, 10):
            raise ValueError("当前训练解释器为 Python " + sys.version.split()[0] +
                             "；团队 MLflow 3.18.0 需要 Python 3.10 或更高版本。")
        spec = json.loads(CONFIG.read_text())
        directory = json.loads(Path(spec["directory"]).read_bytes())
        if directory.get("version") != 1:
            raise ValueError("无法识别团队项目目录。")
        script = target_script(command) if opts.action == "run" else None
        root = Path(opts.root).absolute() if opts.root else (script.parent if script else Path.cwd())
        matched_root = check_location(root,spec,directory)
        if script is not None:
            check_location(script.parent,spec,directory,expected=matched_root,filename=script.name)
            cwd = Path.cwd()
            if nearest(cwd,spec,directory)[0] is not None or any(
                    base in cwd.parents and len(cwd.relative_to(base).parts)>=2
                    for base in (Path("/data/users"),Path("/data/share/public"))):
                check_location(cwd,spec,directory,expected=matched_root)
        if not opts.root or opts.action == "run":
            root = next((p for p in (root,*root.parents) if (p/BINDING).exists() or p==matched_root),root)
        user = pwd.getpwuid(os.getuid())
        identity = Path(user.pw_dir)/".config"/"lab-mlflow"/"member.json"
        pid,uid = resolve(root,spec,directory,user.pw_name,identity,opts.project,opts.member,linux_uid=user.pw_uid)
        bound = (root/BINDING).is_file()
        if opts.action == "run":
            launcher = runtime_file("tracking.py")
            if not launcher.is_file():
                raise ValueError("当前安装缺少训练跟踪器 tracking.py。")
    except (OSError, ValueError, KeyError, TypeError) as exc:
        if opts.action != "run":
            raise
        print("未归档到团队实验本，原命令继续执行一次："+str(exc).splitlines()[0],file=sys.stderr,flush=True)
        os.environ["LAB_MLFLOW_WRAPPED_PID"] = str(os.getpid())
        os.execv(sys.executable,[sys.executable,*command])
        return 0
    uri = spec["tracking_uri"]
    name = "research/" + pid + "/" + uid
    book = BASE + "/#notebooks?" + urlencode({"project":pid,"member":uid})
    if opts.action == "bind":
        exp = experiment(uri,name,True)
        if not exp:
            raise ValueError("平台未确认已建立实验。")
        if opts.member and user.pw_name not in spec.get("shared_accounts", []):
            identity.parent.mkdir(parents=True,exist_ok=True,mode=0o700)
            once(identity, {"member_id":uid})
        once(root/BINDING, {"project_id":pid})
        try:
            persist_guidance(root)
        except PermissionError:
            print("项目已绑定；当前账号无法更新 AGENTS.md，请在项目可写入口保留接入约定。",file=sys.stderr)
        print("已绑定", name, book)
    elif opts.action == "status":
        exp = experiment(uri,name)
        print(json.dumps({"checkout":str(root),"project":pid,"member":uid,"tracking_uri":uri,
                          "bound":bound,"automatic":matched_root is not None,"experiment_exists":bool(exp),"notebook":book},ensure_ascii=False))
    elif opts.action == "run":
        os.environ.update(MLFLOW_TRACKING_URI=uri, LAB_MLFLOW_INTEGRATION="lab-mlflow/v1",
                          LAB_MLFLOW_WRAPPED_PID=str(os.getpid()))
        os.execv(sys.executable, [sys.executable,str(launcher),"--project",pid,"--member",uid,"--repository",str(root),"--",*command])
    else:
        rid = opts.run_id or ""
        if not re.fullmatch("[a-f0-9]{32}", rid):
            raise ValueError("verify 需要真实 Run ID。")
        exp = experiment(uri,name)
        run = api(uri,"runs/get",{"run_id":rid})["run"]
        tags = {r["key"]:r["value"] for r in run["data"].get("tags",[])}
        if not exp or run["info"]["experiment_id"] != exp["experiment_id"] or (tags.get("research.project_id"),tags.get("research.member_id"))!=(pid,uid):
            raise ValueError("运行与当前绑定不符。")
        print("运行已识别",rid,run["info"]["status"],[m["key"] for m in run["data"].get("metrics",[])])
        print(BASE+"/api/notebooks/"+pid+"/"+uid+"/notebook.ipynb?run="+rid)
        route = "get-artifact?" + urlencode({"run_id":rid,"path":"lab-eln/record.ipynb"})
        try:
            with urlopen(uri+"/"+route,timeout=20) as res:
                blob = res.read()
                doc = json.loads(blob)
        except HTTPError as exc:
            reason = exc.read(8000).decode(errors="replace").lower()
            if exc.code != 404 and not any(s in reason for s in ("no such file","not found","resource_does_not_exist","does not exist")):
                raise
            print("管理端实验本尚未发布；稍后再执行 verify。")
            return 3
        meta = doc["metadata"]["research"]
        if (meta["project_id"],meta["member_id"],meta.get("run_id"))!=(pid,uid,rid):
            raise ValueError("实验本来源与运行不符。")
        print("管理端实验本已生成",meta["generated_at"])
        if opts.save or opts.output_dir:
            location = Path(opts.output_dir) if opts.output_dir else root/".lab-mlflow"/"notebooks"
            dest = location/(rid+".ipynb")
            dest.parent.mkdir(mode=0o700,parents=True,exist_ok=True)
            with tempfile.NamedTemporaryFile(dir=dest.parent,delete=False) as f:
                f.write(blob)
            os.replace(f.name,dest)
            print(dest)
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except (OSError,ValueError,KeyError,URLError) as exc:
        sys.exit(str(exc))
