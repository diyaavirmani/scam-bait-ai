// Run explicitly against the local Phase 6 fake-provider FastAPI process.
// node tests/phase6-integrated.cjs --url http://127.0.0.1:8906 --out ../out/phase6
// All actions use browser controls. Only fake-provider gates and read-only assertions use HTTP directly.
const assert = require('node:assert/strict');
const fs = require('node:fs/promises');
const path = require('node:path');
const { parseArgs } = require('node:util');
const { chromium } = require('playwright-core');

const BASE = '/api/v1/playground';
const password = process.env.FIXTURE_DASHBOARD_TOKEN;
const desktop = { width: 1440, height: 900 };
const mobile = { width: 390, height: 844 };
const button = (page, name) => page.getByRole('button', { name, exact: true });
const composer = page => page.getByLabel('Fictional incoming message');
const toMS = start => Math.round(performance.now() - start);
const summary = {
  source: 'Local Chromium, compiled frontend, FastAPI, synthetic providers',
  external_calls: 'Disabled', timestamps: 'Milliseconds measured by the local test runner',
  results: {}, scenarios: [], timings: [], screenshots: [],
};
let origin, output, browser;

async function fixture(mode) {
  const response = await fetch(origin + '/__fixture__/' + (mode ? 'mode' : 'metrics'), {
    redirect: 'error', signal: AbortSignal.timeout(5000),
    headers: { 'Content-Type': 'application/json', Authorization: 'Bearer ' + password },
    ...(mode && { method: 'POST', body: JSON.stringify({ mode }) }),
  });
  assert.ok(response.ok, 'Expected the isolated fake-provider fixture server');
  if (!mode) {
    const counts = await response.json();
    assert.equal(typeof counts.calls, 'number');
    return counts;
  }
}

async function waitUntil(read, predicate, description) {
  const start = performance.now();
  do {
    const value = await read();
    if (predicate(value)) return value;
    await new Promise(resolve => setTimeout(resolve, 75));
  } while (toMS(start) < 15000);
  throw Error('Timeout waiting for ' + description);
}

async function get(page, endpoint, expected = 200) {
  const response = await page.request.get(origin + BASE + endpoint, { maxRedirects: 0 });
  assert.equal(response.status(), expected, 'Unexpected status on ' + endpoint);
  if (expected === 200) return response.json();
}

async function entry(viewport = desktop) {
  const context = await browser.newContext({ httpCredentials: {origin,username:'reviewer',password}, viewport, serviceWorkers: 'block', acceptDownloads: true });
  await context.route('**/*', route =>
    new URL(route.request().url()).origin === origin ? route.continue() : route.abort());
  const page = await context.newPage();
  page.setDefaultTimeout(10000);
  page.on('pageerror', err => { summary.pageErrors ??= []; summary.pageErrors.push(err.message.slice(0, 100)); });
  const start = performance.now();
  const ready = page.waitForResponse(r => r.url().endsWith(BASE + '/session') && r.request().method() === 'POST');
  await page.goto(origin + '/playground', { waitUntil: 'domcontentloaded' });
  const session = await (await ready).json();
  await button(page, 'Try a sample investigation').waitFor();
  summary.timings.push({ action: 'catalogue visible', ms: toMS(start),
    dom_ms: Math.round(await page.evaluate(() => performance.getEntriesByType('navigation')[0].domContentLoadedEventEnd)) });
  assert.equal(session.provider, 'simulated', 'Only a simulated provider is allowed');
  assert.equal(session.cases.length, 0);
  return page;
}

async function capture(page, name) {
  const file = name + '.png';
  await page.screenshot({ path: path.join(output, file), fullPage: true });
  summary.screenshots.push(file);
}

async function post(page, endpoint, action) {
  const start = performance.now();
  const [response] = await Promise.all([
    page.waitForResponse(r => r.request().method() === 'POST' && r.url().endsWith(endpoint)), action(),
  ]);
  assert.ok(response.ok(), endpoint + ' returned HTTP ' + response.status());
  const data = await response.json();
  summary.timings.push({ action: endpoint, ms: toMS(start) });
  return data;
}

