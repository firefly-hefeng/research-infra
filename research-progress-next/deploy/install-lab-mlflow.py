"""Install the shared lab-mlflow skill and its restricted, socket-activated 47-to-101 link."""
import argparse
import base64
import hashlib
import ipaddress
import json
import os
from pathlib import Path
import pwd
import re
import stat
import subprocess
import sys
import tempfile

DEST = Path("/opt/lab-mlflow")
REMOTE = "lab-mlflow-link"
LINK_HOME = Path("/var/lib") / REMOTE
CONFIG = Path("/etc/lab-mlflow.json")
UNIT = Path("/etc/systemd/system")
SHARED = Path("/data/share/public/rmp/lab-mlflow")
PRIVATE_ROOT = Path("/data/services/lab-mlflow-private")
PYTHON = "/data/services/miniforge3/bin/python"
DISCOVERY = (".agents/skills", ".codex/skills", ".claude/skills")


def put(path, content, mode=0o644, owner=None):
    path.parent.mkdir(parents=True, exist_ok=True)
    if path.is_symlink():
        raise ValueError("Unexpected existing symlink: " + str(path))
    if path.exists() and path.read_bytes() == content:
        return
    with tempfile.NamedTemporaryFile(dir=path.parent,delete=False) as f:
        tmp = Path(f.name)
        try:
            f.write(content)
            f.flush()
            if owner:
                os.fchown(f.fileno(),owner.pw_uid,owner.pw_gid)
            os.fchmod(f.fileno(), mode)
            os.fsync(f.fileno())
        except BaseException:
            tmp.unlink()
            raise
    try:
        os.replace(tmp,path)
    finally:
        if tmp.exists():tmp.unlink()


def invoke(*args):
    subprocess.run(args,check=True)


def discover(home):
    for sub in DISCOVERY:
        directory = Path(home)/sub
        directory.mkdir(parents=True,exist_ok=True,mode=0o755)
        target = directory/"lab-mlflow"
        if target.is_symlink() and target.resolve()==DEST:
            continue
        if os.path.lexists(str(target)):
            raise ValueError("Skill name already in use: " + str(target))
        target.symlink_to(DEST,target_is_directory=True)


def training_users():
    return [u for u in pwd.getpwall() if 1000 <= u.pw_uid < 65534
            and not u.pw_shell.endswith(("false", "nologin"))
            and (Path("/data/users", u.pw_name).is_dir() or u.pw_name == "rmp")]


def provision_private():
    """Prepare UID-owned work areas on the local data disk, outside shared ACL jobs."""
    parent = PRIVATE_ROOT.parent
    if os.geteuid() != 0 or parent.resolve(strict=True) != parent:
        raise ValueError("Expected root and the canonical service directory")
    for ancestor in (parent, *parent.parents):
        info = ancestor.stat()
        if info.st_uid != 0 or info.st_mode & 0o022:
            raise ValueError("Unsafe private-store ancestor: " + str(ancestor))
    mount = subprocess.check_output(["findmnt", "-nr", "-T", str(parent), "-o", "TARGET,FSTYPE"],
                                    universal_newlines=True).strip().split()
    if len(mount) != 2 or mount[0] != "/data" or mount[1] not in {"ext4", "xfs", "btrfs", "zfs"}:
        raise ValueError("Expected a mounted local /data disk")
    if not os.path.lexists(PRIVATE_ROOT):
        PRIVATE_ROOT.mkdir(mode=0o711)
        PRIVATE_ROOT.chmod(0o711)
    info = PRIVATE_ROOT.lstat()
    if (not stat.S_ISDIR(info.st_mode) or (info.st_uid, info.st_gid) != (0, 0)
            or stat.S_IMODE(info.st_mode) != 0o711
            or "system.posix_acl_default" in os.listxattr(PRIVATE_ROOT)
            or "system.posix_acl_access" in os.listxattr(PRIVATE_ROOT)):
        raise ValueError("Unexpected ownership, permissions or ACL on " + str(PRIVATE_ROOT))
    accounts = training_users()
    for user in accounts:
        target = PRIVATE_ROOT / str(user.pw_uid)
        if not os.path.lexists(target):
            target.mkdir(mode=0o700)
            os.chown(target, user.pw_uid, user.pw_gid)
        info = target.lstat()
        if (not stat.S_ISDIR(info.st_mode) or (info.st_uid, info.st_gid) != (user.pw_uid, user.pw_gid)
                or stat.S_IMODE(info.st_mode) != 0o700 or target.stat().st_dev != PRIVATE_ROOT.stat().st_dev):
            raise ValueError("Unexpected ownership, permissions or mount on " + str(target))
    return len(accounts)


