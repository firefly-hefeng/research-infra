/* Browser regression for the linked human taxonomy and project/member notebooks. */
const assert = require('node:assert/strict');
const fs = require('node:fs/promises');
const path = require('node:path');
const {chromium} = require(process.env.RESEARCH_PLAYWRIGHT_MODULE || 'playwright');
const web = path.resolve(__dirname, '../web');
const members = [{id:'m1',name:'成员甲'},{id:'m2',name:'成员乙'}];
const project = {id:'S20',name:'声音项目',section:'板块甲',stage:'试验中',route:'转入比较',members:['成员甲'],result:'一个初步结果'};
const other = {id:'Q2',name:'记忆项目',section:'板块乙',stage:'待评估',members:['成员乙']};
const framework = {state:'ready',view_name:'人工全景',observed_at:'2026-11-30',sections:[{id:'s1',label:'板块甲'},{id:'s2',label:'板块乙'}],
  levels:[{id:'first',label:'一级落地',projects:[project]},{id:'second',label:'二级落地',projects:[other]}]};
const makeRun = n => ({id:String(n).repeat(32),name:'训练 '+n,status:'FINISHED',params:{seed:40+n},metrics:{loss:n/10},
  git_commit:'a'.repeat(40),git_dirty:false,start_time:1700000000000,end_time:1700000005000,data_version:'v1'});
async function check(browser,width) {
  const page=await browser.newPage({viewport:{width,height:900}}),errors=[],entries=[];
  page.on('pageerror',error=>errors.push(error.message));
  page.setDefaultTimeout(5000);
  let frameworkAvailable=true;
  const prefix='https://lab.test/progress/';
  await page.route('https://lab.test/**',async route=>{
    const url=new URL(route.request().url()), key=url.pathname.replace('/progress/','');
    const json=(data,status=200)=>route.fulfill({status,json:data});
    if (key==='api/team/framework') return json(frameworkAvailable?framework:{state:'unavailable'});
    if (key==='api/notebooks') return json({projects:[{id:'S20',name:project.name,members},{id:'Q2',name:other.name,members:[]}]});
    if (key==='api/notebooks/S20/m1/entries') { const entry=route.request().postDataJSON(); assert.match(entry.request_id,/^[a-f0-9]{32}$/); entries.push({...entry,id:entry.request_id,created_at:new Date().toISOString()});return json({entry},201); }
    if (key==='api/notebooks/S20/m1') return json({entries,runs:url.searchParams.has('page_token')?[makeRun(3)]:[makeRun(1),makeRun(2)],
      tracking_status:'ok',next_page_token:url.searchParams.has('page_token')?'':'more',more_runs:!url.searchParams.has('page_token')});
    if (key==='api/notebooks/S20/m2') return json({entries:[],runs:[],tracking_status:'not_configured'});
    if (key.endsWith('/history')) return json({points:[{step:0,value:.8},{step:10,value:.3}],truncated:false});
    if (key.endsWith('/artifacts')) return json({artifacts:url.searchParams.has('path')?[{path:'models/v1.bin',is_dir:false}]:[{path:'models',is_dir:true}]});
    if (key==='api/public') return json({team_name:'测试',timezone:'Asia/Shanghai',date:'2026-11-30',week:'2026-W49',members,
      max_daily_attachment_bytes:100000,max_report_bytes:100000,max_upload_bytes:100000});
    if (key==='api/team'||key==='api/directions') return json({items:[]});
    if (key==='api/progress-digest') return json({document:null,status:{state:'pending'}});
    if (key.startsWith('api/')) return json({error:'测试范围外'},404);
    const asset=key===''?'index.html':key.startsWith('assets/')?key.slice(7):null;
    if (!asset || !/^[\w.-]+$/.test(asset)) return route.fulfill({status:404,body:''});
    return route.fulfill({path:path.join(web,asset)});
  });
  await page.goto(prefix+'#team');
  const board=page.locator('#team-hierarchy');
  await board.getByRole('button',{name:'一级落地',exact:true}).waitFor();
  assert.equal(await page.locator('#view-team > section').first().getAttribute('id'),'team-hierarchy');
  assert.deepEqual(await board.locator('.manual-group h3').allTextContents(),['一级落地 · 1 项','二级落地 · 1 项']);
  assert.deepEqual(await board.locator('.stage-bars svg rect').evaluateAll(bars=>bars.map(bar=>bar.getAttribute('width'))),['100','100']);
  await board.getByLabel('所属板块').selectOption('板块乙');
  assert.equal(await board.locator('.manual-project').count(),1);
  await board.getByLabel('所属板块').selectOption('');
  await board.getByRole('button',{name:'一级落地',exact:true}).click();
  await board.locator('.manual-project summary').click();
  await board.getByText('一个初步结果').waitFor();
  frameworkAvailable=false; await board.getByRole('button',{name:'刷新总览'}).click();
  await board.getByText(/仍显示上次读取的快照/).waitFor();
  if(process.env.RESEARCH_WORKSPACE_SCREENSHOTS) await board.screenshot({path:path.join(process.env.RESEARCH_WORKSPACE_SCREENSHOTS,'team-'+width+'.png')});
  await board.getByRole('link',{name:'打开项目实验记录本'}).click();
  const book=page.locator('#view-notebooks'); await book.locator('svg[aria-label="loss 随训练步数的变化"]').waitFor();
  assert.equal(await book.getByLabel('项目',{exact:true}).inputValue(),'S20');
  await book.getByText('接入训练',{exact:true}).click();
  const sample=book.locator('pre code');
  assert.match(await sample.innerText(),/notebook_run\("S20", "m1"/);
  assert.equal(await book.getByRole('link',{name:'下载 tracking.py'}).evaluate(a=>a.href),prefix+'api/notebooks/tracking.py');
  await page.evaluate(()=>Object.defineProperty(navigator,'clipboard',{configurable:true,value:{writeText:()=>Promise.reject(new Error('unavailable'))}}));
  await book.getByRole('button',{name:'复制 Python 示例'}).click();
  assert.equal(await page.evaluate(()=>window.getSelection().toString()),await sample.innerText());
  assert.equal(await book.locator('.run-legend span').count(),2);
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
  await book.getByLabel('项目',{exact:true}).selectOption('Q2');await book.getByText('此项目尚未登记成员。').waitFor();
  assert.deepEqual(errors,[]);await page.close();
}
(async()=>{const browser=await chromium.launch({headless:true});try{for(const width of [1440,390,320]) await check(browser,width);}
  finally{await browser.close();} console.log('Project workspace passed at 1440, 390 and 320 pixels.');})().catch(e=>{console.error(e);process.exitCode=1;});
