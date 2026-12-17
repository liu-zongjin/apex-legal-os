/* Real AI workspace with an isolated profile, local assets and anonymous API fixtures. */
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const { chromium } = require(process.env.STELLA_PLAYWRIGHT_MODULE || 'playwright');

const origin = 'http://stella-models.test';
const frontend = path.resolve(__dirname, '..', 'frontend');
const flash = { value: 'deepseek-flash', label: 'DeepSeek V4.1 Flash 1214' };
flash.confirmation_version = flash.label;
const existing = { value: 'deepseek-v4-pro', label: 'DeepSeek V4 Pro' };
const added = { value: 'qianwen:qwen-fixture', label: '千问测试模型' };
added.confirmation_version = added.label;
const catalog = {
  default_model: flash.value, default_provider: 'deepseek',
  groups: [{ provider: 'deepseek', label: 'DeepSeek', models: [flash, existing] }],
};
const sent = [], saves = [], errors = [];

async function serve(route) {
  const request = route.request();
  const { origin: host, pathname, searchParams } = new URL(request.url());
  if (host !== origin) return route.abort();
  if (!pathname.startsWith('/api/')) {
    const file = pathname === '/' ? 'index.html' : pathname === '/brand-logo.png' ? 'stella-brand.png' : pathname.replace(/^\/static\//, '');
    const asset = path.resolve(frontend, file);
    if (asset.startsWith(frontend + path.sep) && fs.existsSync(asset) && fs.statSync(asset).isFile()) {
      return route.fulfill({ path: asset });
    }
    return route.fulfill({ status: 404, body: '' });
  }
  let json = {};
  if (pathname === '/api/articles') json = { articles: [], items: [], total: 0, has_more: false };
  if (['/api/domains', '/api/authors', '/api/tag-categories'].includes(pathname)) json = [];
  if (pathname === '/api/skills') json = { skills: [] };
  if (pathname === '/api/search-providers') json = { selected: 'builtin', providers: [] };
  if (pathname === '/api/ai-providers/deepseek/balance') json = { ok: true, balance: 1, currency: 'CNY' };
  if (pathname === '/api/ai-ask/history') json = { conversations: [] };
  if (pathname === '/api/ai-ask-models') json = catalog;
  if (pathname === '/api/ai-providers/sync-models' && request.method() === 'POST' && searchParams.get('ask') === 'true') {
    if (catalog.groups.length === 1) catalog.groups.push({ provider: 'qianwen', label: '千问 AI 平台', models: [added] });
    json = catalog;
  }
  if (pathname === '/api/ai-ask/history/save') {
    const payload = request.postDataJSON();
    saves.push(payload.records.at(-1));
    json = { version: payload.version + 1 };
  }
  if (pathname === '/api/ask') {
    const body = new Response(request.postDataBuffer(), { headers: { 'Content-Type': request.headers()['content-type'] } });
    const form = await body.formData();
    sent.push({ question: form.get('question'), model: form.get('model') });
    json = { answer: '匿名回答' + sent.length, model_used: form.get('model'), sources: [] };
  }
  return route.fulfill({ json });
}

async function run(page) {
  page.setDefaultTimeout(8000);
  page.on('pageerror', error => errors.push(error.message));
  await page.route('**/*', serve);
  await page.addInitScript(host => {
    if (window === window.top && location.origin === host) localStorage.setItem('stella.welcome.dismissed.v1', '1');
  }, origin);
  const input = page.locator('#ask-input');
  const send = page.locator('#ask-send-btn');
  const chat = page.locator('#ask-chat-area');
  const dialog = page.getByRole('alertdialog');
  const select = page.locator('#ask-model-select');
  const picker = page.locator('#ask-model-picker-btn');
  const option = model => page.locator(`#ask-model-menu [data-model-value="${model.value}"]`);

  async function openWorkspace() {
    await page.goto(origin + '/');
    await page.waitForFunction(() => typeof appStartupComplete !== 'undefined' && appStartupComplete);
    await page.evaluate(() => { if (!document.querySelector('#ask-panel.open')) openAskPanel(); });
    await option(added).waitFor({ state: 'attached' });
    assert.equal(await select.inputValue(), flash.value);
  }

  async function checkConfirmation(model, question, decision) {
    const before = [sent.length, saves.length];
    await input.fill(question);
    await send.click();
    await dialog.waitFor();
    assert.ok((await dialog.innerText()).includes(model.label), 'The confirmation must identify the selected model');
    assert.deepEqual([sent.length, saves.length], before, 'A pending confirmation must not submit or persist the question');
    await dialog.locator(`[data-confirm="${decision}"]`).click();
    await dialog.waitFor({ state: 'hidden' });
    if (decision === 'cancel') {
      assert.equal(await input.inputValue(), question);
      assert.equal(await chat.getByText(question, { exact: true }).count(), 0);
      assert.deepEqual([sent.length, saves.length], before);
    }
  }

  async function verifyReply(number, model, question) {
    const answer = chat.getByText('匿名回答' + number, { exact: true });
    await answer.or(dialog).first().waitFor();
    assert.equal(await dialog.count(), 0, 'An unchanged or previously accepted model must not ask again');
    await page.locator('#ask-send-btn:enabled').waitFor();
    assert.equal(sent.length, number);
    assert.deepEqual(sent.at(-1), { question, model: model.value });
    assert.equal(saves.filter(record => record.role === 'user' && record.content === question).length, 1);
  }

  await openWorkspace();
  const first = '匿名首条问题';
  await checkConfirmation(flash, first, 'cancel');
  await checkConfirmation(flash, first, 'accept');
  await verifyReply(1, flash, first);

  // Reopening the client keeps consent for this model version, independent of the current page.
  await openWorkspace();
  await input.fill('同一版本再次提问');
  await input.press('Enter');
  await verifyReply(2, flash, '同一版本再次提问');

  flash.label = flash.confirmation_version = 'DeepSeek V4.1 Flash 1215';
  await page.evaluate(() => window.dispatchEvent(new CustomEvent('apex:ai-models-changed')));
  await picker.getByText(flash.label, { exact: true }).waitFor();
  await checkConfirmation(flash, '同一标识更新版本', 'accept');
  await verifyReply(3, flash, '同一标识更新版本');

  await picker.click();
  await option(added).click();
  await checkConfirmation(added, '首次使用新增模型', 'accept');
  await verifyReply(4, added, '首次使用新增模型');

  await picker.click();
  await option(existing).click();
  await input.fill('原有模型直接提问');
  await send.click();
  await verifyReply(5, existing, '原有模型直接提问');

  flash.label = flash.confirmation_version = 'DeepSeek V4.1 Flash 1214';
  await page.evaluate(() => window.dispatchEvent(new CustomEvent('apex:ai-models-changed')));
  await option(flash).getByText(flash.label, { exact: true }).waitFor({ state: 'attached' });
  await picker.click();
  await option(flash).click();
  await input.fill('曾确认过的版本');
  await send.click();
  await verifyReply(6, flash, '曾确认过的版本');

  // On small screens the full catalog scrolls as a single list.
  for (const id of ['scnet', 'siliconflow', 'ark', 'opencode']) {
    catalog.groups.push({ provider: id, label: id, models: Array.from({length: 32}, (_, i) => ({
      value: id + ':' + i, label: id + ' 示例模型 ' + i,
    })) });
  }
  const last = catalog.groups.at(-1).models.at(-1);
  await page.evaluate(() => window.dispatchEvent(new CustomEvent('apex:ai-models-changed')));
  await option(last).waitFor({ state: 'attached' });
  await page.setViewportSize({ width: 390, height: 844 });
  await page.evaluate(() => toggleAskHistorySidebar(false));
  await picker.click();
  const columns = page.locator('#ask-model-menu-columns');
  assert.ok(await columns.evaluate(el => el.scrollHeight > el.clientHeight));
  await option(last).click();
  assert.equal(await select.inputValue(), last.value);
  await picker.click();
  await page.waitForFunction(value => {
    const selected = document.querySelector('#ask-model-menu .selected');
    const list = document.querySelector('#ask-model-menu-columns').getBoundingClientRect();
    const item = selected?.getBoundingClientRect();
    return selected?.dataset.modelValue === value && item.top >= list.top && item.bottom <= list.bottom + 1;
  }, last.value);
  await picker.click();

  catalog.groups = [];
  await page.evaluate(() => window.dispatchEvent(new CustomEvent('apex:ai-models-changed')));
  await picker.getByText('暂无可选模型', { exact: true }).waitFor();
  await input.fill('所有模型均已隐藏');
  await send.click();
  await page.getByText('暂无可选模型，请先在 AI API 管理中启用模型。').first().waitFor();
  assert.equal(sent.length, 6);
  assert.equal(await input.inputValue(), '所有模型均已隐藏');
  assert.deepEqual(errors, []);
}

module.exports = { origin, catalog, serve };
if (require.main === module) (async () => {
  const browser = await chromium.launch({ headless: true, executablePath: process.env.STELLA_CHROME_EXECUTABLE });
  try {
    await run(await browser.newPage({ viewport: { width: 1440, height: 900 }, serviceWorkers: 'block' }));
    console.log('AI model confirmation passed for cancellation, per-version consent, catalog refresh and new models');
  } finally {
    await browser.close();
  }
})().catch(error => { console.error(error); process.exitCode = 1; });
