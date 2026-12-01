/* ELN browser regression using synthetic API responses; no backend writes or external services. */
const assert = require('node:assert/strict');
const path = require('node:path');
const {chromium} = require(process.env.RESEARCH_PLAYWRIGHT_MODULE || 'playwright');

const web = path.resolve(__dirname, '../web');
const {browserOptions} = require('./browser_fixture.cjs');
const prefix = 'https://lab.test/progress/';
const members = [{id:'m1',name:'成员甲',observation_count:1},{id:'m2',name:'成员乙',observation_count:0}];
const baseTimes = evidence_at => ({started_at:null,completed_at:null,evidence_at,date_kind:'历史结果证据日期（非执行时间）'});
const experiment = (id,name,status,evidence_at) => ({
  schema_version:'1.0',id,project_id:'P1',
  basic:{project:{id:'P1',name:'声音项目'},experiment:{id,kind:'historical_result'},name,owner:'成员甲',collaborators:['成员乙'],
    times:baseTimes(evidence_at),status,question:'能否保留跨设备表现？',hypothesis:'统一划分后结果可复现',purpose:'核对历史基线'},
  datasets:[{name:'保留验证集',source:'本地归档',version:'v1',path:null,time_range:null,sample_size:120,inclusion:null,exclusion:null,
    split:'fold-1',preprocessing:'重采样',features:'log-mel',scripts:[],checksum:'abc',dvc:null}],
  design:{baseline:'旧基线',groups:[],params:{learning_rate:0.001,batch_size:16},model:'AudioNet',seeds:[42],repeats:3,
    metrics:['macro_f1'],success:'达到预设阈值',stop:'三轮',comparison:{protocol:'同一保留集'},code:null,environment:{python:'3.11'},workflow:null,hardware:'GPU'},
  execution:{command:'python train.py',log:'train.log',error:status==='failed'?'数据读取失败':null,resource:null,run_number:null,
    mlflow:{run_id:id==='e1'?'run-123':null,run_url:id==='e1'?'https://mlflow.test/#/experiments/1/runs/run-123':null,tracking_uri:id==='e1'?'https://mlflow.test':null}},
  results:{metrics:[{name:'macro_f1',value:status==='failed'?null:0.87,unit:'score',aggregation:'macro'}],
    tables:[{name:'逐折结果',columns:['fold','macro_f1'],rows:[['fold-1',0.87],['fold-2',0.82]]}],
    statistics:[],artifacts:[{name:'冻结模型',kind:'model',path:'models/frozen.bin',source_id:'artifact-1',availability:'local_original'}],
    comparisons:[],best:status==='failed'?null:'fold-1',metric_text:'五折宏平均 F1 为 0.87'},
  interpretation:{conclusion:status==='failed'?'本次未完成评估':'当前划分支持基线结论 <img src=x onerror=window.injected=true>',
    supports:['保留集结果'],does_not_support:['外部设备泛化'],robustness:['三个随机种子'],negative:['未支持外部泛化'],
    anomalies:['第 2 折波动'],limitations:['历史环境未完整保留'],risks:['设备分布偏移'],review:status==='review'?'待人工复核':'已核对来源',next:'补齐跨设备验证'},
  evidence:[{source_id:'source-'+id,title:'原始结果记录',path:'/private/result.md',availability:id==='e2'?'remote_only_unavailable':'local_original',local_path:id==='e2'?null:'/archive/result.md',sha256:'a'.repeat(64)}],
  missing_fields:[{field:'design.code',reason:'历史缺失'},{field:'basic.times.started_at',reason:'历史缺失'}],
});
const first = experiment('e1','基线实验','historical_result','2026-11-01');
const failed = experiment('e2','失败对照','failed','2026-11-03');
const review = experiment('e3','跨设备复核','needs_review','2026-11-05');
const project = {
  id:'P1',name:'声音项目',direction_id:'D1',owners:['成员甲'],stage:'验证中',question:'声音模型能否跨设备复现？',
  experiment_ids:['e1','e2','e3'],gaps:[{reason:'缺少外部设备结果'}],missing_fields:[{field:'question',reason:'历史缺失'}],
  legacy:{conclusion:'当前证据仅支持保留集结论。',best:'AudioNet / fold-1',reliable:'三个种子结果一致',next:'完成跨设备验证',milestones:'基线复核完成',risks:'外部设备覆盖不足'},
  assets:[{name:'评估脚本',kind:'code',path:'tools/evaluate.py'}],
  physical:[{id:'physical-1',figures:[
    {source_id:'figure-real',title:'真实混淆矩阵',availability:'local_original',local_path:'/archive/confusion.png',sha256:'b'.repeat(64)},
    {source_id:'figure-missing',title:'缺失训练曲线',availability:'remote_only_unavailable',path:'/private/curve.png'},
  ]}],
};
const other = {id:'P2',name:'记忆项目',direction_id:'D2',owners:['成员乙'],stage:'待评估',question:'长期记忆是否稳定？',experiment_ids:[],physical:[],gaps:[],missing_fields:[],assets:[],legacy:{}};
const filters = {directions:[{id:'D1',name:'方向一'},{id:'D2',name:'方向二'}],owners:['成员甲','成员乙'],statuses:['historical_result','failed','needs_review']};
const fullIndex = {
  index:{edition_revision:'synthetic-revision',source_as_of:'2026-11-30',directions:filters.directions},projects:[project,other],experiments:[first,failed,review],
  counts:{projects:2,experiments:3,review:1,failed:1,gaps:5},recent:[review,failed,first],review:[review],failed:[failed],gaps:{projects:[]},
  conflicts:[{type:'来源日期冲突',description:'两个来源的完成日期不一致'}],incomparable:{note:'历史结果缺少完整对齐元数据；未知或不一致时不得排名。',
    pairs:[{project_id:'P1',experiment_ids:['e1','e2'],reasons:['dataset_version_unknown','protocol_unknown']}]},
  completeness:{experiments:[{experiment_id:'e1',project_id:'P1',missing_fields:2}]},filters,
};
function indexFor(params) {
  if (params.get('direction') === 'D2') return {...fullIndex,projects:[other],experiments:[],counts:{projects:1,experiments:0,review:0,failed:0,gaps:0},recent:[],review:[],failed:[],conflicts:[],incomparable:{pairs:[]},assets:[]};
  if (params.get('status') === 'failed') return {...fullIndex,projects:[project],experiments:[failed],counts:{projects:1,experiments:1,review:0,failed:1,gaps:2},recent:[failed],review:[],failed:[failed],conflicts:[],incomparable:{pairs:[]}};
  return fullIndex;
}
const observation = {id:'obs-1',title:'旧成员输出目录',state:'finished',node:'101',directory:'runs/fold-1',metrics:{macro_f1:0.78},history:{},conditions:{seed:42},environment:{},dataset:{},sources:[]};
const memberBook = {project:{id:'P1',name:'声音项目'},member:members[0],observations:[observation],selected_observation:observation,observation_total:1,
  collectors:[],entries:[{id:'note-1',title:'旧成员手记',created_at:'2026-11-01T08:00:00Z',question:'旧深链是否保留？'}],runs:[],tracking_status:'not_configured',reported_progress:{items:[]}};
