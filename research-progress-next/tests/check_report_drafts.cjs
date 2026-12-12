/* Exercise the actual report editors in Chromium with isolated HTTP responses. */
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const {chromium} = require(process.env.RESEARCH_PLAYWRIGHT_MODULE || 'playwright');
const {assets, browserOptions} = require('./browser_fixture.cjs');
const web = path.resolve(__dirname, '../web');
const keyNames = ['done','results','blockers','next'];
const fields = Object.fromEntries(keyNames.map(k => [k,'记录 '+k]));

async function run(browser, width) {
  const page = await browser.newPage({viewport:{width,height:920}});
  page.setDefaultTimeout(5000);
  const errors = [], requests = [], submitted = [];
  page.on('pageerror', error => errors.push(error.message));
  await page.route('**/*', async route => {
    const req = route.request(), pathname = new URL(req.url()).pathname;
    if (pathname.endsWith('/api/report-draft')) {
      requests.push({data:req.postDataJSON(), method:req.method(), headers:req.headers(),
        reply:(fields, extra = {}) => route.fulfill({json:{fields, ...extra}}).catch(() => {})});
      return;
    }
    if (pathname.endsWith('/api/public')) return route.fulfill({json:{team_name:'成员测试',
      members:[{id:'one',name:'甲同学'},{id:'two',name:'乙同学'}],
      week:'2026-W50',date:'2026-12-07',timezone:'Asia/Shanghai',max_report_bytes:65536,
      max_upload_bytes:20971520,max_daily_attachment_bytes:20971520,max_daily_attachments:8}});
    if (pathname.endsWith('/api/uploads') || pathname.endsWith('/api/daily/uploads')) {
      submitted.push({pathname,type:req.headers()['content-type'],body:req.postData()});
      return route.fulfill({json:{week:'2026-W50',date:'2026-12-07',member_id:'one',summary_status:'ready',
        attachment_count:0,team_visible:true}});
    }
    const name = pathname === '/progress/' ? 'index.html' : assets.get(pathname);
    if (!name) return route.fulfill({status:404,body:''});
    const contentType = name.endsWith('.js') ? 'text/javascript' : name.endsWith('.css') ? 'text/css' : 'text/html';
    return route.fulfill({contentType:contentType+'; charset=UTF-8',body:fs.readFileSync(path.join(web,name))});
  });
  async function start(kind, member, period) {
    const count = requests.length;
    const editor = page.locator(kind === 'daily' ? '#daily-form' : '#report-form');
    const button = editor.getByRole('button',{name:'自动撰写',exact:true});
    await Promise.all([page.waitForRequest(req=>req.url().endsWith('/api/report-draft')),button.click()]);
    while (requests.length === count) await new Promise(resolve => setImmediate(resolve));
    const item = requests[count];
    assert.deepEqual(item.data,{kind,member_id:member,period});
    assert.equal(item.method,'POST');
    assert.equal(item.headers['x-requested-with'],'ResearchWeekly');
    assert.equal(await page.locator('#'+kind+'-draft').isDisabled(),true);
    return item;
  }
  const field = (kind, key) => page.locator('#'+kind+'-field-'+key);
  const status = kind => page.locator('#'+kind+'-draft-status');
  try {
    await page.goto('http://127.0.0.1:38916/progress/#daily');
    const invalid = await start('daily','','2026-12-07');
    await invalid.reply({done:'格式不完整'}, {member_id:'one'});
    await status('daily').getByText(/草稿格式异常/).waitFor();
    assert.equal(await page.locator('#daily-member').inputValue(), '', 'validate payload before selecting the authenticated member');
    const unselected = await start('daily','','2026-12-07');
    await field('daily','results').fill('未选成员时补写的结果');
    await field('daily','blockers').fill('清除');
    await field('daily','blockers').fill('');
    await unselected.reply(fields, {member_id:'one',generation:{status:'factual_fallback'},basis:{notes:2}});
    await status('daily').getByText(/补入 2 个空栏/).waitFor();
    assert.equal(await page.locator('#daily-member').inputValue(), 'one', 'server binding selects the member for an initially blank form');
    assert.equal(await field('daily','results').inputValue(), '未选成员时补写的结果');
    assert.equal(await field('daily','blockers').inputValue(), '', 'cleared fields remain empty after server-selected identity');
    assert.match(await status('daily').innerText(), /原始事实摘录/);
    assert.match(await status('daily').innerText(), /2 条项目笔记/);
    for (const key of keyNames) await field('daily',key).fill('');
    await page.locator('#daily-member').selectOption('one');
    assert.equal(requests.length,2);
    await field('daily','done').fill('人工完成项');
    const pending = await start('daily','one','2026-12-07');
    await field('daily','results').fill('等待中补充');
    await field('daily','blockers').fill('清除测试');
    await field('daily','blockers').fill('');
    await pending.reply(fields);
    await status('daily').getByText(/补入 1 个空栏/).waitFor();
    assert.deepEqual(await Promise.all(keyNames.map(k=>field('daily',k).inputValue())),
      ['人工完成项','等待中补充','','记录 next']);
    assert.equal(submitted.length,0);

    const late = await start('daily','one','2026-12-07');
    await page.locator('#daily-member').selectOption('two');
    await late.reply(fields);
    assert.equal(await field('daily','done').inputValue(),'');
    const none = await start('daily','two','2026-12-07');
    await none.reply(null);
    await status('daily').getByText(/没有可核实/).waitFor();
    assert.equal(await field('daily','next').inputValue(),'');
    await page.locator('#daily-member').selectOption('one');
    assert.equal(await field('daily','results').inputValue(),'等待中补充');
    await page.locator('#daily-date').fill('2026-12-08');
    assert.equal(await field('daily','done').inputValue(),'');
    await page.locator('#daily-date').fill('2026-12-07');
    assert.equal(await field('daily','done').inputValue(),'人工完成项');
    await field('daily','blockers').fill('成员核实的阻塞');
    await page.locator('#daily-submit').click();
    await page.locator('#daily-feedback').getByText(/日报保存成功/).waitFor();
    assert.equal(JSON.parse(submitted[0].body).fields.results,'等待中补充');

    await page.evaluate(()=>{location.hash='upload'});
    await page.locator('#member').selectOption('one');
    await page.locator('#report-file').setInputFiles({name:'weekly.txt',mimeType:'text/plain',buffer:Buffer.from('file')});
    const initial = await start('weekly','one','2026-W50');
    await initial.reply(fields);
    await status('weekly').getByText(/补入 4 个空栏/).waitFor();
    assert.equal(await page.locator('#weekly-mode-form').getAttribute('aria-pressed'),'true');
    await field('weekly','results').fill('本周手工核实的结果');
    const previous = await start('weekly','one','2026-W50');
    await page.locator('#week').fill('2026-W49');
    await previous.reply(fields);
    assert.equal(await field('weekly','results').inputValue(),'');
    await page.locator('#member').selectOption('');
    await page.locator('#weekly-mode-file').click();
    const empty = await start('weekly','','2026-W49');
    await empty.reply(null, {member_id:'one'});
    await status('weekly').getByText(/没有可核实/).waitFor();
    assert.equal(await page.locator('#member').inputValue(), 'one');
    assert.equal(await page.locator('#weekly-mode-form').getAttribute('aria-pressed'), 'true', 'empty evidence switches to the online editor');
    await page.locator('#week').fill('2026-W50');
    assert.equal(await field('weekly','results').inputValue(),'本周手工核实的结果');
    const switching = await start('weekly','one','2026-W50');
    await page.locator('#weekly-mode-file').click();
    await switching.reply(fields);
    assert.equal(await page.locator('#weekly-fields-panel').isHidden(),true);
    assert.equal(await page.locator('#report-file').evaluate(el=>el.files[0].name),'weekly.txt');
    await page.locator('#weekly-mode-form').click();
    await page.locator('#submit-report').click();
    await page.locator('#upload-feedback').getByText(/周报保存成功/).waitFor();
    assert.deepEqual(JSON.parse(submitted[1].body),{member_id:'one',week:'2026-W50',fields:{...fields,results:'本周手工核实的结果'}});
    await page.locator('#weekly-mode-file').click();
    await page.locator('#submit-report').click();
    await page.locator('#upload-feedback').getByText(/周报提交成功/).waitFor();
    assert.match(submitted[2].type,/multipart\/form-data/);
    assert.equal(requests.length,9);
    assert.equal(submitted.length,3);
    assert.deepEqual(errors,[]);
  } finally { await page.close(); }
}

(async () => {
  const browser = await chromium.launch(browserOptions);
  try {
    for (const width of [1440,390,320]) await run(browser,width);
    console.log('Report drafts, member/period switching, manual edits, explicit submissions and file upload passed at 1440/390/320 px.');
  } finally { await browser.close(); }
})().catch(error => {console.error(error);process.exitCode=1;});
