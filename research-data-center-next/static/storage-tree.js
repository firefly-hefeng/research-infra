/* Saved metadata only; complete scans run in the resumable background queue. */
(() => {
  const $ = id => document.getElementById(id);
  if (!$('storage-panel')) return;
  const labels = {complete:'已扫描', partial:'有读取异常', limited:'上次未扫完', unscanned:'未扫描', summary_only:'只有概要', missing:'路径不存在', unreadable:'无法读取', link:'软链接 · 不跟随', hardlink:'硬链接 · 已去重', file:'已记录', special:'特殊文件', mount_boundary:'跨挂载 · 未扫描', not_directory:'不是目录', changed:'目录在扫描期间被替换'};
  const esc = value => String(value ?? '').replace(/[&<>"']/g, c => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
  const bytes = n => { if (n == null || !Number.isFinite(n) || n<0) return '待核实'; if (!n) return '0 B'; const k=Math.min(5,Math.max(0,Math.floor(Math.log(n)/Math.log(1024)))); return `${(n/1024**k).toFixed(k ? 1 : 0)} ${['B','KiB','MiB','GiB','TiB','PiB'][k]}`; };
  const date = s => s ? new Date(s).toLocaleString('zh-CN',{timeZone:'Asia/Shanghai',hour12:false}) : '暂无记录';
  const badge = status => `<span class="storage-status ${['complete','file','hardlink'].includes(status)?'':'warn'}">${esc(labels[status] || status)}</span>`;
  let roots=[], chosen='', rel='', page=1, view=null, generation=0, timer=null;
  let directoryRequest, rootsRequest, refreshing=false, capacityAt=0, searchTimer;
  const active = () => !$('storage-panel').hidden && location.hash==='#servers' && !document.hidden;
  function schedule() {
    clearTimeout(timer);
    if (active()) timer=setTimeout(refresh, ['queued','running'].includes(view?.job?.status)?4000:30000);
  }
  function stop() {
    clearTimeout(timer); clearTimeout(searchTimer); ++generation;
    directoryRequest?.abort(); rootsRequest?.abort();
    document.querySelector('.storage-browser').setAttribute('aria-busy','false');
  }
  async function api(path, options={}) {
    const controller=new AbortController(), abort=()=>controller.abort();
    options.signal?.addEventListener('abort',abort,{once:true});
    if(options.signal?.aborted) controller.abort();
    let timedOut=false;
    const timeout=setTimeout(()=>{timedOut=true;controller.abort();},12000);
    try {
      const response = await fetch(path, {credentials:'same-origin',cache:'no-store',...options,signal:controller.signal});
      if(response.status===401 || response.status===403) throw new Error('登录已失效或没有读取权限，请重新登录。');
      if(!(response.headers.get('content-type')||'').includes('application/json')) throw new Error('服务暂未返回目录数据，请稍后刷新。');
      const result = await response.json();
      if (!response.ok) throw new Error(result.error?.message || '读取失败，请稍后重试');
      return result;
    } catch(error) {if(timedOut) throw new Error('读取超时，保留上次结果；可点击刷新重试。'); throw error;}
    finally {clearTimeout(timeout);options.signal?.removeEventListener('abort',abort);}
  }
  function tabs(storage) {
    $('storage-panel').hidden=!storage; $('server-compute-panel').hidden=storage;
    $('server-storage-tab').setAttribute('aria-pressed',String(storage));
    $('server-compute-tab').setAttribute('aria-pressed',String(!storage));
    const url = new URL(location.href); storage ? url.searchParams.set('storage','1') : url.searchParams.delete('storage');
    history.replaceState(null,'',url);
    if (!storage) stop();
    else refresh();
  }
  function renderRoots() {
    const node=$('storage-node').value, q=$('storage-root-search').value.toLowerCase();
    const items=roots.filter(r => (!node || (node==='shared' ? r.shared : !r.shared && r.node===node)) && `${r.path} ${(r.projects||[]).join(' ')}`.toLowerCase().includes(q));
    $('storage-root-count').textContent=`${items.length} 个已登记目录 · 容量不相加`;
    $('storage-root-list').innerHTML=items.map(r=>`<button class="storage-root" type="button" data-root="${esc(r.id)}" aria-current="${r.id===chosen}"><strong>${esc(r.path.split('/').filter(Boolean).pop())}</strong><small>${esc(r.shared?'共享盘':r.node+' 服务器')} · ${esc(bytes(r.disk_bytes))} · ${esc(r.job?.mode==='full' && ['queued','running'].includes(r.job.status)?(r.job.status==='queued'?'等待完整扫描':'正在完整扫描'):labels[r.status]||r.status)}</small><small>${esc(r.path)}</small></button>`).join('') || '<p class="storage-small">没有符合条件的登记目录。</p>';
  }
  function renderCapacity(payload) {
    if(!Array.isArray(payload?.servers)) {$('storage-capacity-status').textContent='容量快照格式不完整，保留上次结果。';return;}
    const disks=new Map();
    for(const server of payload.servers || []) for(const disk of server.disks || []) {
      const network=/^nfs/.test(disk.filesystem || '');
      // Only an observed mount identity permits merging observations across machines.
      const key=network && disk.storage_id ? disk.storage_id : `${server.id}:${disk.mount}`;
      const previous=disks.get(key), nodes=[...(previous?.nodes || []), server.name || server.id];
      if(previous && Date.parse(previous.observed_at)>Date.parse(server.observed_at)) {previous.nodes=nodes;continue;}
      disks.set(key,{...disk,nodes,network,observed_at:server.observed_at,stale:server.stale});
    }
    if(!disks.size) {$('storage-capacity-status').textContent='暂时没有磁盘容量快照；目录明细仍可查看。';return;}
    const renderDisk=d=>{
      const valid=Number.isFinite(d.total_bytes) && d.total_bytes>0 && Number.isFinite(d.available_bytes) && d.available_bytes>=0 && d.available_bytes<=d.total_bytes;
      const occupied=valid?d.total_bytes-d.available_bytes:null, percent=valid?100*occupied/d.total_bytes:0;
      const measured=Number.isFinite(d.used_bytes) && d.used_bytes>=0 && d.used_bytes<=occupied;
      const title=d.mount==='/data/share'?'共享数据盘':d.mount==='/data/share_cold'?'冷存储':d.mount==='/data'?'本地数据盘':'系统盘';
      return `<article class="storage-disk ${percent>=90?'is-full':''}"><div class="storage-disk-title"><h5>${esc(title)}</h5><span>${esc(d.filesystem || '未知文件系统')}</span></div><div class="storage-disk-body"><div class="storage-battery" role="img" aria-label="${valid?'占用 '+percent.toFixed(1)+'%':'容量未提供'}"><svg viewBox="0 0 60 90" preserveAspectRatio="none" aria-hidden="true"><rect x="0" y="${(90*(1-percent/100)).toFixed(2)}" width="60" height="${(90*percent/100).toFixed(2)}"/></svg><strong>${valid?percent.toFixed(1)+'%':'—'}</strong></div><dl><div><dt>可用</dt><dd>${valid?esc(bytes(d.available_bytes)):'—'}</dd></div><div><dt>${measured?'已用':'占用'}</dt><dd>${valid?esc(bytes(measured?d.used_bytes:occupied)):'—'}</dd></div><div><dt>总容量</dt><dd>${valid?esc(bytes(d.total_bytes)):'不适用'}</dd></div>${measured && d.reserved_bytes>0?`<div><dt>系统保留</dt><dd>${esc(bytes(d.reserved_bytes))}</dd></div>`:''}</dl></div><p><code>${esc(d.mount)}</code><br>${esc(d.nodes.join(' · '))}</p><small>${d.capacity_note==='object_storage_capacity_not_applicable'?'对象存储不提供本地磁盘容量。':esc(date(d.observed_at))+(d.stale?' · 旧快照':'')}${d.network && !d.storage_id?' · 共享挂载单机观测':''}</small></article>`;
    };
    const primary=[...disks.values()].filter(d=>d.mount==='/data' || d.mount==='/data/share');
    const other=[...disks.values()].filter(d=>d.mount!=='/data' && d.mount!=='/data/share');
    $('storage-disks').innerHTML=primary.map(renderDisk).join('')+(other.length?`<details class="storage-other-disks"><summary>系统盘与冷存储 · ${other.length} 个观测</summary><div class="storage-disks">${other.map(renderDisk).join('')}</div></details>`:'');
    $('storage-capacity-status').textContent='电池填充表示已占用空间，可用空间单独列出。共享挂载按已核实的存储身份合并；未核实的保留各机观测，不相加。容量快照与目录扫描时间可能不同。';
  }
  async function refresh() {
    if (refreshing || !active()) return;
    refreshing=true; clearTimeout(timer);
    rootsRequest=new AbortController(); const signal=rootsRequest.signal, before=generation;
    $('storage-refresh').disabled=true;
    try {
      const requests=[api('/api/platform/storage',{signal})];
      if(Date.now()-capacityAt>60000) requests.push(api('/api/platform/servers',{signal}));
      const [treeResult,capacityResult]=await Promise.allSettled(requests);
      if(signal.aborted || !active()) return;
      if(capacityResult?.status==='fulfilled') {renderCapacity(capacityResult.value);capacityAt=Date.now();}
      else if(capacityResult?.status==='rejected') $('storage-capacity-status').textContent=capacityResult.reason.message+' 已有容量保留原观测时间。';
      if(treeResult.status==='rejected') throw treeResult.reason;
      const result=treeResult.value; if(!Array.isArray(result.roots)) throw new Error('目录快照格式不完整，保留上次结果。');
      roots=result.roots;
      $('storage-coverage').textContent=(result.demo?'本地演示数据。':'')+result.coverage+(result.configured?'':' 尚未配置目录和采集器。');
      if(result.scan_summary && !result.demo){const s=result.scan_summary; $('storage-coverage').textContent+=` 完整扫描：${s.complete} 个完成，${s.running} 个运行中，${s.queued} 个等待，${s.issues} 个有异常，${s.not_started} 个未开始。`;}
      renderRoots();
      if (!chosen && roots.length) chosen=roots[0].id;
      if (chosen && !roots.some(r=>r.id===chosen)) {
        chosen=roots[0]?.id||''; rel='';view=null;
        $('storage-detail').hidden=true; $('storage-selection').hidden=false;
        $('storage-selection').textContent=chosen?'目录范围已更新，请重新选择目录。':'当前没有可访问的登记目录。';
      }
      if (chosen) {renderRoots(); if(before===generation) await openDirectory();}
    } catch(error) {if(error.name!=='AbortError') $('storage-coverage').textContent=error.message;}
    finally { refreshing=false; $('storage-refresh').disabled=false; schedule(); }
  }
  function renderDirectory() {
    $('storage-selection').hidden=true; $('storage-detail').hidden=false;
    const r=view.root, c=view.current, path=r.path+(rel?'/'+rel:'');
    $('storage-full-path').textContent=path+(r.projects?.length?' · 项目 '+r.projects.join('、'):'');
    const crumbs=[{name:r.path.split('/').pop(),path:''}];
    rel.split('/').filter(Boolean).forEach((name,i,a)=>crumbs.push({name,path:a.slice(0,i+1).join('/')}));
    $('storage-breadcrumbs').innerHTML=crumbs.map(c=>`<button type="button" data-relative="${esc(c.path)}">${esc(c.name)}</button>`).join('<span aria-hidden="true">/</span>');
    $('storage-metrics').innerHTML=`<div><span>实际占用${['partial','limited','unscanned'].includes(c.status)?' · 已知下限':''}</span><strong>${esc(bytes(c.disk_bytes))}</strong></div><div><span>文件大小 · 去重后</span><strong>${esc(bytes(c.logical_bytes))}</strong></div><div><span>目录覆盖情况</span>${badge(c.status)}</div>`;
    $('storage-observed').textContent=`${view.source==='team_progress'?'复用团队进度概要':'目录汇总时间'}：${date(view.observed_at)}${view.stale?' · 已过 24 小时或尚未扫描':''}`;
    const job=view.job, running=job && ['queued','running'].includes(job.status);
    $('storage-job').textContent=job ? ({queued:'已排队，等待对应服务器采集器。',running:'正在扫描，旧结果仍可查看。',complete:job.scan_status==='limited'?'本次达到扫描上限，可进入子目录继续补扫。':job.scan_status==='partial'?'本次有目录未能完整读取，请查看各项扫描状态。':'本次任务已完成。',failed:job.message,interrupted:job.message||'任务已中断，请重新补扫。'}[job.status]||job.status) : (view.worker.available?'点击补扫后在后台读取目录元数据。':'采集器暂未上线，当前展示已保存结果。');
    $('storage-scan').disabled=!view.scan_enabled || !view.worker.available || !!running || c.status==='mount_boundary';
    $('storage-scan').textContent=running?'扫描中…':'完整扫描此目录';
    if(job?.mode==='full'){
      const p=job.progress||{};
      if(job.status==='queued') $('storage-job').textContent=p.scanned_entries?`已记录 ${p.scanned_entries.toLocaleString()} 个条目，检查点已保存，等待自动续扫。`:'等待完整扫描，服务器将自动处理。';
      if(job.status==='running') $('storage-job').textContent=`${({scanning:'正在遍历目录',aggregating:'正在计算容量',indexing:'正在建立查询索引',publishing:'正在发布完整结果'})[p.phase]||'准备扫描'} · 已记录 ${(p.scanned_entries||0).toLocaleString()} 个条目${p.pending_directories!=null?' · '+p.pending_directories+' 个目录待展开':''}`;
      if(job.status==='complete') $('storage-job').textContent=job.scan_status==='complete'?'完整扫描已完成。':`全部可遍历目录已处理，有 ${job.counts?.errors||0} 处读取异常，请查看对应条目。`;
      if(job.status==='failed') $('storage-job').textContent=`扫描未完成：${labels[job.scan_status]||job.message}`;
    }
    const max=Math.max(...view.items.map(r=>r.disk_bytes||0),1);
    $('storage-entries').innerHTML=view.items.map(r=>`<tr><td>${r.kind==='directory' && r.status!=='mount_boundary'?`<button type="button" class="storage-entry-name" data-relative="${esc(r.relative)}"><span aria-hidden="true">▸ ▱ </span>${esc(r.name)}</button>`:`<span>${r.kind==='link'?'↗':'·'} ${esc(r.name)}</span>`}${r.target?`<small>指向 ${esc(r.target)}</small>`:''}</td><td>${esc(bytes(r.disk_bytes))}<progress class="storage-bar" max="${max}" value="${r.disk_bytes||0}" aria-label="相对当前层最大条目的占用比例"></progress></td><td>${esc(bytes(r.file_bytes??r.logical_bytes))}${r.status==='hardlink'?'<small>此入口不重复计入汇总</small>':''}</td><td>${r.mtime_ns?esc(date(r.mtime_ns/1e6)):'—'}<small>${r.uid!=null?'UID '+esc(r.uid):'所有者待扫描'}</small>${r.observed_at?`<small>补扫 ${esc(date(r.observed_at))}</small>`:''}</td><td>${badge(r.status)}</td></tr>`).join('') || `<tr><td colspan="5" class="storage-empty">${$('storage-file-search').value?'当前已记录的条目中没有匹配结果。':c.listing_complete?'这个目录下没有条目。':'还没有这层目录的完整明细，请点击“完整扫描此目录”。'}</td></tr>`;
    $('storage-page-info').textContent=`已记录 ${view.total} 项 · ${page} / ${Math.max(1,Math.ceil(view.total/100))} 页${c.listing_complete?'':' · 此层清单可能不完整'}`;
    $('storage-prev').disabled=page<=1; $('storage-next').disabled=page*100>=view.total;
  }
  async function openDirectory() {
    clearTimeout(timer); const id=++generation;
    directoryRequest?.abort(); directoryRequest=new AbortController();
    const selection={root:chosen,relative:rel,page:String(page),sort:$('storage-sort').value,q:$('storage-file-search').value};
    const sameView=view && view.root.id===chosen && (view.current.relative||'')===rel;
    if(!sameView) {$('storage-detail').hidden=true;$('storage-selection').hidden=false;$('storage-selection').textContent='正在读取这个目录…';}
    document.querySelector('.storage-browser').setAttribute('aria-busy','true');
    try {
      const result=await api('/api/platform/storage?'+new URLSearchParams(selection),{signal:directoryRequest.signal});
      if (id!==generation) return; view=result; renderDirectory();
    } catch(error) { if(id===generation && error.name!=='AbortError') {if(sameView) $('storage-job').textContent=error.message+' 当前保留上次结果。';else {$('storage-detail').hidden=true; $('storage-selection').hidden=false; $('storage-selection').textContent=error.message;}} }
    finally {if(id===generation) {document.querySelector('.storage-browser').setAttribute('aria-busy','false');schedule();}}
  }
  function navigate(path) {rel=path;page=1;$('storage-file-search').value='';openDirectory();}
  $('server-compute-tab').onclick=()=>tabs(false); $('server-storage-tab').onclick=()=>tabs(true);
  $('storage-refresh').onclick=refresh; $('storage-node').onchange=renderRoots; $('storage-root-search').oninput=renderRoots;
  $('storage-root-list').onclick=e=>{const b=e.target.closest('[data-root]');if(b){chosen=b.dataset.root;renderRoots();navigate('');}};
  for(const id of ['storage-entries','storage-breadcrumbs']) $(id).onclick=e=>{const b=e.target.closest('[data-relative]');if(b) navigate(b.dataset.relative);};
  $('storage-sort').onchange=()=>{page=1;openDirectory();};
  $('storage-file-search').oninput=()=>{clearTimeout(searchTimer);searchTimer=setTimeout(()=>{page=1;openDirectory();},250);};
  $('storage-prev').onclick=()=>{page--;openDirectory();}; $('storage-next').onclick=()=>{page++;openDirectory();};
  $('storage-copy').onclick=async()=>{try{await navigator.clipboard.writeText(view.root.path+(rel?'/'+rel:''));$('storage-copy').textContent='已复制';setTimeout(()=>$('storage-copy').textContent='复制路径',1500);}catch{$('storage-job').textContent='请选中上方完整路径复制。';}};
  $('storage-scan').onclick=async()=>{ $('storage-scan').disabled=true; try{await api('/api/platform/storage/scan',{method:'POST',headers:{'Content-Type':'application/json','X-Storage-Request':'scan'},body:JSON.stringify({root:chosen,relative:rel})}); await openDirectory();}catch(error){$('storage-job').textContent=error.message;$('storage-scan').disabled=false;} };
  window.addEventListener('hashchange',()=>{if(!active())stop();else refresh();});
  document.addEventListener('visibilitychange',()=>{if(!active())stop();else refresh();});
  if(new URLSearchParams(location.search).get('storage')==='1')tabs(true);
})();