def install(node, source):
    provision_private()
    skill = source/"skills"/"lab-mlflow"
    put(DEST/"SKILL.md",(skill/"SKILL.md").read_bytes())
    put(DEST/"scripts"/"lab_mlflow.py",(skill/"scripts/lab_mlflow.py").read_bytes())
    put(DEST/"scripts"/"tracking.py",(source/"research_weekly/tracking.py").read_bytes())
    put(DEST/"scripts"/"team_access.py",(source/"research_weekly/team_access.py").read_bytes())
    cli = Path("/usr/local/bin/lab-mlflow")
    if cli.exists() and b"# RMP managed lab-mlflow" not in cli.read_bytes():
        raise ValueError("Unrelated command exists: " + str(cli))
    put(cli, ("#!/bin/sh\n# RMP managed lab-mlflow\nif [ \"$1\" = run ]; then\n"
              "  exec python /opt/lab-mlflow/scripts/lab_mlflow.py \"$@\"\nfi\n"
              "exec "+PYTHON+" /opt/lab-mlflow/scripts/lab_mlflow.py \"$@\"\n").encode(),0o755)
    spec = {"node":node,"directory":str(SHARED/"directory.json"),"tracking_uri":"http://127.0.0.1:5050",
            "shared_accounts":["root","rmp"]}
    put(CONFIG,(json.dumps(spec,indent=2)+"\n").encode())
    # Never follow paths in home directories with the installer's root privileges.
    code = "import sys;from pathlib import Path;import os;DEST=Path('/opt/lab-mlflow');DISCOVERY="+repr(DISCOVERY)+"\n"
    import inspect
    code += inspect.getsource(discover)+"\ndiscover(sys.argv[1])"
    users = []
    for u in training_users():
        invoke("runuser","-u",u.pw_name,"--","/usr/bin/python3","-c",code,u.pw_dir)
        users.append(u.pw_name)
    discover("/etc/skel")
    if node=="101":
        invoke("runuser","-u","rmp","--","mkdir","-p","-m","0755",str(SHARED))
        dropin=UNIT/"research-notebook-import.service.d"/"40-lab-mlflow-directory.conf"
        put(dropin,("[Service]\nReadWritePaths="+str(SHARED)+"\nExecStartPre=/usr/bin/env "+chr(36)+"{OBS_PYTHON} -m research_weekly.training_directory --config "+chr(36)+"{OBS_CONFIG} --registry "+chr(36)+"{OBS_REGISTRY} --output "+str(SHARED/"directory.json")+"\n").encode())
        invoke("systemctl","daemon-reload")
    print(json.dumps({"node":node,"accounts":users,"skill":str(DEST)}))


def service_user():
    try:
        user = pwd.getpwnam(REMOTE)
    except KeyError:
        invoke("useradd","--system","--user-group","--home-dir",str(LINK_HOME),"--create-home","--shell","/bin/sh",REMOTE)
        user = pwd.getpwnam(REMOTE)
    if user.pw_dir != str(LINK_HOME) or user.pw_uid >= 1000:
        raise ValueError("Unexpected transport account")
    return user


def key(text):
    parts=text.split()
    if len(parts)<2 or parts[0]!="ssh-ed25519" or len(base64.b64decode(parts[1],validate=True))!=51:
        raise ValueError("Expected ed25519 public key")
    return " ".join(parts[:2])


def prepare():
    service_user()
    f=LINK_HOME/"id_ed25519"
    if not f.exists():
        invoke("runuser","-u",REMOTE,"--","ssh-keygen","-q","-t","ed25519","-N","","-f",str(f))
    print(key(Path(str(f)+".pub").read_text()))


def authorize(address, public):
    user=service_user()
    directory=LINK_HOME/".ssh"
    directory.mkdir(mode=0o700,exist_ok=True)
    os.chown(str(directory),user.pw_uid,user.pw_gid)
    line='from="'+str(ipaddress.IPv4Address(address))+'",restrict,command="/bin/socat STDIO TCP4:127.0.0.1:5050" '+key(public)+' lab-mlflow\n'
    target=directory/"authorized_keys"
    if target.exists() and target.read_text()!=line:
        raise ValueError("Transport key differs; verify the peer before rotation")
    put(target,line.encode(),0o600,user)


def activate(address, public):
    address=str(ipaddress.IPv4Address(address))
    user=service_user()
    put(LINK_HOME/"known_hosts",(address+" "+key(public)+"\n").encode(),0o600,user)
    put(UNIT/"lab-mlflow-link.socket",b"[Unit]\nDescription=Team MLflow on local loopback\n[Socket]\nListenStream=127.0.0.1:5050\nAccept=yes\nMaxConnections=256\nTriggerLimitIntervalSec=0\n[Install]\nWantedBy=sockets.target\n")
    cmd=("/usr/bin/ssh -F /dev/null -T -a -x -o BatchMode=yes -o ConnectTimeout=6 -o ServerAliveInterval=20 -o ServerAliveCountMax=3"
         " -o StrictHostKeyChecking=yes -o UserKnownHostsFile="+str(LINK_HOME/"known_hosts")+" -o IdentitiesOnly=yes"
         " -i "+str(LINK_HOME/"id_ed25519")+" "+REMOTE+"@"+address)
    put(UNIT/"lab-mlflow-link@.service",("[Unit]\nDescription=Restricted team MLflow connection\n[Service]\nUser="+REMOTE+"\nExecStart="+cmd+"\nStandardInput=socket\nStandardOutput=socket\nStandardError=journal\nNoNewPrivileges=true\nPrivateTmp=true\nProtectSystem=strict\nProtectHome=true\n").encode())
    invoke("systemctl","daemon-reload")
    invoke("systemctl","enable","--now","lab-mlflow-link.socket")


if __name__=="__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    sub=parser.add_subparsers(dest="action")
    install_cmd=sub.add_parser("install")
    install_cmd.add_argument("--node",choices=["101","47"],required=True)
    install_cmd.add_argument("--source",type=Path,required=True)
    sub.add_parser("provision-private", help="Prepare isolated data-disk storage for current local training accounts")
    sub.add_parser("prepare-peer")
    for mode in ("authorize-peer","activate-peer"):
        c=sub.add_parser(mode);c.add_argument("--address",required=True);c.add_argument("--public-key",required=True)
    args=parser.parse_args()
    if args.action=="install":install(args.node,args.source)
    elif args.action=="provision-private":print(json.dumps({"accounts":provision_private(),"root":str(PRIVATE_ROOT)}))
    elif args.action=="prepare-peer":prepare()
    elif args.action=="authorize-peer":authorize(args.address,args.public_key)
    elif args.action=="activate-peer":activate(args.address,args.public_key)
    else:parser.error("Choose an installation operation")
