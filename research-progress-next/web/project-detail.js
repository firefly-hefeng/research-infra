'use strict';

const projectDetail = (() => {
  const content=document.getElementById('project-content');
  const heading=document.getElementById('project-heading');
  const status=document.getElementById('project-status');
  const back=document.getElementById('project-back');
  const tabs=[['overview','项目概览'],['experiments','实验记录'],['results','结果与图表'],['resources','项目资源'],['sources','原始依据']];
  let epoch=0, snapshot, displayedId='', panels, active=false, previousTab='';

  function route(id,tab) { return '#project?'+new URLSearchParams({id,tab}); }
  function current(serial) { return active && serial===epoch && !document.getElementById('view-project').hidden; }
  function leave() {
    active=false; epoch++;
    snapshot=null; panels=null; displayedId=''; previousTab='';
  }
  function title(text) {
    heading.textContent=text;
    document.getElementById('progress-crumb').textContent=text;
    document.title=text+' · 科研管理平台';
  }
  function refreshButton(params,returnTo) {
    const button=node('button','刷新','secondary');
    button.type='button'; button.setAttribute('aria-label','刷新项目详情');
    button.onclick=()=>open(params,returnTo,true);
    return button;
  }
  function display(project,tab,params,returnTo) {
    title(project.name || project.id);
    const hero=node('header',undefined,'project-detail-hero');
    const identity=node('div',undefined,'project-detail-identity');
    identity.append(node('span',project.id,'card-code'));
    for (const text of [project.level,project.section]) if (text) identity.append(node('span',text));
    const stage=node('span',project.stage || '阶段待登记','project-stage');
    stage.dataset.stage=/^\s*(\d+)/.exec(project.stage || '')?.[1] || '';
    identity.append(stage);
    hero.append(identity);
    const metadata=node('dl',undefined,'project-detail-metadata');
    for (const [label,value] of [['负责人',(project.owners || []).join('、')],['主力成员',(project.members || []).join('、')],['当前版本',project.version],['资料日期',project.as_of]]) {
      if (value) { const pair=node('div'); pair.append(node('dt',label),node('dd',value)); metadata.append(pair); }
    }
    hero.append(metadata);
    const actions=node('div',undefined,'project-detail-actions');
    const notebook=node('a','打开项目实验记录本','text-link');
    notebook.href='#notebooks?'+new URLSearchParams({project:project.id,view:'project'});
    const runs=node('a','查看成员运行与服务器日志','text-link');
    runs.href='#notebooks?'+new URLSearchParams({project:project.id});
    actions.append(notebook,runs,refreshButton(params,returnTo)); hero.append(actions);
    const nav=node('nav',undefined,'project-detail-tabs');
    nav.setAttribute('role','tablist'); nav.setAttribute('aria-label','项目详情栏目');
    for (const [key,label] of tabs) {
      const link=node('a',label); link.href=route(project.id,key);
      link.id='project-tab-'+key; link.setAttribute('role','tab');
      link.setAttribute('aria-controls','project-tab-panel');
      link.setAttribute('aria-selected',String(key===tab));
      link.tabIndex=key===tab ? 0 : -1;
      link.onkeydown=event=>{
        const at=tabs.findIndex(([value])=>value===key);
        const target=event.key==='ArrowRight' ? (at+1)%tabs.length : event.key==='ArrowLeft' ? (at+tabs.length-1)%tabs.length : event.key==='Home' ? 0 : event.key==='End' ? tabs.length-1 : -1;
        if (target<0) return;
        event.preventDefault(); setProgressHash(route(project.id,tabs[target][0]));
      };
      nav.append(link);
    }
    const panel=node('section'); panel.id='project-tab-panel'; panel.tabIndex=0;
    panel.setAttribute('role','tabpanel'); panel.setAttribute('aria-labelledby','project-tab-'+tab);
    panel.append(panels[tab]);
    content.replaceChildren(hero,nav,panel);
  }
  async function open(params,returnTo='#team',refresh=false) {
    active=true;
    const serial=++epoch, id=params.get('id') || '';
    const tab=tabs.some(([key])=>key===params.get('tab')) ? params.get('tab') : 'overview';
    const changed=displayedId!==id;
    if (refresh) snapshot=null;
    const tabHadFocus=content.querySelector('.project-detail-tabs')?.contains(document.activeElement);
    back.href=returnTo.startsWith('#team') ? returnTo : '#team';
    status.textContent='';
    if (changed || refresh || !panels) {
      content.replaceChildren(); panels=null; title('项目详情');
      content.setAttribute('aria-busy','true');
    }
    if (!id) {
      content.removeAttribute('aria-busy'); displayedId='';
      status.textContent='还没有选择项目，请返回项目目录选择一项。'; return;
    }
    try {
      if (!snapshot || changed || refresh) {
        status.textContent='正在读取项目详情…';
        const data=await api('/api/team/project-cards');
        if (!current(serial)) return;
        if (!Array.isArray(data.projects)) throw new Error('项目卡片格式异常，请刷新重试。');
        snapshot=data;
      }
      if (!current(serial)) return;
      const project=snapshot.projects.find(item=>item.id===id);
      if (!project) {
        panels=null; displayedId=''; content.replaceChildren(refreshButton(params,returnTo));
        status.textContent='当前项目盘点未收录此项目编号：'+id; return;
      }
      if (!panels || changed || refresh) panels=teamHierarchy.detailPanels(project);
      display(project,tab,params,returnTo);
      status.textContent=''; displayedId=id;
      if (changed) {
        heading.focus({preventScroll:true}); window.scrollTo({top:0,behavior:'instant'});
      } else if (tabHadFocus && tab!==previousTab) {
        document.getElementById('project-tab-'+tab)?.focus({preventScroll:true});
      }
      previousTab=tab;
      if (tab==='results' && params.get('group')) {
        const target=[...panels.results.querySelectorAll('[data-evaluation-group]')]
          .find(element=>element.dataset.evaluationGroup===params.get('group'));
        if (target) { target.scrollIntoView({block:'start',behavior:'instant'}); target.focus({preventScroll:true}); }
      }
    } catch (error) {
      if (!current(serial)) return;
      snapshot=null; panels=null; displayedId=''; title('项目详情');
      content.replaceChildren(refreshButton(params,returnTo));
      status.textContent=error.status===404 ? '尚未导入项目盘点工作簿，请联系维护人。' : '项目详情暂时无法读取。'+error.message;
    } finally { if (current(serial)) content.removeAttribute('aria-busy'); }
  }
  return {open,leave};
})();
