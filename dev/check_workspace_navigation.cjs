/* Run against the local gateway started by dev/start.ps1. Uses a fresh browser context. */
const assert = require('node:assert/strict');
const { chromium } = require(process.env.RESEARCH_PLAYWRIGHT_MODULE || 'playwright');
const origin = 'http://127.0.0.1:18081';

const entries = [
  {name: '工作台', hash: '#overview', content: '#overview'},
  {name: '数据管理', hash: '#data-platform', content: '#resource-library'},
  {name: '团队进度', hash: '#progress/team', frame: '团队进度', content: '#view-team'},
  {name: '文献管理', hash: '#papers/discover', frame: '文献管理', content: '#discovery-view'},
  {name: '服务器资源', hash: '#servers', content: '#servers'},
  {name: '文档中心', hash: '#documents', landing: '#documents/wwm-wiki', content: '#documents'},
];

async function checkAllWorkspaces(browser) {
  const page = await browser.newPage();
  const rail = page.locator('.platform-navigation');
  const names = entries.map(entry => entry.name);
  let documents = 0;
  page.on('request', request => {
    if (request.isNavigationRequest() && request.frame() === page.mainFrame()) documents++;
  });
  async function check(entry) {
    await page.waitForURL(origin + '/' + (entry.landing || entry.hash));
    await rail.getByRole('link', {name: entry.name, exact: true, current: 'page'}).waitFor();
    assert.equal(await rail.locator('[aria-current="page"]').count(), 1);
    const scope = entry.frame ? page.frameLocator('iframe[title="' + entry.frame + '"]:visible') : page;
    await scope.locator(entry.content).waitFor();
    if (entry.name === '团队进度') {
      assert.equal(await scope.locator('#progress-workspace-link').innerText(), entry.name);
    }
  }
  for (const from of entries) {
    await page.goto(origin + '/' + from.hash);
    await page.reload();
    await check(from);
    const loaded = documents;
    const initialRail = await rail.elementHandle();
    assert.deepEqual(await rail.getByRole('link').allInnerTexts(), names);
    assert.deepEqual(await rail.locator('a').evaluateAll(links => links.map(link => link.hash)), entries.map(entry => entry.hash));
    for (const to of entries) {
      await rail.getByRole('link', {name: to.name, exact: true}).click();
      await check(to);
      if (to !== from) {
        await page.goBack();
        await check(from);
      }
    }
    assert.equal(documents, loaded, from.name + '发生整页跳转');
    assert.ok(await initialRail.evaluate(node => node === document.querySelector('.platform-navigation')));
  }
  await page.close();
}

async function checkNavigation(browser) {
  const page = await browser.newPage();
  const rail = page.locator('.platform-navigation');
  const tab = name => rail.getByRole('link', { name, exact: true });
  const child = title => page.frameLocator('iframe[title="' + title + '"]');
  await page.goto(origin + '/papers/#screen');
  await page.waitForURL(origin + '/#papers/screen');
  await child('文献管理').locator('#screen-view').waitFor();
  const originalRail = await rail.elementHandle();
  const historyAtStart = await page.evaluate(() => history.length);

  await tab('团队进度').click();
  await page.waitForURL(origin + '/#progress/team');
  await child('团队进度').locator('#view-team').waitFor();
  await child('团队进度').locator('progress-sidebar').waitFor({state: 'hidden'});
  await page.locator('#progress-navigation').getByRole('link', { name: '提交日报' }).click();
  const draft = child('团队进度').locator('#daily-field-done');
  await draft.fill('未提交的本地导航测试');
  await tab('数据管理').click();
  await page.waitForURL(origin + '/#data-platform');
  assert.equal(await page.locator('#module-workspace iframe:visible').count(), 0);
  assert.equal(await page.evaluate(() => history.length), historyAtStart + 3);

  await page.goBack();
  await page.waitForURL(origin + '/#progress/daily');
  assert.equal(await draft.inputValue(), '未提交的本地导航测试');
  assert.equal(await tab('团队进度').getAttribute('aria-current'), 'page');
  await page.goForward();
  await page.waitForURL(origin + '/#data-platform');
  await tab('文献管理').click();
  await child('文献管理').locator('#discovery-view').waitFor();
  assert.equal(await page.locator('#module-workspace iframe').count(), 2);
  assert.equal(await page.locator('#module-workspace iframe:visible').count(), 1);
  assert.ok(await originalRail.evaluate(node => node === document.querySelector('.platform-navigation')));

  await child('文献管理').locator('#nav-screen').click();
  await page.waitForURL(origin + '/#papers/screen');
  await page.goBack();
  await page.waitForURL(origin + '/#papers/discover');
  await tab('团队进度').click();
  const progressNav = page.locator('#progress-navigation');
  const notebooks = progressNav.getByRole('link', {name: '实验记录本', exact: true});
  await notebooks.click();
  await page.waitForURL(origin + '/#progress/notebooks');
  await page.reload();
  await child('实验记录本').locator('#view-notebooks').waitFor();
  assert.equal(await tab('团队进度').getAttribute('aria-current'), 'page');
  assert.equal(await notebooks.getAttribute('aria-current'), 'page');
  assert.equal(await child('实验记录本').locator('#progress-workspace-link').innerText(), '团队进度');
  assert.equal(await child('实验记录本').locator('#progress-crumb:visible').innerText(), '实验记录本');
  await page.goBack();
  await page.waitForURL(origin + '/#progress/team');
  await child('团队进度').locator('#view-team').waitFor();
  assert.equal(await progressNav.getByRole('link', {name: '进度总览'}).getAttribute('aria-current'), 'page');
  await page.goForward();
  await page.waitForURL(origin + '/#progress/notebooks');
  await child('实验记录本').locator('#view-notebooks').waitFor();

  // Use a fresh page to exercise past bookmarks, refresh and the mobile rail.
  const mobile = await browser.newPage({ viewport: { width: 390, height: 844 } });
  await mobile.goto(origin + '/progress?v=1#daily');
  await mobile.waitForURL(origin + '/?v=1#progress/daily');
  await mobile.reload();
  await mobile.frameLocator('iframe[title="团队进度"]').locator('#view-daily').waitFor();
  const mobileRail = mobile.locator('.platform-navigation');
  await mobileRail.getByRole('link', { name: '文献管理' }).click();
  await mobile.waitForURL(origin + '/?v=1#papers/discover');
  await mobile.frameLocator('iframe[title="文献管理"]').locator('#discovery-view').waitFor();
  assert.equal(await mobile.locator('#module-workspace iframe:visible').count(), 1);
  assert.ok(await mobile.evaluate(() => document.documentElement.scrollWidth <= innerWidth));
}

