/* Resolve account bindings without reassigning a report the user has already started. */
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const {chromium} = require(process.env.RESEARCH_PLAYWRIGHT_MODULE || 'playwright');
const {assets, browserOptions} = require('./browser_fixture.cjs');
const web = path.resolve(__dirname, '../web');

async function check(browser, mode) {
  const page = await browser.newPage({viewport:{width:1000,height:900}});
  page.setDefaultTimeout(5000);
  let identity;
  const errors = [];
  page.on('pageerror', error => errors.push(error.message));
  if (mode === 'remembered') await page.addInitScript(() => localStorage.setItem('research-progress:last-submitted-member', 'two'));
  await page.route('**/*', async route => {
    const pathname = new URL(route.request().url()).pathname;
    if (pathname.endsWith('/api/member-identity')) { identity = route; return; }
    if (pathname.endsWith('/api/public')) return route.fulfill({json:{team_name:'身份测试',members:[{id:'one',name:'甲同学'},{id:'two',name:'乙同学'}],
      week:'2026-W50',date:'2026-12-12',timezone:'Asia/Shanghai',max_report_bytes:65536,max_upload_bytes:20971520,
      max_daily_attachment_bytes:20971520,max_daily_attachments:8,daily_team_sharing:true}});
    const name = pathname === '/progress/' ? 'index.html' : assets.get(pathname);
    if (!name) return route.fulfill({status:404,body:''});
    return route.fulfill({contentType:name.endsWith('.js') ? 'text/javascript' : name.endsWith('.css') ? 'text/css' : 'text/html; charset=utf-8',body:fs.readFileSync(path.join(web,name))});
  });
  await page.goto('http://identity.test/progress/#daily');
  await page.waitForFunction(() => document.querySelector('#daily-member').options.length === 3);
  while (!identity) await new Promise(resolve => setImmediate(resolve));
  if (mode === 'edited') {
    await page.locator('#daily-member').selectOption('two');
    await page.locator('#daily-field-done').fill('本人正在整理的内容');
  } else if (mode === 'typed') {
    await page.locator('#daily-field-done').fill('先记录再选成员');
  }
  await identity.fulfill({json:{authenticated:true,member:mode === 'unbound' ? null : {id:'one',name:'甲同学'}}});
  await page.locator('#daily-identity-status').waitFor();
  if (mode === 'edited') {
    assert.equal(await page.locator('#daily-member').inputValue(), 'two');
    assert.equal(await page.locator('#daily-field-done').inputValue(), '本人正在整理的内容');
    assert.match(await page.locator('#daily-identity-status').innerText(), /甲同学/);
  } else if (mode === 'typed') {
    assert.equal(await page.locator('#daily-member').inputValue(), '');
    assert.equal(await page.locator('#daily-field-done').inputValue(), '先记录再选成员');
  } else if (mode === 'unbound') {
    assert.equal(await page.locator('#daily-member').inputValue(), '');
    assert.match(await page.locator('#daily-identity-status').innerText(), /尚未关联成员/);
  } else {
    assert.equal(await page.locator('#daily-member').inputValue(), 'one');
  }
  assert.equal(await page.locator('#member').inputValue(), mode === 'unbound' ? '' : 'one', 'empty weekly editor uses the authenticated member');
  assert.deepEqual(errors, []);
  await page.close();
}
(async () => {
  const browser = await chromium.launch(browserOptions);
  try { for (const mode of ['empty','remembered','edited','typed','unbound']) await check(browser, mode); }
  finally { await browser.close(); }
  console.log('Report account binding and asynchronous edit preservation checks passed.');
})().catch(error => {console.error(error);process.exitCode=1;});
