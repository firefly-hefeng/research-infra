const assert = require('node:assert/strict');

module.exports = async function checkAssistant(page) {
  const dialog = page.getByRole('dialog', {name:'Sounex 小助手'});
  const launch = page.getByRole('button', {name:'Sounex 小助手', exact:true});
  const question = page.getByRole('textbox', {name:'你的问题'});
  const send = page.getByRole('button', {name:'发送', exact:true});
  const status = page.locator('#sounex-status');
  const log = page.getByRole('log', {name:'对话记录'});
  const requests = [];
  let responder;
  let waitForRequest;
  await page.route('**/api/sounex-assistant', async route => {
    requests.push({method:route.request().method(), data:route.request().postDataJSON()});
    const reply = await new Promise(resolve => { responder = resolve; waitForRequest(); });
    await route.fulfill({status:reply.status || 200, json:reply.data});
  });
  async function submit(action) {
    const seen = new Promise(resolve => { waitForRequest = resolve; });
    await action();
    await seen;
  }

  await launch.click();
  await dialog.waitFor();
  assert.equal(await question.evaluate(el => el === document.activeElement), true);
  assert.equal(await send.isDisabled(), true);
  assert.match(await dialog.innerText(), /DeepSeek.+团队可见资料/);
  const bounds = await dialog.boundingBox();
  const viewport = page.viewportSize();
  assert.ok(bounds.x >= 0 && bounds.y >= 0 && bounds.x + bounds.width <= viewport.width + 1);
  assert.ok(bounds.y + bounds.height <= viewport.height + 1);
  await dialog.getByRole('button', {name:'如何查找可用的数据集？'}).click();
  assert.equal(await question.inputValue(),'如何查找可用的数据集？');
  assert.equal(requests.length,0);
  await question.fill('第一问');
  await question.dispatchEvent('keydown', {key:'Enter', isComposing:true});
  await question.press('Shift+Enter');
  await question.press('End');
  await question.press('x');
  const submitted = await question.inputValue();
  assert.equal(submitted, '第一问\nx');
  assert.equal(requests.length, 0);
  await submit(() => question.press('Enter'));
  assert.deepEqual(requests[0], {method:'POST', data:{question:submitted, history:[]}});
  assert.equal(await send.isDisabled(), true);
  assert.equal(await question.getAttribute('readonly'), '');
  assert.match(await status.innerText(), /正在查询/);
  await page.locator('#sounex-form').evaluate(el => el.requestSubmit());
  assert.equal(requests.length,1);

  const answer = '回答中的 <b>示例</b> 保留为纯文本。';
  responder({data:{answer,sources:[
    {title:'资料 <b>原件</b>',url:'/papers/#library'},
    {title:'重复来源',url:'/papers/#library'},
    {title:'外部站点',url:'https://example.org/file'},
    {title:'协议相对',url:'//example.org/file'},
    {title:'非页面来源',url:'data:text/plain,sample'}
  ]}});
  await log.getByText(answer,{exact:true}).waitFor();
  assert.equal(await log.locator('b').count(), 0);
  assert.equal(await log.getByRole('link').count(), 1);
  const link = log.getByRole('link',{name:'资料 <b>原件</b>',exact:true});
  assert.equal(new URL(await link.getAttribute('href')).origin, new URL(page.url()).origin);
  assert.equal(new URL(await link.getAttribute('href')).pathname, '/papers/');
  assert.equal(await link.getAttribute('rel'),'noopener noreferrer');
  const popup = page.waitForEvent('popup');
  await link.click();
  const sourcePage = await popup;
  await sourcePage.waitForURL('**/papers/#library');
  await sourcePage.close();

  await question.fill('继续问');
  await submit(() => send.click());
  assert.deepEqual(requests[1].data.history, [
    {role:'user',content:submitted},{role:'assistant',content:answer}
  ]);
  responder({status:503,data:{error:'暂时无法查询，请重试。'}});
  await status.getByText('暂时无法查询，请重试。',{exact:true}).waitFor();
  assert.equal(await question.inputValue(), '继续问');
  assert.equal(await send.isEnabled(), true);
  await submit(() => send.click());
  assert.deepEqual(requests[2].data,requests[1].data);
  responder({data:{answer:'已恢复。',sources:[]}});
  await log.getByText('已恢复。',{exact:true}).waitFor();

  await question.focus();
  await page.keyboard.press('Escape');
  await dialog.waitFor({state:'hidden'});
  assert.equal(await launch.evaluate(el => el === document.activeElement),true);
  await launch.click();
  await log.getByText('已恢复。',{exact:true}).waitFor();
  const longAnswer = '文'.repeat(999) + '📚附注';
  for (let i=3; i<=5; i++) {
    await question.fill('第' + i + '问');
    await submit(() => send.click());
    if (i === 5) {
      const turns = requests.at(-1).data.history;
      assert.equal(turns.length,6);
      assert.equal(turns[0].content,'继续问');
      assert.equal(turns[3].content,'文'.repeat(999) + '📚');
    }
    const reply = i === 3 ? longAnswer : '答复' + i;
    responder({data:{answer:reply,sources:[]}});
    await log.getByText(reply,{exact:true}).waitFor();
  }
  await dialog.getByRole('button',{name:'关闭小助手'}).click();
  await dialog.waitFor({state:'hidden'});
  await page.unroute('**/api/sounex-assistant');
};
