
import csv, datetime, hashlib, json, os, subprocess, time
from io import StringIO
try:import pwd
except ImportError:pwd=None
errors=[]
# Reading all GPUs on an idle eight-card host can take several seconds.
GPU_QUERY_TIMEOUT = 15
def fail(component, code): errors.append({'component':component,'code':code})
def cpu_ticks():
    with open('/proc/stat') as f: ticks=[int(x) for x in f.readline().split()[1:]]
    return sum(ticks[:8]), ticks[3]+ticks[4]
def numeric(value,scale=1):
    try:return round(float(value.strip())*scale,2)
    except ValueError:return None
def basename(value):
    if not isinstance(value,str) or '\x00' in value:return None
    value=value.replace('\\','/').rstrip('/')
    result=value.rsplit('/',1)[-1].strip()
    return result[:120] if result and not any(ord(c)<32 for c in result) else None
def gpu_job_label(pid,process):
    argv=[]
    try:
        with open(f'/proc/{pid}/cmdline','rb') as stream: raw=stream.read(16385)
        if len(raw)<=16384:argv=[part.decode('utf-8','replace') for part in raw.split(b'\x00') if part]
    except (OSError,PermissionError):pass
    for flag in ('--name','--output-dir'):
        if flag in argv:
            index=argv.index(flag)
            if index+1<len(argv):
                candidate=basename(argv[index+1])
                if candidate and all(c.isalnum() or c in '_.-' for c in candidate):return candidate
    scripts=[basename(arg) for arg in argv if arg.endswith('.py')]
    scripts=[name for name in scripts if name]
    return scripts[0] if scripts else basename(process)
def gpu_processes():
    by_gpu, omitted = {}, {}
    output = subprocess.check_output(['nvidia-smi', '--query-compute-apps=gpu_uuid,pid,process_name,used_memory',
        '--format=csv,noheader,nounits'], universal_newlines=True, stderr=subprocess.DEVNULL, timeout=GPU_QUERY_TIMEOUT)
    for sequence, row in enumerate(csv.reader(StringIO(output))):
        if not row or not row[0].strip():
            continue
        uuid = row[0].strip()
        # The lookup budget is shared by all GPUs on the host.
        if sequence >= 64 or len(row) != 4:
            omitted[uuid] = omitted.get(uuid, 0) + 1
            continue
        try:
            pid = int(row[1])
            process = basename(row[2])
            if not 0 < pid < 2**31 or not process:
                raise ValueError('invalid_process')
            uid = os.stat(f'/proc/{pid}', follow_symlinks=False).st_uid
            try:
                user = pwd.getpwuid(uid).pw_name if pwd else str(uid)
            except KeyError:
                user = str(uid)
        except (OSError, ValueError):
            omitted[uuid] = omitted.get(uuid, 0) + 1
            continue
        by_gpu.setdefault(uuid, []).append({'pid': pid, 'user': user, 'process': process,
            'job': gpu_job_label(pid, process), 'used_memory_bytes': numeric(row[3], 1048576)})
    return by_gpu, omitted

def gpu_readings():
    output = subprocess.check_output(['nvidia-smi', '--query-gpu=index,uuid,name,memory.total,memory.used,utilization.gpu,temperature.gpu',
        '--format=csv,noheader,nounits'], universal_newlines=True, stderr=subprocess.DEVNULL, timeout=GPU_QUERY_TIMEOUT)
    try:
        by_gpu, omitted = gpu_processes()
    except (OSError, subprocess.SubprocessError, UnicodeError, csv.Error):
        fail('gpu', 'processes_unavailable')
        by_gpu = omitted = None
    devices = []
    for row in csv.reader(StringIO(output)):
        if len(row) != 7:
            raise ValueError('invalid_gpu')
        uuid = row[1].strip()
        devices.append({'index': int(row[0]), 'uuid': uuid, 'name': row[2].strip(),
            'memory_total_bytes': numeric(row[3], 1048576), 'memory_used_bytes': numeric(row[4], 1048576),
            'utilization_percent': numeric(row[5]), 'temperature_c': numeric(row[6]),
            'processes': by_gpu.get(uuid, []) if by_gpu is not None else None,
            'processes_omitted': omitted.get(uuid, 0) if omitted is not None else None})
    return devices

cpu={'logical_cores':os.cpu_count(),'model':None,'load_1m':os.getloadavg()[0],'usage_percent':None}
try:
    with open('/proc/cpuinfo') as f:
        for line in f:
            if line.startswith('model name'):
                cpu['model']=line.split(':',1)[1].strip();break
    a=cpu_ticks();time.sleep(.25);b=cpu_ticks()
    cpu['usage_percent']=round(100*(1-(b[1]-a[1])/(b[0]-a[0])),2) if b[0]>a[0] else None
except Exception: fail('cpu','unavailable')
memory={}
try:
    with open('/proc/meminfo') as f: data={line.split(':',1)[0]:int(line.split()[1])*1024 for line in f}
    total=data['MemTotal'];available=data.get('MemAvailable')
    memory={'total_bytes':total,'available_bytes':available,'used_percent':round(100*(1-available/total),2) if available is not None else None}
except Exception: fail('memory','unavailable')
gpus=None
try:
    gpus=gpu_readings()
except Exception: fail('gpu','unavailable')
disks=[]
try:
    with open('/proc/self/mountinfo') as f:
        mounted={line.split()[4]:line.split(' - ',1)[1].split()[:2] for line in f}
    for path in ('/','/data','/data/share','/data/share_cold'):
        if path not in mounted:continue
        try:
            info=os.statvfs(path);total=info.f_blocks*info.f_frsize;available=info.f_bavail*info.f_frsize
            free=info.f_bfree*info.f_frsize
            filesystem,source=mounted[path]
            identity=hashlib.sha256((filesystem+':'+source).encode()).hexdigest()[:24] if filesystem.startswith('nfs') else None
            disks.append({'mount':path,'filesystem':filesystem,'storage_id':identity,'total_bytes':total,
                          'used_bytes':total-free,'reserved_bytes':max(0,free-available),
                          'available_bytes':available,'used_percent':round(100*(1-available/total),2) if total else None})
        except Exception:fail('disk','unavailable')
except Exception:fail('disk','unavailable')
print(json.dumps({'observed_at':datetime.datetime.now(datetime.timezone.utc).isoformat(),'cpu':cpu,'memory':memory,'gpus':gpus,'disks':disks,'errors':errors}))
