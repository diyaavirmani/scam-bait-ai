// From dashboard/ after npm ci and npm run build, with playwright-core on NODE_PATH:
// node --test tests/phase1.cjs (optional CHROMIUM_PATH, DASHBOARD_DIST or DASHBOARD_DEV=1).
// All API traffic is intercepted. Only the local Vite server receives requests.
const { before, after, test } = require('node:test');
const assert = require('node:assert/strict');
const path = require('node:path');
const { chromium } = require('playwright-core');

let server, origin, browser;
before(async () => {
  const vite = await import('vite');
  const local = { host: '127.0.0.1', port: 0 };
  server = process.env.DASHBOARD_DEV
    ? await (await vite.createServer({ server: local })).listen()
    : await vite.preview({ configFile: false, preview: local,
        build: { outDir: path.resolve(process.env.DASHBOARD_DIST || '../app/web/dist') } });
  origin = 'http://127.0.0.1:' + server.httpServer.address().port;
  browser = await chromium.launch({ executablePath: process.env.CHROMIUM_PATH });
});
after(async () => {
  await browser?.close();
  if (server?.close) await server.close();
  else server?.httpServer.close();
});

const [A, B, C] = ['a', 'b', 'c'].map(letter => 'c_' + letter.repeat(12));
const now = '2026-06-10T14:00:00Z';
const lead = { network_id: 'net_test', case_ids: [A, B], provisional: true, status: 'lead',
  shared: [{ field: 'email', value: 'sender@example.invalid', case_count: 2 }] };

function fixture() {
  const cases = [A, B, C].map((id, i) => ({
    id, channel: 'telegram', external_id: id, status: 'open', turns: 1, decision_revision: 1,
    verdict: 'scam', fraud_assessment: i === 0 ? 'suspected' : 'confirmed',
    victim_report: i === 2 ? 1 : 0, assistance_kind: i === 2 ? 'help' : '',
    scam_type: 'unknown', updated_at: now, created_at: now,
  }));
  return {
    dashboard: { cases, total_cases: 3, scammer_times: [], definitions: {}, reply_gap_limit_s: 600,
      totals: { suspected_scams: 1, confirmed_scams: 1, victim_reports: 1, needs_review: 0, unknown: 0, not_scam: 0,
        active_conversations: 3, closed_conversations: 0, active_engagements: 1, sender_replies: 0,
        reply_minutes: 0, identifiers_from_sender: 2, model_only_suggestions: 0, undelivered_replies: 0 },
      intel: cases.map((c, i) => ({ case_id: c.id, kind: 'amount', value: 'INR ' + (i + 1), grounded: 1 })),
      feed: cases.map((c, i) => ({ case_id: c.id, id: i + 1, role: 'scammer', text: c.id, ts: now })) },
    details: Object.fromEntries(cases.map(c => [c.id, { case: c, turns: 1, events: [], reviews: [] }])),
    networks: () => [lead], review: () => ({}),
  };
}

async function open(t, f, url) {
  const p = await browser.newPage({ viewport: { width: 1440, height: 1000 } });
  p.setDefaultTimeout(8000);
  const errors = [];
  p.on('pageerror', error => errors.push(error.message));
  t.after(async () => { await p.close(); assert.deepEqual(errors, []); });
  await p.addInitScript(() => {
    window.EventSource = class extends EventTarget {
      constructor() { super(); window.stream = this; queueMicrotask(() => this.onopen?.()); }
      close() {}
    };
  });
  await p.route('**/*', async route => {
    const request = route.request();
    const u = new URL(request.url());
    if (u.origin !== origin) return route.abort();
    const api = u.pathname;
    if (api === '/health') return route.fulfill({ json: { checks: {} } });
    if (!api.startsWith('/api/')) return route.continue();
    const id = api.split('/')[4];
    const json = api === '/api/networks' ? await f.networks()
      : api === '/api/v1/dashboard' ? f.dashboard
      : api.endsWith('/review') ? await f.review(id, request.postDataJSON())
      : f.detail ? await f.detail(id) : f.details[id];
    if (typeof json === 'number' || !json) return route.fulfill({ status: json || 404 });
    return route.fulfill({ json });
  });
  await p.goto(origin + url);
  return p;
}

const emit = (p, type, data = {}) => p.evaluate(ev => {
  window.stream.dispatchEvent(new MessageEvent(ev.type, { data: JSON.stringify(ev) }));
}, { type, case_id: A, data, ts: now });
const seen = (p, text) => p.getByText(text, { exact: true }).first().waitFor();
const button = (p, name) => p.getByRole('button', { name, exact: true });
const pick = (p, id) => p.getByRole('button').filter({ hasText: id }).first().click();
const shown = (p, id) => seen(p, 'Case ' + id);
const note = p => p.getByPlaceholder('Note (why)');
const snapshot = async (p, name) => {
  if (process.env.SCREEN_DIR) await p.screenshot({ path: path.join(process.env.SCREEN_DIR, name + '.png') });
};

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
  assert.equal(p.url(), origin + '/cases?case=' + A);
  await pick(p, B);
  await shown(p, B);
  assert.equal(p.url(), origin + '/cases?case=' + B);
  await pick(p, B);
  await p.reload();
  await shown(p, B);
  await p.goBack();
  await shown(p, A);
  await p.goForward();
  await shown(p, B);
  assert.equal(p.url(), origin + '/cases?case=' + B);
  await snapshot(p, 'case-navigation');
});

test('BUG-07 off-page link, empty page, invalid, unknown and interrupted case loads', async t => {
  const f = fixture();
  f.dashboard.cases = [];
  const p = await open(t, f, '/cases?case=' + C);
  await shown(p, C);
  f.dashboard.cases = [f.details[A].case, f.details[B].case];
  for (const id of ['bad', '', 'c_ffffffffffff']) {
    await p.goto(origin + '/cases?case=' + id);
    await p.getByText(/invalid case|could not be loaded/i).waitFor();
    assert.equal(await p.getByText('Case ' + A).count(), 0);
  }
  const release = Promise.withResolvers();
  f.detail = id => id === A ? release.promise : f.details[id];
  await p.goto(origin + '/cases?tab=fixture');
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
  const p = await open(t, fixture(), '/');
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
