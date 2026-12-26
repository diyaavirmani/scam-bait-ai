const { before, after } = require('node:test');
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
  const p = await browser.newPage({ viewport: f.viewport || { width: 1440, height: 1000 } });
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
    const id = api.split('/')[4];
    if (f.intercept && await f.intercept({ api, id, request, route })) return;
    if (api === '/health') return route.fulfill({ json: { checks: {} } });
    if (!api.startsWith('/api/')) return route.continue();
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

module.exports = { A, B, C, now, lead, fixture, open, emit, seen, button, pick, shown, note, snapshot, get origin() { return origin; } };
