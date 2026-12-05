/* Browser regression for the linked human taxonomy and project/member notebooks. */
const assert = require('node:assert/strict');
const path = require('node:path');
const {chromium} = require(process.env.RESEARCH_PLAYWRIGHT_MODULE || 'playwright');
const web = path.resolve(__dirname, '../web');
const members = [{id:'m1',name:'成员甲'},{id:'m2',name:'成员乙'}];
const project = {id:'S20',name:'声音项目',section:'板块甲',stage:'试验中',route:'转入比较',members:['成员甲'],result:'一个初步结果',next:'完成跨设备验证'};
const other = {id:'Q2',name:'记忆项目',section:'板块乙',stage:'待评估',members:['成员乙']};
const framework = {state:'ready',revision:'framework-current',view_name:'人工全景',observed_at:'2026-11-30',sections:[{id:'s1',label:'板块甲'},{id:'s2',label:'板块乙'}],
  levels:[{id:'first',label:'一级落地',projects:[project]},{id:'second',label:'二级落地',projects:[other]}]};
const firstScope='设备甲留出录音，仅统计完整句子；固定划分，不含开发集。';
const secondScope='设备甲新增录音，按说话人独立划分；不得与第一批合并。';
const thirdScope='设备乙跨设备录音，保留全部噪声片段，单独评估。';
const adverseResult='第一批录音的错误数为零，但在新增录音上没有优于旧方法。';
const experimentLimit='仅检查上述两批录音，不能证明对其他设备同样有效。';
const historicalResult='已撤回的历史方案：曾报告整体有效，后续复核不再支持。';
const introduction={
  overview:'检查录音能否帮助找到所需内容。我们希望弄清哪些线索有用，以及换一批录音后是否还能找到相同内容。当前工作只检查已登记的录音，暂不代表所有使用场景。',
  method:'先保留一部分录音用于检查，再用其余录音调整方法。随后换一批独立录音重复检查，对照两次表现。不同设备的录音分别处理，避免把差异混在一起。',
  progress:'已完成两套实验条件的核对，正在整理差异。现在能分别查看每批录音的结果和对应记录。尚未完成其他设备上的独立检查。',
  result:'目前记录了一个初步结果。第一批录音能够得到预期输出，但新增录音上的表现还不稳定。因此还不能说明这套方法适用于其他设备。',
  limitation:'当前结果只适用于已登记的录音与评测方式。不同设备的结果不能直接合在一起比较。也还缺少新的独立录音，无法据此判断更多场景中的表现。',
  next:'接下来先补充独立设备录音，再按已登记的方法重新检查。完成后对照原来的结果，说明哪些差异仍然存在。新的检查完成前继续保留当前限制。'
};
const articleMethodEvidence='方法原件：使用独立录音核对，不同设备分别记录。';
const abstractText='为检验声音检索在更换设备后能否保持表现，本项目固定录音划分，并在两批独立录音上与旧方法比较。设备甲留出录音的错误数为 0 条，新增录音为 2 条；目前仍未优于旧方法。设备乙的测量尚未完成，现有结果不能推广至所有设备。';
const abstractEvidence='摘要原件：设备甲留出录音错误数为 0 条，新增录音错误数为 2 条，新增录音没有优于旧方法。';
const evaluation={schema_version:1,status:'evaluated',summary:'同一批独立录音中，项目准确率为 80%，旧方法为 75%。AUC 与 loss 单独呈现；这些结果只适用于登记的测试划分。',
  overview_group_ids:['accuracy','auc'],overview_selection_note:'概览采用同一批独立录音的项目评测。',
  groups:[
    {id:'accuracy',title:'独立录音上的检索准确率',metric:'准确率',unit:'%',higher_is_better:true,
      dataset:'固定的 200 条测试录音',split:'说话人独立留出',protocol:'同一批测试录音、同一预处理、固定阈值',scope:firstScope,comparison:'same_protocol',
      values:[{name:'项目方法',value:80,role:'project'},{name:'旧方法',value:75,role:'baseline'}],
      evidence:[{fact_id:'results:0',quote:'200 条独立测试录音上项目方法准确率 80%，旧方法 75%。'}]},
    {id:'auc',title:'录音风险的区分能力',metric:'AUC',unit:'',higher_is_better:true,
      dataset:'固定的 200 条测试录音',split:'说话人独立留出',protocol:'同一批测试录音、同一预处理、固定阈值',scope:firstScope,comparison:'single_result',
      values:[{name:'项目方法',value:.79317,role:'project'}],evidence:[]},
    {id:'loss',title:'已登记的测试损失',metric:'loss',unit:'',higher_is_better:false,
      dataset:'另一组测试录音',split:'设备乙',protocol:'同一损失函数',scope:thirdScope,comparison:'same_protocol',
      values:[{name:'项目方法',value:.31234567,role:'project'},{name:'旧方法',value:.4,role:'baseline'}],evidence:[]},
    {id:'zero',title:'零值与缺测区分',metric:'错误率',unit:'%',higher_is_better:false,comparison:'single_result',
      values:[{name:'项目方法',value:0,role:'project'}],evidence:[]},
    {id:'missing',title:'尚未完成的评测',metric:'准确率',unit:'%',higher_is_better:true,comparison:'single_result',
      values:[{name:'待测方法',value:null,role:'project'}],evidence:[]}],
  references:[{id:'paper',title:'公开语音检索方法论文',method:'公开方法 A',dataset:'公开数据集，非本项目录音',split:'官方测试划分',
    metric:'准确率',value:94.5,unit:'%',protocol:'论文的原始评测方式',url:'https://example.org/research-paper',published:'2025',verified_at:'2026-12-04',
    note:'仅供了解公开结果，尚未在本项目测试集复现。',comparability:'context_only',
    published_baseline:{method:'论文所用原始模型',metric:'准确率',value:90,unit:'%',same_paper_protocol:true}},
    {id:'unsafe',title:'尚未补全的引用',method:'公开方法 B',dataset:'其他数据集',metric:'AUC',value:.9,unit:'',url:'javascript:alert(1)',comparability:'context_only',
      published_baseline:{method:'不同指标的结果',metric:'准确率',value:95,unit:'%',same_paper_protocol:true}}]};
const articleProse={
  overview:{text:introduction.overview+'\n\n'+introduction.method,evidence:[
    {fact_id:'overview:0',quote:'短句检索准确率验证'},
    {fact_id:'methods:0',quote:articleMethodEvidence}]},
  progress:{text:introduction.progress+'\n\n'+introduction.result+' '+introduction.limitation,evidence:[
    {fact_id:'progress:0',quote:'已完成两套实验条件的核对，正在整理差异。'},
    {fact_id:'results:0',quote:project.result},
    {fact_id:'limitation:0',quote:'当前结果只适用于已登记的录音与评测方式。'}]},
  next_step:{text:introduction.next,evidence:[{fact_id:'next_step:0',quote:'补充独立设备录音后再次检验。'}]}
};
const cardWorkbook = {mode:'generated',revision:'test',projects:[
  {...project,evaluation,article:articleProse,abstract:{text:abstractText,evidence:[{fact_id:'results:1',quote:abstractEvidence}]},level:'一级落地',overview:'短句检索准确率验证',methods:[introduction.method],
    progress:'已完成两套实验条件的核对，正在整理差异。',
    limitations:['当前结果只适用于已登记的录音与评测方式。'],next_steps:['补充独立设备录音后再次检验。'],
    reading:{overview:{text:introduction.overview,evidence:[{fact_id:'overview:0',quote:'短句检索准确率验证'}]},
      progress:{text:introduction.progress,evidence:[{fact_id:'progress:0',quote:'已完成两套实验条件的核对，正在整理差异。'}]},
      result:{text:introduction.result,evidence:[{fact_id:'results:0',quote:project.result}]},
      limitation:{text:introduction.limitation,evidence:[{fact_id:'limitation:0',quote:'当前结果只适用于已登记的录音与评测方式。'}]},
      next_step:{text:introduction.next,evidence:[{fact_id:'next_step:0',quote:'补充独立设备录音后再次检验。'}]}},
    result_evidence:[{id:'result-1',text:'同批录音核对完成。',metric:'准确率 80%',dataset:'测试批次',protocol:'留出验证',
      trace_status:'linked',evidence:[{id:'source-1',title:'验证记录',locator:'第 2 行',quote:'验证准确率为 80%。'}]},
      {id:'result-2',text:'另一批录音待补记录。',trace_status:'needs_review',evidence:[]}],
    storage:{observed_at:'2026-12-02T12:00:00Z',roots:[{node:'101',path:'/data/project',status:'complete',
      disk_bytes:1073741824,logical_bytes:1073741824,observed_at:'2026-12-02T12:00:00Z',files:2,links:0,errors:0,mount_boundaries:0,
      children:[{name:'weights',disk_bytes:805306368},{name:'results',disk_bytes:268435456}]}]},
    resources:{schema_version:1,nodes:[{node:'101',disk_bytes:1073741824,partial:false,measured_roots:1,registered_roots:1},
      {node:'47',disk_bytes:null,partial:true,measured_roots:0,registered_roots:1},
      {node:'empty',disk_bytes:0,partial:true,measured_roots:1,registered_roots:2}],
      datasets:[{name:'验证录音',experiment_id:'analysis',source:'实验登记'}],
      entries:[{kind:'weight',name:'shared.bin',node:'101',path:'/data/project/shared.bin',target:'/data/share/models/shared.bin',
        logical_bytes:805306368,parameter_count:null,basis:'file_extension',referenced_by:['S20','Q2'],reuse:'shared'},
        ...Array.from({length:12},(_,i)=>({kind:'weight',name:'checkpoint-'+(i+1)+'.bin',node:'101',path:'/data/project/checkpoint-'+(i+1)+'.bin',
          logical_bytes:1024,parameter_count:null,basis:'file_extension',referenced_by:['S20']}))]},
    results:[project.result,...Array.from({length:27},(_,i)=>'对照结果 '+(i+1)),historicalResult],
    metrics:[{name:'错误数',value:0,unit:'条',scope:firstScope,experiment_id:'run-0'},
      {name:'漏检数',value:1,unit:'条',scope:firstScope,experiment_id:'run-0'},
      {name:'错误数',value:2,unit:'条',scope:secondScope,experiment_id:'run-0'},
      {name:'错误数',value:3,unit:'条',scope:firstScope,experiment_id:'run-1'},
      {name:'错误数',value:4,unit:'条',scope:thirdScope,experiment_id:'run-1'},
      {name:'耗时',value:null,unit:'ms',scope:thirdScope,experiment_id:'run-1'}],
    experiments:[
      ...Array.from({length:9},(_,i)=>({type:'training',id:'run-'+i,name:'对照 '+i,status:i?'完成':'中止',method:'微调',
        ...(i===0 ? {question:'同设备新录音能否保持原来的表现？',dataset:'设备甲录音',protocol:'固定留出后增加独立录音',
          result:adverseResult,limitation:experimentLimit} :
          i===1 ? {question:'更换录音设备后表现如何？',dataset:'设备乙录音',protocol:'跨设备独立测试',
            result:'换设备后仍有错误，尚不能确认适用于更多设备。'} : {})})),
      {type:'exploration',id:'analysis',name:'错误复核',status:'完成',question:'专有名词有多少？',result:'3/4'},
      {type:'unknown',id:'unclear',name:'类型未填写'}],
    figures:[{kind:'line',title:'验证准确率',columns:['步数','验证'],rows:[[1,70],[2,null],[3,80]],unit:'%',alt:'三步验证实测'},
      {kind:'bar',title:'结果分布',columns:['组','通过数'],rows:[['组甲',0],['组乙',5]]},
      {kind:'table',title:'基线对照',columns:['模型','数值'],rows:[['基线',0],['微调',2]]}]},
  {...other,level:'二级落地',overview:'收录的记忆实验',experiments:[]}]};