async function create(page, index) {
  const data = await post(page, '/cases', () => index === undefined
    ? page.locator('.pg-card').first().click() : page.locator('.pg-scenario').nth(index).click());
  await page.locator('.pg-chat').waitFor();
  assert.equal(data.messages.length, 0);
  return data;
}

async function guidedEvidence(page) {
  const session = await get(page, '/session');
  const initial = await create(page, 0);
  const steps = session.scenarios[0].steps;
  for (let step = 0; step < steps - 1; step++) {
    const data = await post(page, '/next', () => button(page, 'Next message').click());
    assert.equal(data.case.id, initial.case.id);
    assert.equal(data.case.step, step + 1);
    if (data.evidence.some(item => item.message_id || item.sources?.length)) return data;
  }
  assert.fail('No linked evidence before the final guided message');
}

async function message(page, text) {
  await composer(page).fill(text);
  const data = await post(page, '/messages', () => button(page, 'Send message').click());
  await page.locator('.pg-incoming').last().waitFor();
  return data;
}

async function finished(page, data) {
  const start = performance.now();
  if (data.case.status !== 'closed') {
    data = await post(page, '/finish', () => button(page, 'Finish investigation').click());
  }
  const result = await waitUntil(() => get(page, '/cases/' + data.case.id),
    value => ['available', 'failed'].includes(value.report_state.status), 'report availability');
  summary.timings.push({ action: 'completion through report read', ms: toMS(start) });
  assert.equal(result.case.status, 'closed');
  assert.equal(result.report_state.status, 'available');
  return result;
}

async function showReport(page) {
  await button(page, 'View report').click();
  await button(page, 'Download PDF').waitFor();
}

async function download(page, type) {
  const file = page.waitForEvent('download');
  await button(page, 'Download ' + type).click();
  const bytes = await fs.readFile(await (await file).path());
  if (type === 'PDF') assert.equal(bytes.subarray(0, 5).toString(), '%PDF-');
  else assert.ok(bytes.includes(',') && bytes.includes('\n'));
  return bytes.length;
}

async function reset(page) {
  await button(page, 'Reset session').click();
  await post(page, '/reset', () => button(page, 'Clear session').click());
  await button(page, 'Try a sample investigation').waitFor();
}

async function source(page) {
  const link = page.locator('.pg-evidence button').first();
  await link.waitFor();
  const text = await link.innerText();
  const id = Number(text.split(' ').at(-1));
  await link.click();
  await page.locator('[data-message-id="' + id + '"][aria-current="true"]').waitFor();
  return id;
}

function record(data) {
  const c = data.case;
  return {
    id: c.scenario, inputs: c.turns, step: c.step, assessment: c.fraud_assessment,
    assistance: c.assistance_kind, interaction: c.interaction_type, completion: c.completion_reason,
    report: data.report_state.status,
    evidence: data.evidence.map(({ kind, value, category, superseded_by }) => ({ kind, value, category, superseded_by })),
  };
}

async function run(name, execute, viewport) {
  const start = performance.now();
  const before = await fixture();
  try {
    const page = await entry(viewport);
    const details = await execute(page);
    summary.results[name] = { success: true, details };
  } catch (err) {
    summary.results[name] = { success: false, reason: err.message.slice(0, 400) };
    process.exitCode = 1;
  } finally {
    const after = await fixture();
    Object.assign(summary.results[name], { ms: toMS(start), model_attempts: after.calls - before.calls });
    console.log(name, summary.results[name].success ? 'passed' : summary.results[name].reason);
    await Promise.all(browser.contexts().map(context => context.close()));
    await fs.writeFile(path.join(output, 'browser.json'), JSON.stringify(summary, null, 2) + '\n');
  }
}

