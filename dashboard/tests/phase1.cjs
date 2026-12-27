// From dashboard/ after npm ci and npm run build, with playwright-core on NODE_PATH:
// node --test tests/phase1.cjs (optional CHROMIUM_PATH, DASHBOARD_DIST or DASHBOARD_DEV=1).
// All API traffic is intercepted. Only the local Vite server receives requests.
const { test } = require('node:test');
const assert = require('node:assert/strict');
const browser = require('./browser.cjs');
const { A, B, C, now, lead, fixture, open, emit, seen, button, pick, shown, note, snapshot } = browser;

test('BUG-05 review drafts reset on cached and uncached selection', async t => {
  const p = await open(t, fixture(), '/cases?case=' + A);
  await shown(p, A);
  await pick(p, B);
  await shown(p, B);
  await note(p).fill('private draft B');
  await pick(p, A);
  await shown(p, A);
  assert.equal(await note(p).inputValue(), '');
  await note(p).fill('private draft A');
  await pick(p, C);
  await shown(p, C);
  assert.equal(await note(p).inputValue(), '');
});

test('BUG-05 delayed success and failure for A do not change B', async t => {
  const f = fixture();
  const p = await open(t, f, '/cases?case=' + A);
  await shown(p, A);
  await pick(p, B);
  await shown(p, B);
  for (const result of [503, {}]) {
    const received = Promise.withResolvers();
    const release = Promise.withResolvers();
    f.review = (id, body) => { received.resolve([id, body]); return release.promise; };
    await pick(p, A);
    await shown(p, A);
    await note(p).fill('only for A');
    await button(p, 'Confirm scam').click();
    assert.deepEqual(await received.promise, [A, { decision: 'confirmed_scam', note: 'only for A', reviewer: '' }]);
    await pick(p, B);
    await shown(p, B);
    assert.equal(await button(p, 'Confirm scam').isEnabled(), true);
    await pick(p, A);
    await shown(p, A);
    assert.equal(await button(p, 'Confirm scam').isEnabled(), false);
    await pick(p, B);
    await shown(p, B);
    await note(p).fill('keep B');
    const response = p.waitForResponse(r => r.url().endsWith('/review'));
    release.resolve(result);
    await (await response).finished();
    await p.evaluate(() => new Promise(resolve => requestAnimationFrame(() => requestAnimationFrame(resolve))));
    assert.equal(await note(p).inputValue(), 'keep B');
    assert.doesNotMatch(await p.locator('main').innerText(), /review not saved/i);
  }
});

test('BUG-07 Network Leads, selection, refresh, back, forward and no duplicate history', async t => {
  const p = await open(t, fixture(), '/networks');
  await pick(p, A);
  await shown(p, A);
  assert.equal(p.url(), browser.origin + '/cases?case=' + A);
  await pick(p, B);
  await shown(p, B);
  assert.equal(p.url(), browser.origin + '/cases?case=' + B);
  await pick(p, B);
  await p.reload();
  await shown(p, B);
  await p.goBack();
  await shown(p, A);
  await p.goForward();
  await shown(p, B);
  assert.equal(p.url(), browser.origin + '/cases?case=' + B);
  await snapshot(p, 'case-navigation');
});

test('BUG-07 off-page link, empty page, invalid, unknown and interrupted case loads', async t => {
  const f = fixture();
  f.dashboard.cases = [];
  const p = await open(t, f, '/cases?case=' + C);
  await shown(p, C);
  f.dashboard.cases = [f.details[A].case, f.details[B].case];
  for (const id of ['bad', '', 'c_ffffffffffff']) {
    await p.goto(browser.origin + '/cases?case=' + id);
    await p.getByText(/invalid case|could not be loaded/i).waitFor();
    assert.equal(await p.getByText('Case ' + A).count(), 0);
  }
  const release = Promise.withResolvers();
  f.detail = id => id === A ? release.promise : f.details[id];
  await p.goto(browser.origin + '/cases?tab=fixture');
  await p.waitForURL(/case=c_a+/);
  await pick(p, B);
  await shown(p, B);
  assert.equal(new URL(p.url()).searchParams.get('tab'), 'fixture');
  const done = p.waitForResponse(r => r.url().endsWith('/' + A));
  release.resolve(f.details[A]);
  await (await done).finished();
  await shown(p, B);
  f.detail = id => id === A ? f.details[B] : f.details[id];
  await pick(p, A);
  await p.getByText(/could not be loaded/i).waitFor();
  assert.equal(await p.getByText('Case ' + B).count(), 0);
  f.detail = id => f.details[id];
  await button(p, 'Retry').click();
  await shown(p, A);
});

