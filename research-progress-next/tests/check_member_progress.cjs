/* Read-only member cards: real routes, source safety, stale responses and narrow screens. */
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const {chromium} = require(process.env.RESEARCH_PLAYWRIGHT_MODULE || 'playwright');
const {assets, browserOptions, teamFixture} = require('./browser_fixture.cjs');
const web = path.resolve(__dirname, '../web');
const roster = [{id:'one',name:'甲同学'}, {id:'two',name:'乙同学'}];

async function run(browser, width) {
  const page = await browser.newPage({viewport:{width,height:1000}});
  page.setDefaultTimeout(5000);
  let fail = false, denied = false, slow = false, revision = 1;
  const errors = [], requests = [];
  page.on('pageerror', error => errors.push(error.message));
  await page.route('**/*', async route => {
    const request = route.request(), url = new URL(request.url());
    requests.push({method:request.method(),path:url.pathname,query:url.search});
    if (url.pathname.endsWith('/api/public')) return route.fulfill({json:{team_name:'成员测试',members:roster,
      week:'2026-W50',date:'2026-12-12',timezone:'Asia/Shanghai',max_report_bytes:65536,max_upload_bytes:20971520,
      max_daily_attachment_bytes:20971520,max_daily_attachments:8,daily_team_sharing:true}});
    if (url.pathname.endsWith('/api/team/member-progress')) {
      const week = url.searchParams.get('week'), member = url.searchParams.get('member');
      if (denied) return route.fulfill({status:403,json:{error:'访问已撤回'}});
      if (fail) return route.fulfill({status:503,json:{error:'暂时不可用'}});
      if (slow && week === '2026-W49') await new Promise(resolve => setTimeout(resolve, 180));
      return route.fulfill({json:{schema_version:1,week,generated_at:'2026-12-12T04:00:00+08:00',status:'ready',
        members:week === '2026-W48' ? [] : roster.filter(person => !member || person.id === member).map(person => ({...person,
          summary:person.id === 'one' ? '研究声音在不同环境中的识别能力。版本 ' + revision + '。<img src=x onerror="window.pwned=1">\n\n完成同一测试集的复核。\n\n补充完成 3 次训练，保留全部训练记录。' : '',
          results:person.id === 'one' ? ['测试集准确率为 82%，样本量为 120。', '验证集 loss 为 0.234。', '独立测试集 AUC 为 0.8123，95% 区间为 0.71–0.90。'] : [],
          next:person.id === 'one' ? '继续检验另一采集环境。\n\n按原评价协议增加 2 次重复实验。' : '',
          updated_at:'2026-12-12T04:00:00+08:00',generation:{status:'generated',model:'DeepSeek'},
          projects:person.id === 'one' ? [{id:'voice',name:'声音基础研究',project_url:'#project?id=voice',notebook_url:'#notebooks?project=voice',mapping_status:'confirmed'},
            {id:'unsafe',name:'安全文本',project_url:'javascript:alert(1)',notebook_url:'data:text/html,unsafe'}] : [],
          mapping:{confirmed:1,pending:person.id === 'one' ? 2 : 0,conflict:0},
          sources:[{id:'ok',label:'训练记录',href:'https://example.test/evidence'}, {id:'bad',label:'不安全依据',href:'javascript:alert(2)'}],
          report_links:{daily:'#team?section=daily&daily_week='+week+'&daily_member='+person.id,
            weekly:'#team?section=weekly&week='+week+'&member='+person.id}
        }))}}).catch(() => {});
    }
    if (url.pathname.endsWith('/api/team/activity')) return route.fulfill({json:{week:'2026-W50',current_week:'2026-W50',
      dates:['2026-12-07','2026-12-08','2026-12-09','2026-12-10','2026-12-11','2026-12-12','2026-12-13'],
      members:roster.map(person => ({...person,days:[],weekly_status:'missing'})),daily_records:[],weekly_reports:[],
      weekly_timetable:{weeks:[],records:[]},selected_weekly:null,selected_daily:null}});
    if (url.pathname.endsWith('/api/team')) return route.fulfill({json:{items:[]}});
    if (url.pathname.endsWith('/api/team/project-mappings')) return route.fulfill({json:{revision:'test',rows:[
      {member_id:'one',source_project_id:'voice-a',project_id:'voice',project_name:'声音基础研究',status:'confirmed',reason:'同一正式项目的训练目录',feishu:{source_url:'https://example.test/project'}},
      {member_id:'one',source_project_id:'voice-b',project_id:'voice',project_name:'声音基础研究',status:'confirmed'},
      {member_id:'two',source_project_id:'other-project',project_id:'other',status:'pending'}]}});
    if (url.pathname.endsWith('/api/progress-digest')) return route.fulfill({json:{document:null,status:{state:'disabled'}}});
    if (url.pathname.endsWith('/api/directions')) return route.fulfill({json:{items:[],unavailable:[]}});
    const fixture = teamFixture(url.pathname);
    if (fixture) return route.fulfill({json:fixture});
    const name = url.pathname === '/progress/' ? 'index.html' : assets.get(url.pathname);
    if (!name) return route.fulfill({status:404,body:''});
    return route.fulfill({contentType:name.endsWith('.js') ? 'text/javascript' : name.endsWith('.css') ? 'text/css' : 'text/html; charset=utf-8',body:fs.readFileSync(path.join(web,name))});
  });
  await page.goto('http://member.test/progress/#team?view=members&week=2026-W50');
  const cards = page.locator('.member-progress-card'), status = page.locator('#member-progress-status');
  await cards.nth(1).waitFor();
  assert.ok(await page.locator('#weekly-progress').isHidden(), 'member query is not interpreted as the weekly report page');
  assert.ok(await page.locator('#progress-overview').isHidden());
  assert.equal(await cards.count(), 2);
  assert.match(await cards.first().innerText(), /准确率为 82%/);
  assert.match(await cards.first().innerText(), /2 条扫描记录待确认/);
  assert.match(await cards.first().innerText(), /Agent 整理 · 待确认 · DeepSeek/);
  assert.match(await cards.nth(1).innerText(), /暂无可展示/);
  assert.equal(await cards.locator('img').count(), 0);
  assert.equal(await page.evaluate(() => window.pwned), undefined);
  assert.equal(await cards.locator('a[href^="javascript:"],a[href^="data:"]').count(), 0);
  assert.equal(await cards.getByText('不安全依据').count(), 0);
  assert.equal(await cards.nth(1).locator('.member-progress-section').count(), 0, 'empty metrics are not rendered as zero or empty fields');
  assert.equal(await cards.first().locator('.member-progress-reports a').count(), 2);
  const longText = [
    ['展开其余进展', '补充完成 3 次训练，保留全部训练记录。'],
    ['展开其余结果', '独立测试集 AUC 为 0.8123，95% 区间为 0.71–0.90。'],
    ['展开其余计划', '按原评价协议增加 2 次重复实验。']
  ];
  assert.equal(await cards.first().locator('.member-progress-summary:visible').count(), 2);
  assert.equal(await cards.first().locator('.member-progress-section').nth(0).locator('p:visible').count(), 2);
  assert.equal(await cards.first().locator('.member-progress-section').nth(1).locator('p:visible').count(), 1);
  for (const [label, completeParagraph] of longText) {
    const paragraph = cards.first().getByText(completeParagraph, {exact:true});
    assert.equal(await paragraph.count(), 1, 'complete evidence text remains in the card');
    assert.ok(await paragraph.isHidden(), 'extra paragraphs start collapsed');
    await cards.first().getByText(label, {exact:true}).click();
    assert.ok(await paragraph.isVisible(), 'expanding preserves the entire numeric sentence');
    await cards.first().getByText(label, {exact:true}).click();
    assert.ok(await paragraph.isHidden());
  }
  await cards.first().getByText('查看当前项目归属', {exact:true}).click();
  await cards.first().getByText('voice-b', {exact:true}).waitFor();
  assert.equal(await cards.first().locator('.member-mapping-rows li').count(), 2, 'multiple roots retain their single canonical project');
  assert.equal(await cards.first().getByText('other-project', {exact:true}).count(), 0, 'mapping details remain scoped to the member');
  assert.equal(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth + 1), true, 'no horizontal overflow at '+width);
  await page.locator('#member-progress-filter').selectOption('one');
  await page.waitForFunction(() => location.hash.includes('member=one') && document.querySelectorAll('.member-progress-card').length === 1);
  assert.match(page.url(), /view=members&week=2026-W50&member=one/);
  await page.locator('#member-progress-prev').click();
  await page.waitForFunction(() => document.querySelector('#member-progress-status').textContent.startsWith('2026-W49'));
  assert.match(page.url(), /week=2026-W49&member=one/);
  await page.goBack();
  await page.waitForFunction(() => document.querySelector('#member-progress-week').value === '2026-W50');
  fail = true;
  await page.locator('#member-progress-refresh').click();
  await status.getByText(/仍显示上次/).waitFor();
  assert.equal(await cards.count(), 1);
  assert.ok(await page.locator('#member-progress-filter').isEnabled());
  fail = false; revision = 2;
  await page.locator('#member-progress-refresh').click();
  await cards.first().getByText(/版本 2/).waitFor();
  slow = true;
  await page.locator('#member-progress-prev').click();
  await page.locator('#member-progress-current').click();
  await page.waitForTimeout(250);
  assert.match(await status.innerText(), /^2026-W50/);
  assert.equal(await page.locator('#member-progress-week').inputValue(), '2026-W50', 'slow history response cannot replace the current week');
  await page.locator('#member-progress-week').fill('2026-W48');
  await page.locator('#member-progress-week').dispatchEvent('change');
  await page.locator('#member-progress-list').getByText(/暂无可展示/).waitFor();
  assert.equal(await cards.count(), 0);
  await page.locator('#member-progress-current').click();
  await cards.first().waitFor();
  denied = true;
  await page.locator('#member-progress-refresh').click();
  await status.getByText(/访问已撤回/).waitFor();
  assert.equal(await cards.count(), 0, 'access withdrawal clears cached evidence');
  denied = false;
  await page.locator('#progress-view-projects').click();
  await page.locator('#hierarchy-board .project-card-cover').first().waitFor();
  assert.ok(await page.locator('#member-progress').isHidden());
  await page.locator('#progress-view-members').click();
  await cards.first().waitFor();
  await cards.first().getByRole('link',{name:'查看周报',exact:true}).click();
  await page.locator('#weekly-progress').waitFor();
  assert.ok(await page.locator('#member-progress').isHidden());
  assert.ok(await page.locator('#progress-view-switch').isHidden());
  assert.deepEqual(errors, []);
  assert.equal(requests.some(request => request.method !== 'GET'), false, 'browsing cards never generates or submits drafts');
  if (process.env.RESEARCH_UI_SCREENSHOT) {
    await page.goto('http://member.test/progress/#team?view=members&week=2026-W50');
    await cards.nth(1).waitFor();
    await page.screenshot({path:process.env.RESEARCH_UI_SCREENSHOT.replace('.png','-'+width+'.png'),fullPage:true});
  }
  await page.close();
}
(async () => {
  const browser = await chromium.launch(browserOptions);
  try { for (const width of [1440, 390]) await run(browser, width); }
  finally { await browser.close(); }
  console.log('Member progress view checks passed (desktop and mobile).');
})().catch(error => { console.error(error); process.exitCode = 1; });
