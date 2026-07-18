const assert = require('node:assert/strict');
const { chromium } = require(process.env.PLAYWRIGHT_CORE_PATH || 'playwright-core');

const BASE_URL = process.env.QA_BASE_URL || 'http://127.0.0.1:18001';
const CHROME = process.env.QA_CHROME || '/Applications/Google Chrome.app/Contents/MacOS/Google Chrome';
const SAMPLE = process.env.QA_SAMPLE || '/private/tmp/whisper-browser-qa-sample.wav';
const USERNAME = process.env.QA_USERNAME;
const PASSWORD = process.env.QA_PASSWORD;
assert(USERNAME && PASSWORD, 'QA_USERNAME and QA_PASSWORD are required');

(async () => {
  const browser = await chromium.launch({ executablePath: CHROME, headless: true });
  const page = await browser.newPage({ viewport: { width: 1280, height: 900 } });
  const consoleErrors = [];
  const cdnRequests = [];
  const createPayloads = [];
  let uploadDoneCalls = 0;
  page.on('console', (message) => {
    if (message.type() === 'error' && !message.text().includes('404')) consoleErrors.push(message.text());
  });
  page.on('request', (request) => {
    if (request.url().includes('cdn.jsdelivr.net/npm/@ffmpeg/core')) cdnRequests.push(request.url());
  });

  await page.goto(`${BASE_URL}/login`);
  await page.locator('#username').fill(USERNAME);
  await page.locator('#password').fill(PASSWORD);
  await page.locator('#btn').click();
  await page.waitForURL(`${BASE_URL}/`);
  assert.equal(await page.locator('#cancel').textContent(), '终止当前任务');

  await page.route('**/api/transcribe_async', async (route) => {
    createPayloads.push(JSON.parse(route.request().postData() || '{}'));
    await route.fulfill({ status: 200, contentType: 'application/json', body: '{"task_id":"qa-task"}' });
  });
  await page.route('**/api/upload_chunk/qa-task', (route) => route.fulfill({
    status: 200, contentType: 'application/json', body: '{"ok":true}',
  }));
  await page.route('**/api/upload_done/qa-task', (route) => {
    uploadDoneCalls += 1;
    return route.fulfill({ status: 200, contentType: 'application/json', body: '{"ok":true}' });
  });
  await page.route('**/api/task/qa-task', (route) => route.fulfill({
    status: 200,
    contentType: 'application/json',
    body: JSON.stringify({ status: 'done', progress: 1, result: { text: 'qa-ok', segments: [] } }),
  }));

  await page.locator('#file').setInputFiles(SAMPLE);
  await page.locator('#btn').click();
  await page.waitForFunction(() => document.querySelector('#text').value === 'qa-ok', null, { timeout: 120000 });

  assert.equal(createPayloads.length, 1);
  assert.match(createPayloads[0].filename, /\.ogg$/);
  assert(cdnRequests.some((url) => url.endsWith('/ffmpeg-core.js')));
  assert(cdnRequests.some((url) => url.endsWith('/ffmpeg-core.wasm')));
  assert.equal(consoleErrors.length, 0, consoleErrors.join('\n'));

  await page.route('https://cdn.jsdelivr.net/npm/@ffmpeg/core**', async (route) => {
    await new Promise((resolve) => setTimeout(resolve, 1500));
    await route.continue().catch(() => {});
  });
  await page.locator('#file').setInputFiles(SAMPLE);
  await page.locator('#btn').click();
  await page.waitForFunction(() => document.querySelector('#status').textContent.includes('CDN'));
  await page.locator('#cancel').click();
  await page.waitForFunction(() => document.querySelector('#status').textContent === '任务已终止');
  await page.waitForTimeout(1800);
  assert.equal(createPayloads.length, 1, 'cancelled preprocessing must not create an upload task');
  assert.equal(await page.locator('#btn').isEnabled(), true);
  assert.equal(await page.locator('#cancel').isDisabled(), true);

  let delayedUploadAttempts = 0;
  await page.route('**/api/upload_chunk/qa-task', async (route) => {
    delayedUploadAttempts += 1;
    await new Promise((resolve) => setTimeout(resolve, 2000));
    await route.fulfill({ status: 200, contentType: 'application/json', body: '{"ok":true}' }).catch(() => {});
  });
  await page.locator('#file').setInputFiles(SAMPLE);
  await page.locator('#btn').click();
  await page.waitForFunction(() => document.querySelector('#status').textContent.includes('开始上传'));
  await page.locator('#cancel').click();
  await page.waitForFunction(() => document.querySelector('#status').textContent === '任务已终止');
  await page.waitForTimeout(2300);
  assert.equal(createPayloads.length, 2);
  assert.equal(delayedUploadAttempts, 1, 'cancelled XHR must not retry');
  assert.equal(uploadDoneCalls, 1, 'cancelled upload must not be finalized');

  await page.unroute('https://cdn.jsdelivr.net/npm/@ffmpeg/core**');
  const failCoreRequest = (route) => route.fulfill({
    status: 503, contentType: 'text/plain', body: 'injected CDN failure',
  });
  await page.route('**/ffmpeg-core.js', failCoreRequest);
  await page.route('**/ffmpeg-core.wasm', failCoreRequest);
  await page.locator('#file').setInputFiles(SAMPLE);
  await page.locator('#btn').click();
  await page.waitForFunction(() => document.querySelector('#text').value === 'qa-ok');
  assert.equal(createPayloads.length, 3);
  assert.match(createPayloads[2].filename, /\.wav$/);

  console.log(JSON.stringify({
    result: 'PASS',
    createdFilename: createPayloads[0].filename,
    cdnRequests,
    cancellation: 'PASS',
    uploadCancellation: 'PASS',
    technicalFailureFallback: 'PASS',
    consoleErrors,
  }, null, 2));
  await browser.close();
})().catch((error) => {
  console.error(error);
  process.exitCode = 1;
});