test('BUG-06 outdated report remains dated, with safe failure and live lifecycle updates', async t => {
  const f = fixture();
  const d = f.details[A];
  const report = { version: 1, summary: 'First report' };
  d.case.summary = report.summary;
  d.events = [{ type: 'case.summary', ts: now, data: { report } },
    { type: 'case.summary', ts: now, data: { report: null, report_error: 'private exception' } }];
  d.report_state = { status: 'outdated', report, generated_at: now, error: 'private exception' };
  const p = await open(t, f, '/cases?case=' + A);
  await seen(p, report.summary);
  const text = await p.locator('main').innerText();
  assert.match(text, /outdated/i);
  assert.match(text, /newer report could not be generated/i);
  assert.match(text, /generated .+ IST/i);
  assert.doesNotMatch(text, /private exception/);
  assert.equal(text.split(report.summary).length, 2);
  await p.getByText(report.summary, { exact: true }).scrollIntoViewIfNeeded();
  await snapshot(p, 'outdated-report');
  delete d.report_state;
  await p.reload();
  await seen(p, 'Outdated');
  assert.doesNotMatch(await p.locator('main').innerText(), /private exception/);
  for (const status of ['not_generated', 'generating', 'available', 'failed']) {
    d.report_state = { status, report: status === 'available' ? { summary: 'New report' } : null };
    await emit(p, 'case.summary', { report_status: status });
    await seen(p, status[0].toUpperCase() + status.slice(1).replace('_', ' '));
    if (status === 'available') await seen(p, 'New report');
    assert.doesNotMatch(await p.locator('main').innerText(), /First report/);
  }
});

test('BUG-08 failure, retry to empty, refresh, stale warning, malformed data and recovery', async t => {
  const f = fixture();
  f.networks = () => 503;
  const p = await open(t, f, '/networks');
  await p.getByText(/could not|no shared identifiers/i).first().waitFor();
  assert.doesNotMatch(await p.locator('main').innerText(), /no shared identifiers/i);
  const release = Promise.withResolvers();
  let calls = 0;
  f.networks = () => { calls++; return release.promise; };
  await button(p, 'Retry').evaluate(b => { b.click(); b.click(); });
  await p.getByText(/retrying/i).waitFor();
  release.resolve([]);
  await p.getByText(/no shared identifiers/i).waitFor();
  assert.equal(calls, 1);
  f.networks = () => [lead];
  await button(p, 'Refresh').click();
  await seen(p, lead.network_id);
  for (const invalid of [503, {}, [{ ...lead, shared: [null] }]]) {
    f.networks = () => invalid;
    await button(p, 'Refresh').click();
    await p.getByText(/may be outdated/i).waitFor();
    await seen(p, lead.network_id);
    assert.match(await p.locator('main').innerText(), /last refreshed .+ IST/i);
    await snapshot(p, 'network-stale');
    f.networks = () => [lead];
    await button(p, 'Retry').click();
    await button(p, 'Refresh').waitFor();
    assert.doesNotMatch(await p.locator('main').innerText(), /may be outdated/i);
  }
});

test('BUG-08 newer network event wins over an earlier slow request', async t => {
  const f = fixture();
  const release = Promise.withResolvers();
  const started = Promise.withResolvers();
  f.networks = () => { started.resolve(); return release.promise; };
  const p = await open(t, f, '/networks');
  await started.promise;
  await p.getByText(/loading network/i).waitFor();
  f.networks = () => [lead];
  await emit(p, 'network.updated', { network_id: lead.network_id });
  await seen(p, lead.network_id);
  release.resolve([]);
  await button(p, 'Overview').click();
  await button(p, 'Network Leads').click();
  await seen(p, lead.network_id);
  await seen(p, 'Provisional lead, unreviewed');
});

test('BUG-02 suspicion and assistance stay separate from confirmed fraud', async t => {
  const p = await open(t, fixture(), '/dashboard');
  await seen(p, 'Confirmed scams');
  const summary = await p.locator('main').innerText();
  assert.match(summary, /1\s+Suspected scams/);
  assert.match(summary, /1\s+Confirmed scams/);
  assert.match(summary, /1\s+Victim assistance/);
  assert.doesNotMatch(summary, /Scammer,/);
  await snapshot(p, 'classification');
  await seen(p, 'suspected scam');
  await seen(p, 'assistance');
  await button(p, 'Intelligence').click();
  await seen(p, 'INR 2');
  assert.doesNotMatch(await p.locator('main').innerText(), /INR [13]/);
  await button(p, 'Suspected scams').click();
  await seen(p, 'INR 1');
  assert.doesNotMatch(await p.locator('main').innerText(), /INR [23]/);
  await button(p, 'Cases and Export').click();
  await shown(p, A);
  await p.getByText(/suspected scam/i).first().waitFor();
  const label = p.getByRole('button').filter({ hasText: A });
  await emit(p, 'case.state', { revision: 3, state: { fraud: 'legitimate', verdict: 'not_scam' } });
  await label.getByText('legitimate').waitFor();
  await emit(p, 'case.state', { revision: 2, state: { fraud: 'confirmed', verdict: 'scam' } });
  await label.getByText('legitimate').waitFor();
  await pick(p, C);
  await shown(p, C);
  assert.doesNotMatch(await p.locator('main').innerText(), /reported losing money/i);
});