const evidence = '已在保留验证集记录五折结果。';
const sourceLink = '#team?week=2026-W48&member=m1&report=weekly';
const source = {id:'weekly-one',kind:'weekly',title:'成员甲 · 2026-W48',member_id:'m1',member_name:'成员甲',date:'2026-11-27',week:'2026-W48',url:'/progress/'+sourceLink};
const secondSource = {id:'daily-two',kind:'daily',title:'成员乙 · 11 月 13 日',member_id:'m2',member_name:'成员乙',date:'2026-11-13',url:'#team?week=2026-W46&member=m2&date=2026-11-13'};
const baseline = {id:'direction-one',kind:'direction',title:'既有方向文书',url:'#directions?item=baseline'};
const prior = {id:'daily-one',kind:'daily',title:'成员甲 · 11 月 12 日',member_id:'m1',date:'2026-11-12',url:'#team?week=2026-W46&member=m1&date=2026-11-12'};
const priorQuote = '先在开发集完成对照方案。';
const baselineQuote = '既有方向文书列出了最初的假设。';
const synthesis = '开发集上的对照方案已经形成，保留验证集的五折结果随后完成记录。';
const followQuote = '下一步复查设备分布。';
const followText = '周报计划复查不同设备的覆盖情况。';
const multiSource = {text:synthesis,source_ids:[baseline.id,prior.id,source.id],evidence:[
  {source_id:baseline.id,quote:baselineQuote},{source_id:source.id,quote:'1.'},{source_id:source.id,quote:'试验记录：'},
  {source_id:source.id,quote:'开始迁移；'},{source_id:source.id,quote:evidence},{source_id:prior.id,quote:priorQuote}]};
const unsigned = {id:'x',kind:'daily',title:'外部材料',date:'2026-11-30',url:'https://outside.invalid/#team?report=weekly'};
const wrongMember = {...secondSource,id:'wrong-member',date:'2026-11-30',url:'#team?week=2026-W49&member=m1&date=2026-11-30'};
const wrongPeriod = {...secondSource,id:'wrong-period',date:'2026-11-30',url:'#team?week=2026-W46&member=m2&date=2026-11-13'};
const cited = (source,text)=>({text,source_ids:[source.id],evidence:[{source_id:source.id,quote:text}]});
const digest = {revision:4,framework_revision:framework.revision,generated_at:'2026-11-30T10:00:00Z',period:{from:'2026-11-03',to:'2026-11-30',days:28},
  directions:[{id:project.id,title:project.name,level:'一级落地',report_count:2,results:[multiSource],
    next:[{text:followText,source_ids:[source.id],evidence:[{source_id:source.id,quote:followQuote}]}]},
    {id:other.id,title:other.name,level:'二级落地',report_count:1,done:[cited(unsigned,'外部链接无权归入项目。'),
      cited(wrongMember,'链接指向另一位成员。'),cited(wrongPeriod,'链接指向不同日期。'),cited(secondSource,'完成记忆评测')]}],
  sources:[source,secondSource,baseline,prior,unsigned,wrongMember,wrongPeriod],members:[]};
const makeRun = n => ({id:String(n).repeat(32),name:'训练 '+n,status:'FINISHED',params:{seed:40+n},metrics:{loss:n/10},
  git_commit:'a'.repeat(40),git_dirty:false,start_time:1700000000000,end_time:1700000005000,data_version:'v1'});
const observed={id:'auto-1',title:'交叉验证',state:'finished',node:'101',directory:'run/fold1',metrics:{macro_f1:.78},
  truncated:true,history:{train_loss:[{step:2,value:.8,axis:'epoch'},{step:0,value:1.1,axis:'epoch'},
    {step:1,value:.9,axis:'epoch'},{step:40,value:.432198765,axis:'step'}]},
  conditions:{seed:42},environment:{python:'3.10'},dataset:{split:'fold1'},sources:[{name:'metrics.json',sha256:'4'.repeat(64)}]};