async function runAll() {
  await run('A. First visit', async page => {
    assert.equal(await page.locator('.pg-card').count(), 3);
    assert.equal(await page.locator('.pg-scenario').count(), 8);
    await capture(page, '01-first-visit');
    for (const [width, height] of [[1366, 768], [1280, 800], [1024, 768], [768, 1024],
      [390, 844], [375, 812], [360, 800]]) {
      await page.setViewportSize({ width, height });
      assert.ok(await page.evaluate(() => document.querySelector('main').scrollWidth <= innerWidth + 1));
    }
    await page.setViewportSize(desktop);
    await page.locator('.pg-card').nth(1).click();
    await capture(page, '02-scenarios');
  });

  await run('B. Interactive', async page => {
    let data = await create(page);
    const id = data.case.id;
    const start = performance.now();
    data = await message(page, 'Your application was selected. Pay a refundable deposit of ₹2,400 before the interview.');
    assert.ok(data.messages.some(m => m.role === 'assistant'));
    await page.locator('.pg-evidence').first().waitFor();
    summary.timings.push({ action: 'submit through visible evidence', ms: toMS(start) });
    await capture(page, '03-chat');
    data = await message(page, 'I am calling from the fictional North Elm hiring desk about that deposit.');
    assert.equal(data.case.id, id);
    assert.equal(data.case.turns, 2);
    await capture(page, '06-evidence');
    await source(page);
    await capture(page, '07-source');
    data = await finished(page, data);
    await capture(page, '10-complete');
    await showReport(page);
    await capture(page, '11-report');
    const completed = { ...record(data), pdf_bytes: await download(page, 'PDF'), csv_bytes: await download(page, 'CSV') };
    await reset(page);
    assert.deepEqual((await get(page, '/session')).cases, []);
    await get(page, '/cases/' + id, 404);
    await get(page, '/cases/' + id + '/export.pdf', 404);
    assert.equal(await page.locator('.pg-bubble, .pg-evidence').count(), 0);
    await capture(page, '11-reset');
    return { ...completed, reset: true };
  });

  await run('C. Guided controls', async page => {
    let data = await create(page, 0);
    // Hold the first HTTP dispatch only so the pause can be exercised even with instant local fakes.
    // The unmodified request still runs on FastAPI. No answer is intercepted or substituted.
    const gate = Promise.withResolvers();
    await page.route('**/next', async route => {
      await gate.promise;
      await route.continue();
    }, { times: 1 });
    try {
      await Promise.all([page.waitForRequest(r => r.url().endsWith('/next')), button(page, 'Start').click()]);
      await button(page, 'Pause').click();
    } finally { gate.resolve(); }
    await button(page, 'Resume').waitFor();
    data = await post(page, '/next', () => button(page, 'Next message').click());
    assert.equal(data.case.step, 2);
    await capture(page, '04-guided');
    if (data.case.status !== 'closed') await button(page, 'Resume').click();
    await button(page, 'View report').waitFor();
    data = await finished(page, await get(page, '/cases/' + data.case.id));
    await showReport(page);
    return { ...record(data), pdf_bytes: await download(page, 'PDF') };
  });

  await run('D. Takeover', async page => {
    const progress = await guidedEvidence(page);
    await button(page, 'Take control').click();
    const next = await message(page, 'The training deposit is payable before the interview.');
    assert.equal(next.case.id, progress.case.id);
    assert.equal(next.case.mode, 'interactive');
    assert.equal(next.case.step, progress.case.step);
    assert.equal(next.case.turns, progress.case.turns + 1);
    assert.ok(progress.messages.every(old => next.messages.some(m => old.id === m.id)));
    assert.ok(progress.evidence.every(old => next.evidence.some(e => old.value === e.value)));
    await capture(page, '05-manual');
    return record(await finished(page, next));
  });

  await run('E. Import', async page => {
    await page.locator('.pg-card').nth(2).click();
    await page.getByLabel('Redacted conversation').fill(
      '[2026-06-18T13:00:00Z] Other person: I got a payment request for ₹2,400. Is this genuine?\nMe: Did you send anything?\nOther person: No, I did not.');
    await page.getByLabel('Which speaker sent').selectOption('Other person');
    await button(page, 'Preview conversation').click();
    assert.equal(await page.getByLabel('Speaker for message 2').inputValue(), 'assistant');
    await capture(page, '09-preview');
    const data = await post(page, '/import', () => button(page, 'Analyse conversation').click());
    assert.deepEqual(data.messages.map(m => m.role), ['sender', 'assistant', 'sender']);
    assert.equal(data.case.victim_report, true);
    await capture(page, '09-import');
    return record(await finished(page, data));
  });

  await run('F. Assistance', async page => {
    await create(page);
    const data = await message(page, 'Mere account se ₹15,000 kat gaye hain, ab kya karu?');
    assert.equal(data.case.victim_report, true);
    assert.notEqual(data.case.fraud_assessment, 'confirmed');
    assert.ok(!data.evidence.some(e => e.suspect));
    assert.ok(data.messages.some(m => m.role === 'assistant' && m.text.includes('1930')));
    await capture(page, '08-assistance');
    return record(await finished(page, data));
  });

  await run('G. Legitimate', async page => {
    await create(page);
    const data = await message(page, 'Your electricity bill payment has been received. This is a receipt for your records.');
    assert.equal(data.case.fraud_assessment, 'legitimate');
    assert.ok(!data.evidence.some(e => e.suspect));
    assert.notEqual(data.case.conversation_mode, 'persona');
    return record(await finished(page, data));
  });

  await run('H. Correction', async page => {
    await create(page);
    await message(page, 'Pay the refundable registration fee of ₹1,500 before the interview.');
    const data = await message(page, 'Correction, the registration fee is ₹1,250 instead of ₹1,500.');
    const amounts = data.evidence.filter(e => e.kind === 'amount');
    assert.ok(amounts.some(e => e.value.replace(/,/g, '').includes('1250') && e.category === 'corrected'));
    assert.ok(amounts.some(e => e.value.replace(/,/g, '').includes('1500') && e.superseded_by));
    return record(await finished(page, data));
  });

  await run('I. Provider outage', async page => {
    const created = await create(page);
    let first;
    await fixture('outage');
    try {
      first = await message(page, 'Please send a refundable interview deposit of ₹3,900 today.');
      assert.equal(first.provider, 'limited');
      await page.getByText('Limited AI availability', { exact: true }).waitFor();
      assert.ok(first.evidence.length);
      await capture(page, 'provider-limited');
    } finally { await fixture('normal'); }
    const restored = await message(page, 'We need the deposit for your job application before the interview.');
    assert.equal(restored.case.id, created.case.id);
    assert.equal(restored.provider, 'simulated');
    return { limited: record(first), restored: record(await finished(page, restored)) };
  });

  await run('J. Refresh', async page => {
    await create(page, 0);
    const data = await post(page, '/next', () => button(page, 'Next message').click());
    const before = await fixture();
    await page.reload({ waitUntil: 'domcontentloaded' });
    await button(page, 'Resume').waitFor();
    assert.equal(await page.locator('.pg-bubble').count(), data.messages.length);
    assert.equal(await page.locator('.pg-evidence').count(), data.evidence.length);
    assert.equal((await fixture()).calls, before.calls);
  });

  await run('K. Reset while pending', async page => {
    const old = await create(page);
    await fixture('delay');
    try {
      await composer(page).fill('An interview registration deposit is required today.');
      await button(page, 'Send message').click();
      await waitUntil(() => fixture(), state => state.waiting > 0, 'a delayed provider request');
      const resetStarted = page.waitForRequest(r => r.url().endsWith('/reset'));
      const clear = reset(page);
      await resetStarted;
      await fixture('release');
      await clear;
    } finally {
      await fixture('release');
      await fixture('normal');
    }
    const data = await create(page);
    assert.notEqual(data.case.id, old.case.id);
    assert.deepEqual(data.evidence, []);
    const after = await message(page, 'I want to report a fraud. What should I do?');
    assert.equal(after.case.turns, 1);
    assert.ok(!after.messages.some(m => m.text.includes('interview')));
    assert.equal((await get(page, '/session')).cases.length, 1);
    return record(await finished(page, after));
  });

  await run('L. Visitor isolation', async first => {
    const second = await entry();
    await Promise.all([create(first), create(second)]);
    const [a, b] = await Promise.all([
      message(first, 'Please pay a registration deposit of ₹1,840.'),
      message(second, 'Please pay a registration deposit of ₹2,950.'),
    ]);
    assert.notEqual(a.case.id, b.case.id);
    assert.deepEqual((await get(first, '/session')).cases.map(c => c.id), [a.case.id]);
    assert.deepEqual((await get(second, '/session')).cases.map(c => c.id), [b.case.id]);
    await finished(first, a);
    await finished(second, b);
    await get(first, '/cases/' + b.case.id, 404);
    await get(second, '/cases/' + a.case.id + '/export.pdf', 404);
    await reset(first);
    assert.equal((await get(second, '/cases/' + b.case.id)).report_state.status, 'available');
  });

  await run('M. Mobile', async page => {
    await guidedEvidence(page);
    await button(page, 'Evidence').click();
    await capture(page, '12-mobile-evidence');
    await source(page);
    await button(page, 'Take control').click();
    const after = await message(page, 'The interview deposit is refundable.');
    await capture(page, '12-mobile');
    const closed = await finished(page, after);
    await showReport(page);
    await capture(page, '12-mobile-report');
    assert.equal(await page.evaluate(() => document.querySelector('.pg').scrollWidth <= innerWidth + 1), true);
    await button(page, 'Return to conversation').click();
    await button(page, 'View report').waitFor();
    assert.equal(await button(page, 'Chat').getAttribute('aria-pressed'), 'true');
    assert.deepEqual(await page.locator('.pg-chat [data-message-id]').evaluateAll(
      rows => rows.map(row => Number(row.dataset.messageId))), closed.messages.map(m => m.id));
    assert.equal(await page.evaluate(() => document.querySelector('.pg').scrollWidth <= innerWidth + 1), true);
    await capture(page, '12-mobile-return');
    return { ...record(closed), returnedToChat: true };
  }, mobile);

  await run('N. All guided scenarios', async page => {
    const session = await get(page, '/session');
    assert.deepEqual(session.scenarios.map(s => s.id), [
      'recruitment', 'authority', 'kyc', 'investment', 'assistance', 'notice', 'verification', 'clarification',
    ]);
    for (const [index, scenario] of session.scenarios.entries()) {
      const start = performance.now();
      const before = await fixture();
      try {
        if (index) await button(page, 'New investigation').click();
        const created = await create(page, index);
        assert.equal(created.case.scenario, scenario.id);
        await button(page, 'Start').click();
        await button(page, 'View report').waitFor({ timeout: 20000 });
        const closed = await get(page, '/cases/' + created.case.id);
        assert.equal(closed.case.status, 'closed');
        assert.ok(closed.case.step > 0 && closed.case.step <= scenario.steps);
        const data = await finished(page, closed);
        const after = await fixture();
        summary.scenarios.push({
          ...record(data), title: scenario.title, catalogue_steps: scenario.steps, elapsed_ms: toMS(start),
          attempts: after.calls - before.calls,
        });
      } catch (err) {
        summary.scenarios.push({ id: scenario.id, failure: err.message.slice(0, 300) });
        await page.reload({ waitUntil: 'domcontentloaded' });
      }
    }
    assert.ok(summary.scenarios.every(s => !s.failure));
  });
}