async function checkUnavailableModule(browser) {
  const page = await browser.newPage();
  const moduleRequest = '**/progress/?workspace=1';
  await page.route(moduleRequest, route => route.fulfill({ status: 503, contentType: 'text/html', body: '<p>503</p>' }));
  await page.goto(origin + '/#progress/team');
  const retry = page.getByRole('button', { name: '重试' });
  await retry.waitFor();
  await page.unroute(moduleRequest);
  await retry.click();
  await page.frameLocator('iframe[title="团队进度"]').locator('#view-team').waitFor();
  assert.equal(await page.locator('#module-workspace iframe').count(), 1);
  assert.equal(page.url(), origin + '/#progress/team');
}

async function checkBookmarksAndLocalLinks(browser) {
  const page = await browser.newPage();
  await page.goto(origin + '/index.html#papers/catalog?year=2020');
  await page.waitForURL(origin + '/#papers/catalog?year=2020');
  const library = page.frameLocator('iframe[title="文献管理"]');
  await library.locator('#nav-screen').click();
  await page.waitForURL(origin + '/#papers/screen');
  await page.goBack();
  await page.waitForURL(origin + '/#papers/catalog?year=2020');

  await page.goto(origin + '/progress/#notebooks?view=project');
  await page.waitForURL(origin + '/#progress/notebooks?view=project');
  await page.frameLocator('iframe[title="实验记录本"]').locator('#view-notebooks').waitFor();
  await page.locator('.platform-navigation').getByRole('link', {name: '团队进度', current: 'page'}).waitFor();
  await page.locator('#progress-navigation').getByRole('link', {name: '实验记录本', current: 'page'}).waitFor();
  await page.locator('.platform-navigation').getByRole('link', {name: '数据管理'}).click();
  await page.getByRole('link', {name: '补充资料', exact: true}).click();
  await page.waitForURL(origin + '/#ingestion');
  await page.locator('#legacy-data-workspace #ingestion').waitFor();
  await page.goBack();
  await page.waitForURL(origin + '/#data-platform');
  await page.locator('#resource-library').waitFor();

  await page.goto(origin + '/papers/manage#workspace');
  await page.locator('#public-library-link').waitFor({state: 'attached'});
  assert.equal(page.url(), origin + '/papers/manage#workspace');
  assert.deepEqual(await page.locator('.platform-navigation a').allTextContents(), entries.map(entry => entry.name));
  await page.close();
}

async function checkLoginReturn(browser) {
  const page = await browser.newPage();
  const expired = route => route.fulfill({status: 401, json: {error: 'feishu_login_required'}});
  await page.route('**/progress/api/public', expired);
  await page.route('**/papers/api/catalog', expired);
  await page.goto(origin + '/?v=1#progress/daily');
  for (const [title, hash] of [['团队进度', '#progress/daily'], ['文献管理', '#papers/discover']]) {
    if (title === '文献管理') await page.locator('.platform-navigation').getByRole('link', {name: title}).click();
    const link = page.frameLocator('iframe[title="' + title + '"]').locator('a[href*="/auth/login?"]').first();
    await link.waitFor();
    const url = new URL(await link.getAttribute('href'), origin);
    assert.equal(url.searchParams.get('return_to'), '/?v=1' + hash);
  }
  await page.close();
}

(async () => {
  const browser = await chromium.launch({ executablePath: process.env.RESEARCH_BROWSER_EXECUTABLE });
  try {
    await checkAllWorkspaces(browser);
    await checkNavigation(browser);
    await checkBookmarksAndLocalLinks(browser);
    await checkLoginReturn(browser);
    await checkUnavailableModule(browser);
    console.log('六个工作区的 36 种入口组合通过。实验记录本子导航、刷新、前进后退、草稿、旧书签、独立管理页和手机导航通过。');
  } finally {
    await browser.close();
  }
})().catch(error => { console.error(error); process.exitCode = 1; });