async function check(browser,width) {
  const page=await browser.newPage({viewport:{width,height:900}}),errors=[],entries=[];
  page.on('pageerror',error=>errors.push(error.message));
  // Fire just the notebook's polling clock without waiting a real minute.
  await page.addInitScript(()=>{
    const schedule=window.setTimeout;
    window.setTimeout=(fn,ms,...args)=>{
      if (ms===60000 && fn.name==='tick') window.pollNotebook=fn;
      return schedule(fn,ms,...args);
    };
  });
  page.setDefaultTimeout(5000);
  let cardsError=0, cardsPayload=cardWorkbook, latestF1=.78, runValue=.3, digestRevision=framework.revision;
  let heldCardRequest;
  function holdNextCards() {
    assert.equal(heldCardRequest,undefined);
    let release,seen;
    const gate=new Promise(resolve=>{release=resolve;});
    const ready=new Promise(resolve=>{seen=resolve;});
    heldCardRequest={gate,seen};
    return {ready,release};
  }
  async function deliverHeldCards(held,request) {
    const response=page.waitForResponse(reply=>reply.request()===request);
    held.release();
    await (await response).finished();
    // Let the completed response and its next render reach the browser, without a fixed sleep.
    await page.evaluate(()=>new Promise(resolve=>requestAnimationFrame(()=>requestAnimationFrame(resolve))));
  }
  const prefix='https://lab.test/progress/';
  await page.route('https://lab.test/**',async route=>{
    const url=new URL(route.request().url()), key=url.pathname.replace('/progress/','');
    const json=(data,status=200)=>route.fulfill({status,json:data});
    if (key==='api/team/project-cards') {
      const error=cardsError,payload=cardsPayload,held=heldCardRequest;
      heldCardRequest=undefined;
      if (held) { held.seen(route.request()); await held.gate; }
      return error ? json({error:'暂不可读'},error) : json(payload);
    }
    if (key==='api/team/framework') return json(framework);
    if (key==='api/notebooks/observed') return json({items:[{id:'auto-1',title:'交叉验证',project_id:'S20',project_name:project.name,member_id:'m1',member_name:members[0].name}]});
    if (key==='api/notebooks') return json({projects:[{id:'S20',name:project.name,members},{id:'Q2',name:other.name,members:[]}]});
    if (key==='api/notebooks/S20/m1/entries') { const entry=route.request().postDataJSON(); assert.match(entry.request_id,/^[a-f0-9]{32}$/); entries.push({...entry,id:entry.request_id,created_at:new Date().toISOString()});return json({entry},201); }
    if (key==='api/notebooks/S20/m1') return json({project,member:members[0],entries,observations:[{...observed,metrics:{macro_f1:latestF1}}],observation_total:1,
      collectors:[{node:'101',status:'ok',path:'run'}],reported_progress:{revision:4,items:[{field:'results',quote:'五折合成验证完成。',url:'#team?week=2026-W46',title:'合成周报'}]},
      runs:url.searchParams.has('page_token')?[makeRun(3)]:[makeRun(1),{...makeRun(2),metrics:{loss:runValue,accuracy:.8}}],
      tracking_status:'ok',next_page_token:url.searchParams.has('page_token')?'':'more',more_runs:!url.searchParams.has('page_token')});
    if (key==='api/notebooks/S20/m2') return json({entries:[],runs:[],tracking_status:'not_configured'});
    if (key.endsWith('/history')) return json({points:[{step:0,value:.8},{step:10,value:.3}],truncated:false});
    if (key.endsWith('/artifacts')) return json({artifacts:url.searchParams.has('path')?[{path:'models/v1.bin',is_dir:false}]:[{path:'models',is_dir:true}]});
    if (key==='api/public') return json({team_name:'测试',timezone:'Asia/Shanghai',date:'2026-11-30',week:'2026-W49',members,
      max_daily_attachment_bytes:100000,max_report_bytes:100000,max_upload_bytes:100000});
    if (key==='api/team'||key==='api/directions') return json({items:[]});
    if (key==='api/progress-digest') return json({document:{...digest,framework_revision:digestRevision},status:{state:'ready'}});
    if (key.startsWith('api/')) return json({error:'测试范围外'},404);
    const asset=key===''?'index.html':key.startsWith('assets/')?key.slice(7):null;
    if (!asset || !/^[\w.-]+$/.test(asset)) return route.fulfill({status:404,body:''});
    return route.fulfill({path:path.join(web,asset)});
  });
  const detail=page.locator('#view-project'), detailContent=detail.locator('#project-content');
  const tabPanel=detail.locator('#project-tab-panel');
  const tabLabels={overview:'项目概览',experiments:'实验记录',results:'结果与图表',resources:'项目资源',sources:'原始依据'};
  async function checkProjectView(tab='overview') {
    await detail.waitFor();
    await tabPanel.waitFor();
    await detailContent.getByRole('tab',{name:tabLabels[tab],exact:true}).waitFor();
    await detailContent.locator('.project-detail-tabs [role="tab"][aria-selected="true"]')
      .filter({hasText:tabLabels[tab]}).waitFor();
    assert.equal(await detailContent.getByRole('tab',{name:tabLabels[tab],exact:true}).getAttribute('aria-selected'),'true');
    assert.equal(await page.locator('#view-team').isVisible(),false);
    assert.equal(await page.locator('#progress-sidebar').count(),1,'项目详情应保留公共侧边栏');
    assert.equal(await page.locator('.progress-topbar').isVisible(),true);
    for (const [key,label] of Object.entries(tabLabels)) {
      const link=detailContent.locator('.project-detail-tabs').getByRole('tab',{name:label,exact:true});
      assert.equal(await link.evaluate(el=>el.tagName),'A');
      const hash=new URL(await link.evaluate(el=>el.href)).hash;
      assert.match(hash,/^#project\?/);
      const params=new URLSearchParams(hash.split('?')[1]);
      assert.equal(params.get('id'),'S20');
      assert.equal(params.get('tab') || 'overview',key);
    }
    assert.equal(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth+1),true,
      `项目详情 ${tab} 不应横向溢出（${width}px）`);
  }
  async function selectProjectTab(tab) {
    await detailContent.getByRole('tab',{name:tabLabels[tab],exact:true}).click();
    await page.waitForURL(url=>url.hash.startsWith('#project?') &&
      (new URLSearchParams(url.hash.split('?')[1]).get('tab') || 'overview')===tab);
    await checkProjectView(tab);
  }
  async function returnToProjects() {
    await detail.getByRole('link',{name:/返回项目目录/}).click();
    await page.locator('#view-team').waitFor();
    await detail.waitFor({state:'hidden'});
    assert.match(new URL(page.url()).hash,/^#team(?:\?|$)/);
  }
  await page.goto(prefix+'#team?project=S20');
  await page.waitForURL(url=>url.hash.startsWith('#project?') &&
    new URLSearchParams(url.hash.split('?')[1]).get('id')==='S20');
  await checkProjectView();
  await page.reload();
  await checkProjectView();
  const refreshed=page.waitForResponse(response=>new URL(response.url()).pathname==='/progress/api/team/project-cards');
  await detail.getByRole('button',{name:'刷新项目详情',exact:true}).click();
  await refreshed;
  await checkProjectView();
  cardsError=503;
  await detail.getByRole('button',{name:'刷新项目详情',exact:true}).click();
  await detail.locator('#project-status').getByText(/项目详情暂时无法读取/).waitFor();
  assert.equal(await detailContent.getByRole('tab').count(),0);
  assert.equal(await detailContent.getByText(introduction.overview,{exact:true}).count(),0,
    '详情加载失败时不能把旧内容冒充为最新内容');
  cardsError=0;
  await detail.getByRole('button',{name:'刷新项目详情',exact:true}).click();
  await checkProjectView();
  await page.evaluate(()=>{location.hash='project?id=UNKNOWN-PROJECT';});
  await detail.locator('#project-status').getByText(/未收录此项目编号：UNKNOWN-PROJECT/).waitFor();
  assert.equal(await detailContent.getByRole('tab').count(),0);
  assert.equal(await detailContent.getByText(introduction.overview,{exact:true}).count(),0,
    '未知项目不能继续显示上次打开项目的内容');
  await page.evaluate(()=>{location.hash='project?id=Q2';});
  await detail.getByRole('heading',{level:1,name:other.name,exact:true}).waitFor();
  const incompleteArticle=tabPanel.locator('.project-article');
  await incompleteArticle.getByText('收录的记忆实验',{exact:true}).waitFor();
  assert.deepEqual(await incompleteArticle.locator('.project-article-opening p').allTextContents(),['收录的记忆实验'],
    '旧数据使用已有摘要，不拼接方法或结果字段');
  assert.deepEqual(await incompleteArticle.locator('h2').allTextContents(),['项目摘要','主要结果','当前判断与下一步']);
  assert.equal(await incompleteArticle.locator('.overview-metric-strip, table, figure').count(),0,
    '缺少资料时不应生成实验或指标');
  assert.equal(await incompleteArticle.getByText('设备甲录音',{exact:true}).count(),0);
  cardsPayload={...cardWorkbook,projects:cardWorkbook.projects.map(item=>item.id==='Q2'
    ? {...other,level:'二级落地',experiments:[]} : item)};
  await detail.getByRole('button',{name:'刷新项目详情',exact:true}).click();
  await incompleteArticle.getByText('暂无项目摘要。',{exact:true}).waitFor();
  assert.deepEqual(await incompleteArticle.locator('p').allTextContents(),['暂无项目摘要。','尚未登记可核对的项目训练与评测指标。','尚未登记当前判断与下一步。']);
  const {next_step:unusedPlan,...articleWithoutPlan}=articleProse;
  cardsPayload={...cardWorkbook,projects:cardWorkbook.projects.map(item=>item.id==='S20'
    ? {...item,article:articleWithoutPlan} : item)};
  await page.evaluate(()=>{location.hash='project?id=S20';});
  await checkProjectView();
  const noPlanArticle=tabPanel.locator('.project-article');
  await noPlanArticle.getByText(introduction.progress,{exact:true}).waitFor();
  assert.deepEqual(await noPlanArticle.locator('h2').allTextContents(),['项目摘要','主要结果','当前判断与下一步']);
  assert.equal(await noPlanArticle.getByText(introduction.next,{exact:true}).count(),0,
    '正文没有具体计划时，不应从旧的短卡字段补出后续计划');
  cardsPayload={...cardWorkbook,projects:cardWorkbook.projects.map(item=>{
    if(item.id!=='S20') return item;
    const {article:unusedArticle,...legacy}=item;
    return legacy;
  })};
  await detail.getByRole('button',{name:'刷新项目详情',exact:true}).click();
  await noPlanArticle.getByText(abstractText,{exact:true}).waitFor();
  assert.deepEqual(await noPlanArticle.locator('.project-article-opening p').allTextContents(),[abstractText],
    '缺少独立摘要正文时使用完整的 abstract，不与其他字段拼接');
  for(const text of [introduction.progress,introduction.result,introduction.limitation,introduction.next]) await noPlanArticle.getByText(text,{exact:true}).waitFor();
  cardsPayload=cardWorkbook;
  await detail.getByRole('button',{name:'刷新项目详情',exact:true}).click();
  await noPlanArticle.getByText(introduction.result+' '+introduction.limitation,{exact:true}).waitFor();
  const leaveRequest=holdNextCards();
  try {
    await page.evaluate(()=>{location.hash='project?id=Q2';});
    const request=await leaveRequest.ready;
    assert.equal(await detailContent.getByText(introduction.overview,{exact:true}).count(),0,
      '等待另一个项目时应移除上一项目内容');
    await page.evaluate(()=>{location.hash='daily';});
    await page.locator('#view-daily').waitFor();
    await deliverHeldCards(leaveRequest,request);
    assert.equal(new URL(page.url()).hash,'#daily');
    assert.equal(await page.locator('#view-daily').isVisible(),true);
    assert.equal(await detail.isVisible(),false,'迟到的项目响应不能重新打开详情页');
  } finally { leaveRequest.release(); }
  await page.evaluate(()=>{location.hash='project?id=S20';});
  await checkProjectView();
  const switchRequest=holdNextCards();
  try {
    await page.evaluate(()=>{location.hash='project?id=Q2';});
    const request=await switchRequest.ready;
    await page.evaluate(()=>{location.hash='project?id=S20';});
    await checkProjectView();
    await deliverHeldCards(switchRequest,request);
    await checkProjectView();
    assert.equal(await detail.locator('#project-heading').innerText(),project.name);
    assert.equal(await detailContent.getByText('收录的记忆实验',{exact:true}).count(),0,
      '迟到的记忆项目响应不能覆盖当前声音项目');
    assert.equal(new URLSearchParams(new URL(page.url()).hash.split('?')[1]).get('id'),'S20');
  } finally { switchRequest.release(); }
  await selectProjectTab('results');
  const refreshedIntroduction='这次刷新取得的新项目介绍。';
  cardsPayload={...cardWorkbook,revision:'updated-during-refresh',projects:cardWorkbook.projects.map(item=>item.id==='S20'
    ? {...item,reading:{...item.reading,overview:{...item.reading.overview,text:refreshedIntroduction}},
      article:{...item.article,overview:{...item.article.overview,text:refreshedIntroduction}}} : item)};
  const refreshRequest=holdNextCards();
  try {
    await detail.getByRole('button',{name:'刷新项目详情',exact:true}).click();
    const request=await refreshRequest.ready;
    await page.goBack();
    await checkProjectView();
    await detailContent.getByText(refreshedIntroduction,{exact:true}).waitFor();
    await deliverHeldCards(refreshRequest,request);
    await checkProjectView();
    await detailContent.getByText(refreshedIntroduction,{exact:true}).waitFor();
    assert.equal(await detailContent.getByText(introduction.overview,{exact:true}).count(),0,
      '刷新期间后退到项目介绍，应读取新数据，不能重新使用刷新前的快照');
  } finally { refreshRequest.release(); }
  cardsPayload=cardWorkbook;
  await returnToProjects();
  const updatedIntroduction='目录刷新后，这个项目已有新的介绍。';
  cardsPayload={...cardWorkbook,revision:'updated-after-return',projects:cardWorkbook.projects.map(item=>item.id==='S20'
    ? {...item,abstract:{...item.abstract,text:updatedIntroduction},reading:{...item.reading,overview:{...item.reading.overview,text:updatedIntroduction}},
      article:{...item.article,overview:{...item.article.overview,text:updatedIntroduction}}} : item)};
  await page.locator('#team-hierarchy').getByRole('button',{name:'刷新总览'}).click();
  const updatedCard=page.locator('.manual-project[data-project="S20"] a.project-card-link');
  await updatedCard.getByText(updatedIntroduction,{exact:true}).waitFor();
  await updatedCard.click();
  await checkProjectView();
  await detailContent.getByText(updatedIntroduction,{exact:true}).waitFor();
  assert.equal(await detailContent.getByText(introduction.overview,{exact:true}).count(),0,
    '目录刷新后重新打开同一项目，详情不能复用离开前的内容');
  cardsPayload=cardWorkbook;
  await returnToProjects();
  await page.goto(prefix+'#project');
  await page.reload();
  await detail.waitFor();
  await detail.getByRole('link',{name:/返回项目目录/}).waitFor();
  assert.equal(await detailContent.getByRole('tab').count(),0,'缺少项目编号时不能展示其他项目');
  assert.equal(await page.locator('#progress-sidebar').count(),1);
  assert.equal(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth+1),true);
  await returnToProjects();
  const board=page.locator('#team-hierarchy');
  const linked=board.locator('.manual-project[data-project="S20"]');
  const linkedHeading=linked.locator('a.project-card-link');
  await linkedHeading.waitFor();
  assert.equal(await linked.evaluate(el=>el.tagName),'ARTICLE');
  assert.equal(await linkedHeading.getAttribute('aria-label'),'查看项目详情 · '+project.name);
  assert.equal(await linkedHeading.getAttribute('href'),'#project?id=S20');
  await linkedHeading.getByText(abstractText,{exact:true}).waitFor();
  assert.equal(await linked.locator('.card-finding, .card-overview, .project-progress').count(),0,
    '摘要版卡片不再重复展示旧的用途、结果和进展片段');
  const cardResources=linked.locator('.card-resource-preview');
  await cardResources.getByText('1 GiB',{exact:true}).waitFor();
  await cardResources.getByText('至少 0 B',{exact:true}).waitFor();
  assert.match(await cardResources.innerText(),/节点 47 · 未测量/);
  assert.match(await cardResources.innerText(),/已读 0\/1 个目录/);
  assert.match(await cardResources.innerText(),/2026\/12\/2/);
  assert.match(await cardResources.innerText(),/共享挂载可能重叠，各节点不相加/);
  assert.equal(await linked.locator('.card-resource-amounts b').count(),3,'按节点列出占用，不生成跨挂载总和');
  await board.locator('.manual-project[data-project="Q2"] .card-resource-preview').getByText('未测量',{exact:true}).waitFor();
  assert.equal(await linked.locator(':scope > summary, .workbook-body').count(),0);
  const highlights=board.locator('#team-highlights');
  await board.locator('.manual-project').first().waitFor();
  const layout=board.locator('#hierarchy-board');
  const filters=layout.locator('.hub-filter-details'), recent=layout.locator('.hub-recent');
  async function checkTopPanels() {
    const [grid,directory,filterBox,recentBox]=await Promise.all(
      [layout,layout.locator('.manual-results'),filters,recent].map(item=>item.boundingBox())
    );
    for (const panel of [filterBox,recentBox]) {
      assert.ok(panel.y+panel.height<=directory.y+1,`顶部面板应位于项目目录上方（${width}px）`);
    }
    assert.ok(Math.abs(directory.width-grid.width)<=1,`项目目录应占满内容栏（${width}px）`);
  }
  assert.equal(await filters.evaluate(el=>el.open),width>850);
  assert.equal(await recent.evaluate(el=>el.open),false);
  await checkTopPanels();
  await recent.locator('summary').press('Enter');
  const recentLink=recent.getByRole('link',{name:'交叉验证'});
  await recentLink.waitFor();
  assert.equal(await recentLink.getAttribute('href'),'#notebooks?project=S20&member=m1&observation=auto-1');
  await checkTopPanels();
  await recent.locator('summary').press('Enter');
  assert.equal(await recentLink.isVisible(),false);
  assert.equal(await highlights.isVisible(),false);
  assert.equal(await board.locator('#project-highlights').evaluate(details=>details.open),false);
  const contents=board.getByRole('navigation',{name:'总览目录'});
  async function openHighlights() {
    await contents.getByRole('link',{name:'项目进展与阶段分布'}).click();
    await highlights.waitFor();
  }
  await openHighlights();
  await page.goBack();
  await highlights.waitFor({state:'hidden'});
  await openHighlights();
  const brief=board.locator('.reading-brief'), story=brief.locator('.reading-story').filter({hasText:project.name});
  const lead=story.locator('blockquote.reading-statement');
  await lead.waitFor();
  assert.equal(await lead.textContent(),evidence);
  const period=await brief.locator('.reading-period').innerText();
  assert.ok(period.includes(digest.period.from) && period.includes(digest.period.to));
  const leadSources=story.locator(':scope > .reading-sources a');
  assert.equal(await leadSources.count(),1);
  assert.equal(await leadSources.innerText(),source.title);
  assert.equal(new URL(await leadSources.evaluate(a=>a.href)).hash,sourceLink);
  assert.equal(await story.getByText(synthesis,{exact:true}).isVisible(),false);
  assert.ok(await brief.evaluate(el=>Boolean(el.compareDocumentPosition(document.querySelector('.manual-results')) & Node.DOCUMENT_POSITION_PRECEDING)),
    '团队总览先展示项目目录，再展示研究全景中的项目进展');
  const nextStory=brief.getByRole('button',{name:'下一条项目进展'});
  await nextStory.focus();
  await page.keyboard.press('Enter');
  await brief.locator('blockquote.reading-statement').filter({hasText:'完成记忆评测'}).waitFor();
  assert.equal(await brief.locator('.reading-story > .reading-sources a').innerText(),secondSource.title);
  assert.equal(await nextStory.evaluate(b=>document.activeElement===b),true);
  await page.keyboard.press('Enter');
  await story.locator('.reading-statement').filter({hasText:evidence}).waitFor();
  await brief.getByLabel('按项目选择进展').selectOption(other.id);
  await brief.locator('.reading-story h3').filter({hasText:other.name}).waitFor();
  await brief.getByLabel('按项目选择进展').selectOption(project.id);
  const excerpt=story.locator('.reading-context');
  await excerpt.locator('summary').focus();
  await page.keyboard.press('Enter');
  const summary=excerpt.locator('.reading-summary');
  assert.equal(await summary.locator('.reading-summary-text').innerText(),synthesis);
  const citedSources=await summary.locator('.reading-sources a').evaluateAll(links=>links.map(a=>[a.textContent,a.hash]));
  assert.deepEqual(citedSources.sort(),[[baseline.title,baseline.url],[prior.title,prior.url],[source.title,sourceLink]].sort());
  assert.equal(await excerpt.getByText(evidence,{exact:true}).count(),0);
  assert.equal(await excerpt.getByText('1.',{exact:true}).count(),0);
  await excerpt.getByText(priorQuote,{exact:true}).waitFor();
  await excerpt.getByText(baselineQuote,{exact:true}).waitFor();
  await excerpt.locator('.reading-follow').getByText(followText,{exact:true}).waitFor();
  await excerpt.getByText(followQuote,{exact:true}).waitFor();
  digestRevision='superseded-framework';
  await page.locator('#digest-refresh').click();
  await story.locator('.reading-statement').filter({hasText:evidence}).waitFor({state:'detached'});
  await brief.getByText(project.next,{exact:true}).waitFor();
  assert.equal(await brief.locator('a').filter({hasText:source.title}).count(),0);
  const fallbackTable=await brief.getByRole('link',{name:/飞书项目表/}).getAttribute('href');
  assert.equal(new URL(fallbackTable).hostname,'wcn5kauqqbj1.feishu.cn');
  digestRevision=framework.revision;
  await page.locator('#digest-refresh').click();
  await story.locator('.reading-statement').filter({hasText:evidence}).waitFor();
  const firstCard=board.locator('.manual-project').first();
  await firstCard.locator('.project-card-link .card-abstract').filter({hasText:abstractText}).waitFor();
  await story.getByRole('link',{name:'查看项目详情 · '+project.name}).focus();
  await page.keyboard.press('Enter');
  await checkProjectView();
  await returnToProjects();
  await board.locator('.hub-filter-details summary').waitFor();
  if (!await board.locator('.hub-filter-details').evaluate(d=>d.open)) await board.locator('.hub-filter-details summary').click();
  await board.getByRole('button',{name:'一级落地',exact:true}).waitFor();
  const [levels,section,stage]=await Promise.all([
    filters.getByRole('group',{name:'按落地层级筛选'}), filters.getByLabel('所属板块'), filters.getByLabel('当前流程阶段')
  ].map(control=>control.boundingBox()));
  assert.ok(levels.y+levels.height<=section.y && Math.abs(section.y-stage.y)<=1 && section.x+section.width<=stage.x,
    `分类应单独占一行，两个下拉框在下方并排（${width}px）`);
  assert.equal(await page.locator('#view-team > section').first().getAttribute('id'),'team-hierarchy');
  assert.deepEqual(await board.locator('.manual-group h3').allTextContents(),['一级落地 · 1 项','二级落地 · 1 项']);
  assert.deepEqual(await board.locator('.stage-bars svg rect').evaluateAll(bars=>bars.map(bar=>bar.getAttribute('width'))),['100','100']);
  const search=page.getByRole('searchbox',{name:'搜索项目名称、编号或成员'});
  await search.fill('记忆');await search.press('Enter');await board.getByRole('link',{name:'清除搜索「记忆」'}).waitFor();
  assert.equal(await board.locator('.manual-project').count(),1);
  await board.getByRole('link',{name:'清除搜索「记忆」'}).click();
  await highlights.waitFor({state:'hidden'});
  await openHighlights();
  await board.getByLabel('所属板块').selectOption('板块乙');
  assert.equal(await board.locator('.manual-project').count(),1);
  assert.equal(await brief.locator('.reading-story h3').innerText(),other.name);
  assert.equal(await board.locator('.stage-scope strong').innerText(),'1');
  await board.getByLabel('所属板块').selectOption('');
  await board.getByRole('button',{name:'一级落地',exact:true}).click();
  await firstCard.locator('a.project-card-link').focus();
  await page.keyboard.press('Enter');
  await checkProjectView();
  assert.equal(await detail.getByRole('link',{name:'打开项目实验记录本'}).getAttribute('href'),'#notebooks?project=S20&view=project');
  assert.equal(await detail.getByRole('link',{name:'查看成员运行与服务器日志'}).getAttribute('href'),'#notebooks?project=S20');
  const article=tabPanel.locator('article.project-article');
  await article.getByRole('heading',{level:2,name:'项目摘要',exact:true}).waitFor();
  assert.deepEqual(await article.locator('h2').allTextContents(),['项目摘要','主要结果','当前判断与下一步']);
  const opening=article.locator('.project-article-opening');
  assert.equal(await opening.count(),1);
  assert.deepEqual(await opening.locator('p').allTextContents(),[introduction.overview,introduction.method]);
  const proseSelector='.project-article-opening > p, .project-overview-judgment > p';
  assert.deepEqual(await article.locator(proseSelector).allTextContents(),
    [introduction.overview,introduction.method,introduction.progress,introduction.result+' '+introduction.limitation,introduction.next],
    '摘要采用独立正文，当前判断与下一步合并展示，保留原段落');
  assert.equal(await article.locator('details, summary, .project-article-experiment, .workbook-figure').count(),0,
    '概览不堆展开字段、原始图或实验明细');
  assert.equal(await article.getByText(adverseResult,{exact:true}).count(),0);
  const overviewMetrics=article.locator('.project-overview-results');
  assert.deepEqual(await overviewMetrics.locator('.overview-metric-strip dd').allTextContents(),['80%','0.79317'],
    '概览只按明确选择的同条件 group 顺序展示，不取前几项或历史最高值');
  assert.deepEqual(await overviewMetrics.locator('.overview-metric-strip dt').allTextContents(),['准确率','AUC']);
  assert.equal(await overviewMetrics.locator('figure').count(),1,'主要结果至多展示一张有意义的同条件基线对比图');
  assert.deepEqual(await overviewMetrics.locator('.overview-comparison-table tbody tr').allTextContents(),['准确率80%项目方法75%旧方法']);
  assert.equal(await overviewMetrics.locator('.evaluation-evidence, .evaluation-context').count(),0,
    '概览图不重复评测条件或堆放长引文');
  assert.equal(await overviewMetrics.getByText('0.31234567',{exact:true}).count(),0,'其他数据集的 loss 留在完整结果页');
  assert.equal(await overviewMetrics.getByRole('link',{name:'查看全部指标与图表'}).getAttribute('href'),'#project?id=S20&tab=results');
  assert.equal(await overviewMetrics.getByRole('link',{name:'查看原始依据'}).getAttribute('href'),'#project?id=S20&tab=sources');
  assert.equal(await article.getByText(historicalResult,{exact:true}).count(),0,
    '项目概览不能拼入完整历史结果');
  assert.equal(await article.getByText('对照结果 27',{exact:true}).count(),0);
  await overviewMetrics.locator('.overview-metric-strip').getByRole('link',{name:'AUC',exact:true}).click();
  await checkProjectView('results');
  assert.equal(new URLSearchParams(new URL(page.url()).hash.split('?')[1]).get('group'),'auc');
  assert.equal(await tabPanel.locator('[data-evaluation-group="auc"]').evaluate(el=>document.activeElement===el),true);
  await page.reload();
  await checkProjectView('results');
  assert.equal(await tabPanel.locator('[data-evaluation-group="auc"]').evaluate(el=>document.activeElement===el),true,
    '评测组链接刷新后仍定位到同一组结果');
  await selectProjectTab('overview');
  const keyData={text:'在 200 条独立测试录音中，项目准确率为 80%，同条件旧方法为 75%；AUC 为 0.79317。结果限于当前测试划分，尚未覆盖所有设备。',
    evidence:[{fact_id:'results:0',quote:'评测原件：200 条录音，准确率 80%，基线 75%，AUC 0.79317。'}]};
  cardsPayload={...cardWorkbook,projects:cardWorkbook.projects.map(item=>item.id==='S20'
    ? {...item,evaluation:{...item.evaluation,key_data:keyData}} : item)};
  await detail.getByRole('button',{name:'刷新项目详情',exact:true}).click();
  await overviewMetrics.locator('.overview-metric-strip').waitFor();
  assert.equal(await overviewMetrics.getByText(keyData.text,{exact:true}).count(),0,'已经展示主要指标时，不重复整段数字摘要');
  assert.deepEqual(await article.locator(proseSelector).allTextContents(),
    [introduction.overview,introduction.method,introduction.progress,introduction.result+' '+introduction.limitation,introduction.next],
    '主要结果的选择不会改写项目摘要或当前判断');
  await selectProjectTab('sources');
  await tabPanel.getByText('查看这段说明的原始依据',{exact:true}).click();
  await tabPanel.locator('.card-source-coverage blockquote').getByText(keyData.evidence[0].quote,{exact:true}).waitFor();
  await tabPanel.locator('.card-source-coverage blockquote').getByText(evaluation.groups[0].evidence[0].quote,{exact:true}).waitFor();
  await selectProjectTab('overview');
  for (const ids of [[],['accuracy','loss'],['missing-id']]) {
    cardsPayload={...cardWorkbook,projects:cardWorkbook.projects.map(item=>item.id==='S20'
      ? {...item,evaluation:{...item.evaluation,key_data:keyData,overview_group_ids:ids}} : item)};
    await detail.getByRole('button',{name:'刷新项目详情',exact:true}).click();
    await overviewMetrics.getByText(keyData.text,{exact:true}).waitFor();
    await overviewMetrics.getByText('多组评测按任务分别报告，完整指标见结果与图表。',{exact:true}).waitFor();
    assert.equal(await overviewMetrics.locator('.overview-metric-strip, table, figure').count(),0,
      '没有可信选择、跨协议或未知ID时不生成代表性指标，不暗示缺少全部结果');
  }
  const {overview_group_ids:unusedSelection,overview_selection_note:unusedNote,...olderEvaluation}=evaluation;
  cardsPayload={...cardWorkbook,projects:cardWorkbook.projects.map(item=>item.id==='S20'
    ? {...item,evaluation:olderEvaluation} : item)};
  await detail.getByRole('button',{name:'刷新项目详情',exact:true}).click();
  await overviewMetrics.getByText('多组评测按任务分别报告，完整指标见结果与图表。',{exact:true}).waitFor();
  assert.equal(await overviewMetrics.locator('.overview-metric-strip').count(),0,'旧版包含多协议时不自行挑第一组');
  cardsPayload={...cardWorkbook,projects:cardWorkbook.projects.map(item=>item.id==='S20'
    ? {...item,evaluation:{...olderEvaluation,groups:olderEvaluation.groups.slice(0,2)}} : item)};
  await detail.getByRole('button',{name:'刷新项目详情',exact:true}).click();
  await overviewMetrics.locator('.overview-metric-strip').waitFor();
  assert.deepEqual(await overviewMetrics.locator('.overview-metric-strip dd').allTextContents(),['80%','0.79317'],
    '旧版仅有唯一完整评测上下文时可保守显示');
  cardsPayload={...cardWorkbook,projects:cardWorkbook.projects.map(item=>item.id==='S20'
    ? {...item,evaluation:{...evaluation,overview_group_ids:['auc','accuracy']}} : item)};
  await detail.getByRole('button',{name:'刷新项目详情',exact:true}).click();
  await overviewMetrics.locator('.overview-metric-strip dt').first().getByText('AUC',{exact:true}).waitFor();
  assert.deepEqual(await overviewMetrics.locator('.overview-metric-strip dd').allTextContents(),['0.79317','80%'],'概览遵守审阅选择顺序');
  cardsPayload={...cardWorkbook,projects:cardWorkbook.projects.map(item=>item.id==='S20'
    ? {...item,evaluation:undefined,metrics:[item.metrics[0],item.metrics[5]]} : item)};
  await detail.getByRole('button',{name:'刷新项目详情',exact:true}).click();
  await overviewMetrics.getByText('尚未登记可核对的项目训练与评测指标。',{exact:true}).waitFor();
  assert.equal(await overviewMetrics.locator('dd, table, figure').count(),0,'未经项目级整理的原始数量不能冒充主要结果');
  cardsPayload=cardWorkbook;
  await detail.getByRole('button',{name:'刷新项目详情',exact:true}).click();
  await overviewMetrics.locator('.overview-metric-strip').waitFor();
  const typography=await article.locator('.project-article-section').evaluateAll(sections=>sections.map(section=>{
    const heading=section.querySelector('h2'),paragraph=section.querySelector('p');
    return {heading:parseFloat(getComputedStyle(heading).fontSize),body:parseFloat(getComputedStyle(paragraph).fontSize),
      contentHeight:paragraph.scrollHeight,visibleHeight:paragraph.clientHeight};
  }));
  for (const section of typography) {
    assert.ok(section.heading>=section.body*(width>600 ? 1.45 : 1.25),
      `主题标题应明显大于正文（${width}px）：标题 ${section.heading}px，正文 ${section.body}px`);
    assert.ok(section.contentHeight<=section.visibleHeight+1,'段落不应被固定高度截断');
  }
  const articleGeometry=await article.evaluate(element=>[element,...element.querySelectorAll(':scope > .project-article-opening, :scope > .project-article-section')].map(el=>{
    const rect=el.getBoundingClientRect(),style=getComputedStyle(el);
    return {x:rect.x,y:rect.y,width:rect.width,bottom:rect.bottom,
      borderLeft:parseFloat(style.borderLeftWidth),borderRight:parseFloat(style.borderRightWidth),
      borderTop:parseFloat(style.borderTopWidth),borderBottom:parseFloat(style.borderBottomWidth),
      paddingLeft:parseFloat(style.paddingLeft),paddingRight:parseFloat(style.paddingRight),
      radius:parseFloat(style.borderTopLeftRadius),shadow:style.boxShadow,background:style.backgroundColor};
  }));
  const [articleBox,...articleSections]=articleGeometry;
  assert.ok([articleBox.borderLeft,articleBox.borderRight,articleBox.borderTop,articleBox.borderBottom].every(value=>value>0),
    '整篇介绍应共用一个完整边框');
  assert.notEqual(articleBox.background,'rgba(0, 0, 0, 0)','介绍容器应有独立底色');
  assert.ok(articleBox.radius>0 && articleBox.paddingLeft>=14 && articleBox.paddingRight>=14,
    `介绍容器应为正文保留左右留白（${width}px）`);
  const textLeft=articleBox.x+articleBox.borderLeft+articleBox.paddingLeft;
  const textRight=articleBox.x+articleBox.width-articleBox.borderRight-articleBox.paddingRight;
  for (const [index,section] of articleSections.entries()) {
    assert.equal(section.borderLeft,0); assert.equal(section.borderRight,0);
    assert.equal(section.radius,0); assert.equal(section.shadow,'none',
      '内部章节不应再次形成独立卡片');
    assert.ok(Math.abs(section.x-textLeft)<=1 && Math.abs(section.x+section.width-textRight)<=1,
      `长文各章应在容器留白内同列对齐（${width}px）`);
    if(index>0) assert.ok(section.y>=articleSections[index-1].bottom-1,`长文各章应依次纵向排布（${width}px）`);
  }
  const paragraphBounds=await article.locator('p').evaluateAll(paragraphs=>paragraphs.map(p=>{
    const rect=p.getBoundingClientRect();
    return {left:rect.left,right:rect.right,width:p.clientWidth,scrollWidth:p.scrollWidth,
      height:p.clientHeight,scrollHeight:p.scrollHeight};
  }));
  for(const paragraph of paragraphBounds) {
    assert.ok(paragraph.left>=textLeft-1 && paragraph.right<=textRight+1,
      `所有段落应处于容器留白内（${width}px）`);
    assert.ok(paragraph.scrollWidth<=paragraph.width+1 && paragraph.scrollHeight<=paragraph.height+1,
      `正文不应横向溢出或被固定高度截断（${width}px）`);
  }
  assert.equal(await tabPanel.locator('.card-storage, .card-gallery, .card-experiments').count(),0);
  if(process.env.RESEARCH_WORKSPACE_SCREENSHOTS) {
    await detail.screenshot({path:path.join(process.env.RESEARCH_WORKSPACE_SCREENSHOTS,'card-'+width+'.png')});
  }
  await overviewMetrics.getByRole('link',{name:'查看全部指标与图表'}).click();
  await checkProjectView('results');
  await selectProjectTab('overview');
  await selectProjectTab('sources');
  const references=tabPanel.locator('.card-result-evidence');
  await references.getByText('同批录音核对完成。',{exact:true}).click();
  await references.getByText('验证准确率为 80%。',{exact:true}).waitFor();
  await references.getByText('另一批录音待补记录。',{exact:true}).click();
  await references.getByText('这条结果还缺原始记录，需要负责人补充。',{exact:true}).waitFor();
  await tabPanel.getByText('查看这段说明的原始依据',{exact:true}).click();
  await tabPanel.locator('.card-source-coverage blockquote').getByText('短句检索准确率验证',{exact:true}).waitFor();
  await tabPanel.locator('.card-source-coverage blockquote').getByText(articleMethodEvidence,{exact:true}).waitFor();
  await tabPanel.locator('.card-source-coverage blockquote').getByText(abstractEvidence,{exact:true}).waitFor();
  await selectProjectTab('resources');
  const resources=tabPanel.locator('.card-storage');
  await resources.locator('.resource-totals').getByText('1 GiB',{exact:true}).waitFor();
  await resources.getByText('使用的数据与模型文件',{exact:true}).click();
  await resources.getByText('数据 · 验证录音',{exact:true}).waitFor();
  await resources.getByText('共同引用 · S20、Q2',{exact:true}).waitFor();
  await resources.getByText('参数量待登记',{exact:true}).first().waitFor();
  const overflowFile=resources.getByText('权重候选 · checkpoint-12.bin',{exact:true});
  assert.equal(await overflowFile.isVisible(),false);
  await resources.getByText('查看其余 1 项文件',{exact:true}).click();
  await overflowFile.waitFor();
  await resources.getByText('查看其余 1 项文件',{exact:true}).click();
  await resources.getByText('占用较大的一级子目录',{exact:true}).click();
  const folderBars=resources.locator('.folder-usage-bar > span');
  assert.deepEqual(await folderBars.evaluateAll(bars=>bars.map(b=>b.style.width)),['100%','33.3333%']);
  assert.ok((await folderBars.first().boundingBox()).width>0);
  if(process.env.RESEARCH_WORKSPACE_SCREENSHOTS) {
    await resources.getByText('使用的数据与模型文件',{exact:true}).click();
    await resources.screenshot({path:path.join(process.env.RESEARCH_WORKSPACE_SCREENSHOTS,'resources-'+width+'.png')});
  }
  assert.equal(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth+1),true);
  await selectProjectTab('experiments');
  await tabPanel.getByRole('heading',{name:'全部实验 · 11'}).waitFor();
  const training=tabPanel.locator('.experiment-group').filter({hasText:'训练类'});
  const trainingRows=training.locator('.workbook-experiment');
  assert.equal(await trainingRows.count(),8);
  for (let index=0;index<8;index++) {
    await trainingRows.nth(index).getByText('微调',{exact:true}).waitFor();
    await trainingRows.nth(index).getByText('run-'+index,{exact:true}).waitFor();
  }
  await trainingRows.first().getByText(adverseResult,{exact:true}).waitFor();
  await trainingRows.first().getByText(experimentLimit,{exact:true}).waitFor();
  await trainingRows.first().getByText('设备甲录音',{exact:true}).waitFor();
  await trainingRows.first().getByText('固定留出后增加独立录音',{exact:true}).waitFor();
  await trainingRows.nth(1).getByText('设备乙录音',{exact:true}).waitFor();
  await trainingRows.nth(1).getByText('跨设备独立测试',{exact:true}).waitFor();
  await trainingRows.nth(1).getByText('换设备后仍有错误，尚不能确认适用于更多设备。',{exact:true}).waitFor();
  await trainingRows.first().locator('summary').click();
  assert.equal(await trainingRows.first().getByText('微调',{exact:true}).isVisible(),false);
  await trainingRows.first().locator('summary').press('Enter');
  await trainingRows.first().getByText('微调',{exact:true}).waitFor();
  await training.getByRole('button',{name:/继续显示训练类/}).click();
  assert.equal(await trainingRows.count(),9);
  await trainingRows.nth(8).getByText('微调',{exact:true}).waitFor();
  await trainingRows.nth(8).getByText('run-8',{exact:true}).waitFor();
  await trainingRows.nth(8).locator('summary').click();
  assert.equal(await trainingRows.nth(8).getByText('微调',{exact:true}).isVisible(),false);
  await trainingRows.nth(8).locator('summary').press('Enter');
  await trainingRows.nth(8).getByText('微调',{exact:true}).waitFor();
  await tabPanel.getByText('专有名词有多少？',{exact:true}).waitFor();
  const exploration=tabPanel.locator('.workbook-experiment').filter({hasText:'错误复核'});
  await exploration.locator('summary').click();
  assert.equal(await exploration.getByText('专有名词有多少？',{exact:true}).isVisible(),false);
  await exploration.locator('summary').press('Enter');
  await tabPanel.getByText('专有名词有多少？',{exact:true}).waitFor();
  assert.equal(await detail.locator('.inventory-row-link, .manual-digest').count(),0);
  await selectProjectTab('results');
  await tabPanel.getByText(evaluation.summary,{exact:true}).waitFor();
  assert.equal(await tabPanel.locator('.workbook-figure, .card-other-results, .card-metrics').count(),0,
    '项目结果首页不能混入原始图、架构图、逐项实验结果或未经整理的指标');
  const evaluated=tabPanel.locator('.project-evaluation .project-evaluation-figure');
  assert.equal(await evaluated.count(),5);
  assert.deepEqual(await evaluated.locator('.evaluation-chart').evaluateAll(charts=>charts.map(chart=>chart.dataset.metric)),
    ['准确率','AUC','loss','错误率'],'不同量纲必须分图，缺测不能绘制为零');
  const accuracy=evaluated.filter({hasText:'独立录音上的检索准确率'});
  assert.deepEqual(await accuracy.locator('.evaluation-bar-label strong').allTextContents(),['80%','75%']);
  assert.deepEqual(await accuracy.locator('svg rect').evaluateAll(bars=>bars.map(bar=>bar.getAttribute('width'))),['80','75']);
  assert.deepEqual(await accuracy.locator('.evaluation-axis span').allTextContents(),['0%','50%','100%']);
  await accuracy.getByText('同条件对照',{exact:true}).waitFor();
  await accuracy.getByText('越高越好',{exact:true}).waitFor();
  await accuracy.getByText('查看指标来源',{exact:true}).click();
  await accuracy.getByText('200 条独立测试录音上项目方法准确率 80%，旧方法 75%。',{exact:false}).waitFor();
  await accuracy.getByText('查看指标来源',{exact:true}).click();
  const auc=evaluated.filter({hasText:'录音风险的区分能力'});
  assert.deepEqual(await auc.locator('.evaluation-axis span').allTextContents(),['0','0.5','1']);
  await auc.getByText('0.79317',{exact:true}).waitFor();
  await auc.getByText('尚无同一评测条件下的基线结果。',{exact:true}).waitFor();
  const ratios=await page.evaluate(()=>['准确率','session full@4','召回率','Recall@10','macro-AUC','loss'].map(metric=>{
    const chart=workbookFigures.evaluation({metric,unit:'',comparison:'single_result',values:[{name:'方法',value:.4969,role:'project'}]});
    return {metric,axis:[...chart.querySelectorAll('.evaluation-axis span')].map(el=>el.textContent),width:Number(chart.querySelector('svg rect').getAttribute('width'))};
  }));
  for (const ratio of ratios.filter(item=>item.metric!=='loss')) {
    assert.deepEqual(ratio.axis,['0','0.5','1'],`${ratio.metric} 使用归一化比例完整坐标，不能把 .4969 画成接近满分`);
    assert.ok(Math.abs(ratio.width-49.69)<1e-8);
  }
  assert.deepEqual(ratios.find(item=>item.metric==='loss').axis,['0','0.25','0.5'],'loss 不应被当成归一化比例');
  const loss=evaluated.filter({hasText:'已登记的测试损失'});
  await loss.getByText('0.31234567',{exact:true}).waitFor();
  await loss.getByText('越低越好',{exact:true}).waitFor();
  const zero=evaluated.filter({hasText:'零值与缺测区分'});
  assert.equal(await zero.locator('svg rect').getAttribute('width'),'0');
  assert.equal(await zero.locator('.evaluation-endpoint').count(),1,'实测零值仍应保留可见标记');
  await evaluated.filter({hasText:'尚未完成的评测'}).getByText('尚无可绘制的实测数值。',{exact:true}).waitFor();
  const publicMethods=tabPanel.locator('.project-public-references');
  assert.equal(await publicMethods.locator('.evaluation-chart[data-context="project"]').count(),0,'公开参考中不能混入本项目的对照轴');
  const paperComparison=publicMethods.locator('.published-evaluation-figure');
  assert.equal(await paperComparison.count(),1,'只有同论文、同协议、同指标且同单位的基线可画对照');
  await paperComparison.getByRole('heading',{name:'论文内部对照',exact:true}).waitFor();
  assert.deepEqual(await paperComparison.locator('.evaluation-bar-label strong').allTextContents(),['90%','94.5%']);
  assert.deepEqual(await paperComparison.locator('.evaluation-bar-label small').allTextContents(),['论文基线','论文方法']);
  assert.deepEqual(await paperComparison.locator('.evaluation-axis span').allTextContents(),['0%','50%','100%']);
  assert.equal(await paperComparison.getByText('本项目',{exact:true}).count(),0);
  await publicMethods.getByRole('heading',{name:'公开语音检索方法论文',exact:true}).waitFor();
  await publicMethods.locator('.public-reference-title').getByText('公开方法 A',{exact:true}).waitFor();
  assert.match(await publicMethods.innerText(),/不能据此排名/);
  await publicMethods.getByText('94.5%',{exact:true}).first().waitFor();
  assert.equal(await publicMethods.getByRole('link',{name:'查看论文原文 ↗'}).getAttribute('href'),'https://example.org/research-paper');
  assert.equal(await publicMethods.locator('a[href^="javascript:"]').count(),0);
  if(process.env.RESEARCH_WORKSPACE_SCREENSHOTS) await detail.screenshot({path:path.join(process.env.RESEARCH_WORKSPACE_SCREENSHOTS,'results-'+width+'.png')});
  assert.equal(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth+1),true);
  // Engineering checks never become an overall accuracy chart, even if an inconsistent payload includes a group.
  cardsPayload={...cardWorkbook,projects:cardWorkbook.projects.map(item=>item.id==='S20'
    ? {...item,evaluation:{...evaluation,status:'engineering_only',summary:'只完成了软件迁移核对。',references:[]}} : item)};
  await detail.getByRole('button',{name:'刷新项目详情',exact:true}).click();
  await tabPanel.getByText('只完成了软件迁移核对。',{exact:true}).waitFor();
  assert.equal(await tabPanel.locator('.evaluation-chart').count(),0);
  assert.match(await tabPanel.innerText(),/准确率、AUC 等项目效果需要/);
  assert.match(await tabPanel.innerText(),/当前不能判断与业界领先方法的差距/);
  await selectProjectTab('overview');
  const missingOverview=tabPanel.locator('.project-overview-results');
  await missingOverview.getByRole('heading',{name:'主要结果',exact:true}).waitFor();
  await missingOverview.getByText('尚未登记可核对的项目训练与评测指标。',{exact:true}).waitFor();
  assert.equal(await missingOverview.locator('dl, dd').count(),0,'缺测不能将原始工程记录写成项目效果');
  assert.equal(await missingOverview.getByText('只完成了软件迁移核对。',{exact:true}).count(),0,'不得用工程摘要代替训练和评测数据');
  assert.doesNotMatch(await missingOverview.locator('p').innerText(),/\d/,'缺测说明不能默认填 0 或其他数值');
  const engineeringData={text:'目前尚未登记项目的独立测试准确率、AUC 或训练 loss。需要补充固定测试集上的评测记录，才能判断模型的整体效果。',
    evidence:[{fact_id:'results:1',quote:'当前资料未提供独立测试准确率、AUC 或训练 loss。'}]};
  cardsPayload={...cardsPayload,projects:cardsPayload.projects.map(item=>item.id==='S20'
    ? {...item,evaluation:{...item.evaluation,key_data:engineeringData}} : item)};
  await detail.getByRole('button',{name:'刷新项目详情',exact:true}).click();
  const engineeringOverview=tabPanel.locator('.project-overview-results');
  await engineeringOverview.getByText(engineeringData.text,{exact:true}).waitFor();
  await engineeringOverview.getByRole('heading',{name:'主要结果',exact:true}).waitFor();
  assert.doesNotMatch(await engineeringOverview.locator('p').innerText(),/\d/,'没有训练和评测指标时保留缺失说明，不补数字');
  assert.equal(await engineeringOverview.locator('dl, table, figure').count(),0);
  assert.deepEqual(await tabPanel.locator(proseSelector).allTextContents(),
    [introduction.overview,introduction.method,introduction.progress,introduction.result+' '+introduction.limitation,introduction.next]);
  assert.equal(await engineeringOverview.getByText(engineeringData.evidence[0].quote,{exact:true}).count(),0);
  await selectProjectTab('sources');
  await tabPanel.getByText('查看这段说明的原始依据',{exact:true}).click();
  await tabPanel.locator('.card-source-coverage blockquote').getByText(engineeringData.evidence[0].quote,{exact:true}).waitFor();
  await selectProjectTab('results');
  cardsPayload={...cardWorkbook,projects:cardWorkbook.projects.map(item=>{
    const {evaluation:unusedEvaluation,...legacy}=item; return legacy;
  })};
  await detail.getByRole('button',{name:'刷新项目详情',exact:true}).click();
  await tabPanel.getByRole('heading',{name:'项目指标待整理',exact:true}).waitFor();
  assert.equal(await tabPanel.locator('.workbook-figure, .evaluation-chart').count(),0);
  assert.equal(await tabPanel.getByRole('table',{name:'关键指标及对应评测条件'}).count(),1,'旧版本兼容保留原指标及条件');
  cardsPayload=cardWorkbook;
  await detail.getByRole('button',{name:'刷新项目详情',exact:true}).click();
  await tabPanel.getByText(evaluation.summary,{exact:true}).waitFor();
  await tabPanel.getByRole('link',{name:'核对实验原图与逐条结果 →'}).click();
  await checkProjectView('sources');
  const archive=tabPanel.locator('.project-result-archive');
  assert.equal(await archive.evaluate(el=>el.open),false);
  await archive.getByText('实验原图、原始指标与逐条结果',{exact:true}).click();
  const metricTable=tabPanel.getByRole('table',{name:'关键指标及对应评测条件'});
  const metricRows=await metricTable.locator('tbody tr').evaluateAll(rows=>rows.map(row=>({
    name:row.cells[0].textContent,value:row.cells[1].textContent,
    scope:row.cells[2].querySelector('span')?.textContent,experiment:row.cells[2].querySelector('small')?.textContent
  })));
  assert.deepEqual(metricRows,[
    {name:'错误数',value:'0 条',scope:firstScope,experiment:'对照 0 · run-0'},
    {name:'漏检数',value:'1 条',scope:firstScope,experiment:'对照 0 · run-0'},
    {name:'错误数',value:'2 条',scope:secondScope,experiment:'对照 0 · run-0'},
    {name:'错误数',value:'3 条',scope:firstScope,experiment:'对照 1 · run-1'},
    {name:'错误数',value:'4 条',scope:thirdScope,experiment:'对照 1 · run-1'},
    {name:'耗时',value:'缺测',scope:thirdScope,experiment:'对照 1 · run-1'}
  ],'原始指标可在依据页完整核对，零值与缺测区分，实验和评测条件不混淆');
  const moreResults=tabPanel.locator('.card-other-results');
  await moreResults.getByRole('heading',{name:'已登记的结果',exact:true}).waitFor();
  assert.equal(await moreResults.locator('li').count(),29);
  await moreResults.getByText(historicalResult,{exact:true}).waitFor();
  await moreResults.getByText('对照结果 27',{exact:true}).waitFor();
  await tabPanel.getByRole('img',{name:'三步验证实测'}).waitFor();
  const chart=tabPanel.locator('figure').filter({hasText:'验证准确率'});
  const zoom=chart.getByRole('button',{name:'放大图表 · 验证准确率'});
  await zoom.click();
  await chart.getByRole('dialog',{name:'验证准确率'}).getByRole('img',{name:'三步验证实测'}).waitFor();
  await page.keyboard.press('Escape');
  assert.equal(await zoom.evaluate(el=>document.activeElement===el),true);
  await chart.getByText('绘图数值',{exact:true}).click();
  await chart.getByRole('cell',{name:'缺测',exact:true}).waitFor();
  assert.equal(await tabPanel.getByRole('table',{name:'基线对照'}).getByRole('cell',{name:'0',exact:true}).count(),1);
  assert.equal(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth+1),true);
  await page.reload();
  await checkProjectView('sources');
  assert.equal(await archive.evaluate(el=>el.open),false);
  await archive.getByText('实验原图、原始指标与逐条结果',{exact:true}).click();
  await tabPanel.getByRole('img',{name:'三步验证实测'}).waitFor();
  await selectProjectTab('results');
  await checkProjectView('results');
  await tabPanel.getByText(evaluation.summary,{exact:true}).waitFor();
  await selectProjectTab('overview');
  await page.goBack();
  await checkProjectView('results');
  await page.goForward();
  await checkProjectView();
  await returnToProjects();
  cardsError=503; await board.getByRole('button',{name:'刷新总览'}).click();
  await board.getByText(/仍显示上次读取的项目卡片/).waitFor();
  if(process.env.RESEARCH_WORKSPACE_SCREENSHOTS) await board.screenshot({path:path.join(process.env.RESEARCH_WORKSPACE_SCREENSHOTS,'team-'+width+'.png')});
  cardsError=0;
  await board.locator('.manual-project[data-project="S20"] a.project-card-link').click();
  await checkProjectView();
  await detail.getByRole('link',{name:'查看成员运行与服务器日志'}).click();
  const book=page.locator('#view-notebooks'); await book.locator('svg[aria-label="loss 随训练步数的变化"]').waitFor();
  assert.equal(await book.getByLabel('项目',{exact:true}).inputValue(),'S20');
  await book.getByRole('img',{name:'train_loss 随训练轮次的变化'}).waitFor();
  const curve=book.locator('.observation-card .curve-reading');
  const checkReadings=async()=>{
    assert.equal(await curve.locator('.curve-first').getAttribute('title'),'1.1');
    assert.equal(await curve.locator('.curve-last').getAttribute('title'),'0.8');
    assert.match(await curve.locator('.curve-range').innerText(),/0.*2.*3/);
  };
  await checkReadings();
  await book.locator('.capture-limit').waitFor();
  const rawValues = book.locator('.observation-card .run-values');
  const metricSelect = book.getByLabel('训练过程指标');
  await rawValues.locator('summary').click();
  await rawValues.locator('tbody tr').first().waitFor();
  assert.deepEqual(await rawValues.locator('tbody tr').evaluateAll(rows=>rows.map(r=>[r.cells[1].textContent,r.cells[2].textContent])),[['0','1.1'],['1','0.9'],['2','0.8']]);
  const selectedMetric = await metricSelect.inputValue();
  await metricSelect.selectOption({label:'train_loss · 训练步数'});
  assert.equal(await curve.locator('.curve-first').getAttribute('title'),'0.432198765');
  assert.equal(await curve.locator('.curve-last').count(),0);
  await metricSelect.selectOption(selectedMetric);
  await checkReadings();
  await rawValues.locator('summary').click();
  await metricSelect.focus();
  for (const viewportWidth of [width < 500 ? 1440 : 390, width]) {
    await page.setViewportSize({width:viewportWidth,height:900});
    await page.waitForFunction(() => {
      const svg = document.querySelector('.observation-card .run-plot svg');
      return svg.viewBox.baseVal.width === Math.max(220,Math.min(svg.parentElement.clientWidth,820));
    });
    assert.equal(await rawValues.evaluate(d=>d.open),true);
    assert.equal(await metricSelect.inputValue(),selectedMetric);
    assert.equal(await metricSelect.evaluate(s=>document.activeElement===s),true);
  }
  await rawValues.locator('summary').click();
  await metricSelect.focus();
  latestF1=.82;
  await page.evaluate(()=>window.pollNotebook());await book.locator('.metric-cards dd').getByText('0.82',{exact:true}).waitFor();
  await book.getByLabel('运行 A',{exact:true}).selectOption(makeRun(2).id);
  await book.getByLabel('指标曲线',{exact:true}).selectOption('accuracy');
  runValue=.27;await page.evaluate(()=>window.pollNotebook());
  assert.equal(await book.getByLabel('运行 A',{exact:true}).inputValue(),makeRun(2).id);
  assert.equal(await book.getByLabel('指标曲线',{exact:true}).inputValue(),'accuracy');
  await book.getByLabel('运行 A',{exact:true}).selectOption(makeRun(1).id);
  await book.getByLabel('对照运行 B').selectOption(makeRun(2).id);
  await book.getByLabel('指标曲线',{exact:true}).selectOption('loss');
  assert.equal(await book.getByRole('link',{name:'下载实验本 .ipynb',exact:true}).getAttribute('href'),'api/notebooks/S20/m1/notebook.ipynb');
  assert.equal(await book.getByRole('link',{name:'下载这次实验 .ipynb'}).getAttribute('href'),'api/notebooks/S20/m1/notebook.ipynb?observation=auto-1');
  await book.getByText('项目进展原文 · 1 条',{exact:true}).click();await book.getByText('五折合成验证完成。').waitFor();
  await book.getByText('接入训练',{exact:true}).click();
  const sample=book.locator('pre code').filter({hasText:'from tracking import notebook_run'});
  assert.match(await sample.innerText(),/notebook_run\("S20", "m1"/);
  assert.equal(await book.getByRole('link',{name:'下载 tracking.py'}).evaluate(a=>a.href),prefix+'api/notebooks/tracking.py');
  await page.evaluate(()=>Object.defineProperty(navigator,'clipboard',{configurable:true,value:{writeText:()=>Promise.reject(new Error('unavailable'))}}));
  await book.getByRole('button',{name:'复制 Python 示例'}).click();
  assert.equal(await page.evaluate(()=>window.getSelection().toString()),await sample.innerText());
  assert.equal(await book.locator('.mlflow-panel .run-legend span').count(),2);
  await book.getByRole('button',{name:'加载更早的运行'}).click();
  await book.getByLabel('对照运行 B').selectOption(makeRun(3).id);
  await book.getByText('训练 3 · 产物清单',{exact:true}).click();
  await book.getByText('models/',{exact:true}).click();await book.getByText('models/v1.bin').waitFor();
  await book.getByText('新增实验条目',{exact:true}).click();
  await book.getByLabel('实验标题').fill('复现对照');await book.getByLabel('研究问题').fill('是否可复现？');
  if(process.env.RESEARCH_WORKSPACE_SCREENSHOTS) await book.screenshot({path:path.join(process.env.RESEARCH_WORKSPACE_SCREENSHOTS,'book-'+width+'.png')});
  await book.getByLabel('成员',{exact:true}).selectOption('m2');
  await book.getByText('尚未配置 MLflow 服务。').waitFor();
  await book.getByText('接入训练',{exact:true}).click();
  assert.match(await sample.innerText(),/notebook_run\("S20", "m2"/);
  await book.getByLabel('成员',{exact:true}).selectOption('m1');
  await book.getByRole('button',{name:'保存条目'}).waitFor();
  assert.equal(await book.getByLabel('实验标题').inputValue(),'复现对照');
  await book.getByRole('button',{name:'保存条目'}).click();
  await book.locator('.notebook-entry summary').click();
  await book.getByText('是否可复现？',{exact:true}).waitFor();assert.equal(entries.length,1);
  assert.equal(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth+1),true);
  await page.evaluate(()=>document.documentElement.style.fontSize='200%');
  assert.equal(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth+1),true);
  await page.evaluate(()=>document.documentElement.style.fontSize='');
  await book.getByLabel('项目',{exact:true}).selectOption('Q2');await book.getByText('此项目尚未登记成员。').waitFor();
  const previewLevels=Array(8).fill('语音').concat('认知','认知','模型');
  cardsPayload={...cardWorkbook,projects:previewLevels.map((level,i)=>({
    ...cardWorkbook.projects[0],id:'preview-'+i,name:'样本项目 '+i,level,
  }))};
  await page.goto(prefix+'#team');
  await page.reload();
  const preview=board.locator('.project-preview-grid');
  await preview.locator('[data-project="preview-10"]').waitFor();
  assert.deepEqual(await preview.locator('article').evaluateAll(cards=>cards.map(card=>card.dataset.project)),
    [0,1,2,3,8,10].map(i=>'preview-'+i));
  assert.deepEqual(await preview.locator('.preview-direction').allTextContents(),['语音','语音','语音','语音','认知','模型']);
  const expand=board.locator('button.project-list-toggle');
  await expand.press('Enter');
  assert.equal(await expand.getAttribute('aria-expanded'),'true');
  assert.equal(await expand.evaluate(el=>el===document.activeElement),true);
  assert.equal(await board.locator('section.manual-group').count(),3);
  assert.equal(await board.locator('.manual-project').count(),11);
  await expand.press('Enter');
  assert.equal(await preview.locator('article').count(),6);
  await page.evaluate(()=>{location.hash='team?q='+encodeURIComponent('样本项目');});
  await board.locator('[data-project="preview-7"]').waitFor();
  assert.equal(await board.locator('.manual-project').count(),11);
  assert.equal(await expand.count(),0);
  await page.evaluate(()=>{location.hash='team';});
  await expand.waitFor();
  cardsError=403;
  await board.getByRole('button',{name:'刷新总览'}).click();
  await board.getByText('尚无可展示的项目卡片。').waitFor();
  assert.equal(await board.locator('.workbook-card').count(),0);
  cardsError=0; cardsPayload={mode:'legacy',revision:'old',projects:[]};
  await board.getByRole('button',{name:'刷新总览'}).click();
  await board.getByText('尚无已归并到正式项目的盘点记录。').waitFor();
  assert.equal(await board.locator('.workbook-card').count(),0);
  assert.deepEqual(errors,[]);await page.close();
}
(async()=>{const widths=process.env.RESEARCH_WORKSPACE_WIDTHS?.split(',').map(Number) || [1440,390,320];
  const browser=await chromium.launch({headless:true,executablePath:process.env.RESEARCH_BROWSER_EXECUTABLE});try{for(const width of widths) await check(browser,width);}
  finally{await browser.close();} console.log('Project workspace passed at '+widths.join(', ')+' pixels.');})().catch(e=>{console.error(e);process.exitCode=1;});