async function main() {
  const { values } = parseArgs({ options: { url: { type: 'string' }, out: { type: 'string' } } });
  assert.match(values.url || '', /^http:\/\/(?:127\.0\.0\.1|localhost):\d{1,5}\/?$/,
    'Provide --url http://127.0.0.1:<port> for the isolated fake-provider server');
  origin = new URL(values.url).origin;
  output = path.resolve(values.out || '../out/phase6');
  assert.ok(password, 'Set a temporary FIXTURE_DASHBOARD_TOKEN for both local processes');
  summary.before = await fixture();
  assert.equal(summary.before.mode, 'normal');
  await fs.mkdir(output, { recursive: true });
  browser = await chromium.launch({
    executablePath: process.env.CHROMIUM_PATH,
    args: ['--disable-background-networking', '--host-resolver-rules=MAP * ~NOTFOUND, EXCLUDE 127.0.0.1, EXCLUDE localhost'],
  });
  try {
    await runAll();
    summary.after = await fixture();
    await fs.writeFile(path.join(output, 'browser.json'), JSON.stringify(summary, null, 2) + '\n');
    assert.ok(!summary.pageErrors?.length, 'Unhandled page errors');
    assert.equal(summary.after.waiting, 0);
  } finally { await browser.close(); }
}

if (!process.env.NODE_TEST_CONTEXT) main().catch(err => {
  console.error(err.message);
  process.exitCode = 1;
});