async function noOverflow(page, label) {
  assert.ok(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth + 1), 'page overflow: ' + label);
  const tables = await page.locator('.eln-table-scroll').evaluateAll(nodes => nodes.map(node => ({client:node.clientWidth,scroll:node.scrollWidth})));
  assert.ok(tables.every(table => table.client > 0 && table.scroll >= table.client), 'result tables must own their scrolling');
}
async function check(browser,width) {
  const page = await browser.newPage({viewport:{width,height:960},hasTouch:width<600});
  const errors = [], apiRequests = [];
  page.on('pageerror',error=>errors.push(error.message));
  page.setDefaultTimeout(6000);
  await page.route('https://lab.test/**',async route=>{
    const url = new URL(route.request().url()), key = url.pathname.replace('/progress/','');
    const json = (data,status=200)=>route.fulfill({status,json:data});
    if (key.startsWith('api/')) apiRequests.push(url.pathname+url.search);
    if (key==='api/public') return json({team_name:'ELN 测试',timezone:'Asia/Shanghai',date:'2026-11-30',week:'2026-W49',members,
      max_daily_attachment_bytes:100000,max_report_bytes:100000,max_upload_bytes:100000});
    if (key==='api/eln') {
      assert.equal(url.searchParams.get('view'), 'compact');
      const compact = {...indexFor(url.searchParams)};
      compact.review = compact.review.map(row => row.id);
      compact.failed = compact.failed.map(row => row.id);
      delete compact.recent;
      delete compact.gaps;
      return json(compact);
    }
    if (key==='api/eln/compare') return json({left:'e1',right:'e3',metric:'macro_f1',reasons:[],delta:0});
    if (key==='api/eln/projects/P1') return json({project,experiments:[first,failed,review],direction:{id:'D1',name:'方向一'}});
    if (key==='api/eln/projects/P2') return json({project:other,experiments:[],direction:{id:'D2',name:'方向二'}});
    if (key==='api/eln/experiments/e1') return json({experiment:first,project});
    if (key==='api/eln/experiments/e2') return json({experiment:failed,project});
    if (key==='api/eln/experiments/e3') return json({experiment:review,project});
    if (key==='api/eln/export.json') return json({filters:Object.fromEntries(url.searchParams),experiments:[]});
    if (key==='api/eln/export.csv') return route.fulfill({contentType:'text/csv',body:'id\n'});
    if (key.startsWith('api/eln/evidence/')) return route.fulfill({contentType:'image/png',body:Buffer.from('iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO+j1S0AAAAASUVORK5CYII=','base64')});
    if (key==='api/notebooks') return json({projects:[{id:'P1',name:'声音项目',members},{id:'P2',name:'记忆项目',members:[]}],capture_snapshot:{last_observed_at:'2026-11-30T08:00:00Z'}});
    if (key==='api/notebooks/P1/m1') return json(memberBook);
    if (key.startsWith('api/')) return json({error:'测试范围外'},404);
    if (key==='') return route.fulfill({path:path.join(web,'index.html')});
    if (key.startsWith('assets/') && /^[\w.-]+$/.test(key.slice(7))) return route.fulfill({path:path.join(web,key.slice(7))});
    return route.fulfill({status:404,body:''});
  });
  await page.route('https://lab.test/platform-theme.css',route=>route.fulfill({contentType:'text/css',body:''}));
  await page.goto(prefix+'#notebooks');
  const book = page.locator('#view-notebooks');
  await book.locator('.eln-overview').waitFor();
  assert.equal(await book.locator('.observation-card').count(),0,'lab overview must not force a member book');
  assert.equal(await book.locator('#notebook-project').inputValue(),'');
  assert.equal(await book.locator('.eln-summary-card').count(),5);
  assert.equal(await book.locator('#eln-recent .eln-record-row').count(),3);
  await book.locator('#eln-failed').getByText('失败对照',{exact:true}).waitFor();
  await book.locator('#eln-conflicts').getByText('不可直接排名',{exact:true}).waitFor();
  assert.match(await book.locator('#eln-conflicts').innerText(),/dataset_version_unknown/);
  assert.equal(await book.locator('a[href^="javascript:"], a:not([href])').count(),0,'ELN links must have safe destinations');
  const runs = book.locator('.eln-run-browser');
  await runs.getByRole('checkbox',{name:'选择 基线实验',exact:true}).check();
  await runs.getByRole('checkbox',{name:'选择 跨设备复核',exact:true}).check();
  await runs.getByRole('button',{name:/对比所选实验/}).click();
  await runs.locator('.eln-comparison-verdict').getByText(/同数据版本/).waitFor();
  assert.equal(await runs.getByRole('checkbox',{name:'选择 失败对照',exact:true}).isDisabled(),true);
  await runs.getByRole('button',{name:'清除选择'}).click();
  await runs.getByRole('searchbox').fill('基线');
  assert.equal(await runs.locator('tbody tr.eln-record-row').count(),1);
  await runs.getByRole('searchbox').fill('');
  await book.locator('.eln-filter-drawer summary').click();
  const exportJson = book.getByRole('link',{name:'导出 JSON',exact:true});
  const exportCsv = book.getByRole('link',{name:'导出 CSV',exact:true});
  assert.equal(await exportJson.getAttribute('href'),'api/eln/export.json');
  assert.equal(await exportCsv.getAttribute('href'),'api/eln/export.csv');

  await book.locator('.eln-filters').evaluate(form=>{
    for(const [key,value] of Object.entries({direction:'D1',project:'P1',owner:'成员甲',status:'failed',from:'2026-11-01',to:'2026-11-30'})) form.elements[key].value=value;
  });
  await book.getByRole('button',{name:'应用筛选',exact:true}).click();
  await page.waitForURL(/#notebooks\?.*view=overview/);
  await book.locator('#eln-recent').getByText('失败对照',{exact:true}).waitFor();
  const filtered = new URL(page.url()).hash.slice(1).split('?')[1];
  const filterParams = new URLSearchParams(filtered);
  for(const [key,value] of Object.entries({direction:'D1',project:'P1',owner:'成员甲',status:'failed',from:'2026-11-01',to:'2026-11-30',view:'overview'})) assert.equal(filterParams.get(key),value);
  await book.locator('.eln-overview').waitFor({state:'visible'});
  await page.waitForFunction(()=>document.querySelectorAll('#eln-recent .eln-record-row').length===1);
  assert.equal(await book.locator('#eln-recent .eln-record-row').count(),1);
  for(const link of [book.getByRole('link',{name:'导出 JSON',exact:true}),book.getByRole('link',{name:'导出 CSV',exact:true})]) {
    const href = await link.getAttribute('href');
    assert.match(href,/status=failed/);assert.match(href,/from=2026-11-01/);assert.match(href,/project=P1/);assert.doesNotMatch(href,/view=overview/);
  }
  assert.ok(apiRequests.some(request=>request.includes('/api/eln?')&&request.includes('to=2026-11-30')));
  await book.getByRole('link',{name:'清除筛选',exact:true}).click();
  await page.waitForFunction(()=>document.querySelectorAll('#eln-recent .eln-record-row').length===3);
  await book.locator('.eln-filter-drawer summary').click();
  await book.locator('.eln-filters').waitFor();
  await book.locator('#eln-filter-direction').selectOption('D2');
  await book.getByText('当前快照未记录失败实验',{exact:true}).waitFor();
  assert.equal(await book.locator('#eln-recent .eln-record-row').count(),0);
  await book.getByRole('link',{name:'清除筛选',exact:true}).click();
  await page.waitForFunction(()=>document.querySelectorAll('#eln-recent .eln-record-row').length===3);
  await book.locator('.eln-summary-card').first().click();
  assert.ok(await book.locator('#eln-projects').isVisible(),'summary cards must drill into details');
  await noOverflow(page,'overview '+width);

  await book.locator('#notebook-project').selectOption('P1');
  await book.locator('.eln-project-view').waitFor();
  assert.match(page.url(),/#notebooks\?project=P1&view=project$/);
  await book.getByText('当前证据仅支持保留集结论。',{exact:true}).waitFor();
  await book.getByText('AudioNet / fold-1',{exact:true}).waitFor();
  assert.equal(await book.locator('.eln-figure img').count(),1,'only a locally available original may become an image');
  assert.equal(await book.locator('.eln-figure img').getAttribute('alt'),'真实混淆矩阵');
  assert.match(await book.locator('.eln-figure img').getAttribute('src'),/api\/eln\/evidence\/figure-real/);
  await book.getByText(/本地原件不可用，仅展示原图元数据/).waitFor();
  assert.equal(await book.locator('.eln-figure img[alt="缺失训练曲线"]').count(),0);
  await book.locator('.eln-table').getByText('fold-2',{exact:true}).first().waitFor();
  await book.locator('.eln-timeline').getByText('失败对照',{exact:true}).waitFor();
  await book.getByText('外部设备覆盖不足',{exact:true}).waitFor();
  await noOverflow(page,'project '+width);

  await book.locator('.eln-timeline').getByRole('link',{name:'基线实验',exact:true}).click();
  await book.locator('.eln-experiment-view').waitFor();
  assert.match(page.url(),/#notebooks\?experiment=e1$/);
  await book.getByRole('tab',{name:'参数与数据'}).click();
  await book.getByText('设计参数',{exact:true}).waitFor();
  await book.getByText('learning_rate',{exact:false}).waitFor();
  await page.keyboard.press('ArrowLeft');
  await book.locator('.eln-metric-cards dd').getByText('0.87',{exact:true}).waitFor();
  await book.getByText('未支持外部泛化',{exact:true}).waitFor();
  await book.getByText('第 2 折波动',{exact:true}).waitFor();
  await book.getByRole('tab',{name:'产物与证据'}).click();
  await book.locator('.eln-missing-list').getByText('design.code',{exact:true}).waitFor();
  assert.equal(await book.getByRole('link',{name:'在 MLflow 中打开运行 ↗',exact:true}).getAttribute('href'),'https://mlflow.test/#/experiments/1/runs/run-123');
  assert.match(await book.getByRole('link',{name:'本实验固定链接',exact:true}).getAttribute('href'),/experiment=e1/);
  assert.match(await book.getByRole('link',{name:'查看本地原件',exact:true}).getAttribute('href'),/api\/eln\/evidence\/source-e1/);
  await book.getByRole('tab',{name:'指标与结论'}).click();
  await book.locator('#notebook-workspace').getByText('失败对照',{exact:true}).last().waitFor();
  assert.equal(await book.locator('.eln-experiment-view img, .eln-experiment-view script').count(),0,'source prose must never become markup');
  assert.equal(await page.evaluate(()=>window.injected),undefined);
  await book.locator('.eln-experiment-view').getByText(/当前划分支持基线结论 <img src=x/).first().waitFor();
  assert.equal(await book.locator('a[href^="javascript:"], a:not([href])').count(),0);
  await noOverflow(page,'experiment '+width);

  await page.goto(prefix+'#notebooks?project=P1&member=m1&observation=obs-1');
  await book.locator('.observation-card').getByText('旧成员输出目录',{exact:true}).waitFor();
  assert.match(page.url(),/member=m1&observation=obs-1/);
  await book.getByText('旧成员手记',{exact:true}).waitFor();
  await book.getByText('接入训练',{exact:true}).click();
  await book.getByText('python -m pip install mlflow==3.18.0',{exact:true}).waitFor();
  await noOverflow(page,'legacy member deep link '+width);
  await book.locator('#notebook-project').selectOption('');
  await book.locator('.eln-overview').waitFor();
  assert.deepEqual(errors,[],'browser errors at '+width+'px');
  await page.close();
  console.log('PASS '+width+'px: overview filters, project, experiment, MLflow, gaps, legacy deep link and overflow');
}
(async()=>{
  const browser = await chromium.launch(browserOptions);
  try {for(const width of [1440,390,320]) await check(browser,width);}
  finally {await browser.close();}
  console.log('ELN workspace passed at 1440, 390 and 320 pixels.');
})().catch(error=>{console.error(error);process.exitCode=1;});
