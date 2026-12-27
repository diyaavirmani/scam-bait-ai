// NODE_PATH pointing at playwright-core, optional DASHBOARD_DIST, CHROMIUM_PATH and DASHBOARD_DEV=1.
const assert = require('node:assert/strict');
const { test } = require('node:test');
const { A:id, fixture, open:openPage, seen:visible, snapshot } = require('./browser.cjs');
const row = { id, channel: 'telegram', external_id: 'fixture', fraud_assessment: 'confirmed',
  verdict: 'scam', updated_at: '2026-01-01T00:00:00Z', status: 'watching' };
function healthy() {
  return { status: 'ok', checks: { database: true, models: { ok: true }, decisions: { available: true } },
    providers: { cerebras: { state: 'healthy' }, openai: { state: 'healthy' } },
    channels: { voice: false, telegram: true } };
}

async function open(t, url, f) {
  const data = fixture();
  const current = { ...row, channel: f.channel || row.channel };
  Object.assign(data.dashboard, { cases: [current], total_cases: 1, intel: f.intel || [], feed: [] });
  data.networks = () => [];
  data.details[id] = { case: current, events: f.events || [], intel: f.intel || [] };
  data.intercept = async ({ api, route }) => {
    if (api === '/health/diagnostics' && f.diagnostics) {
      await route.fulfill({ json: f.diagnostics });
      return true;
    }
    if (api !== '/health') return false;
    if (f.hold) await f.hold;
    if (f.noResponse) await route.abort();
    else await route.fulfill({ status: f.code || 200, json: f.health || healthy() });
    return true;
  };
  return openPage(t, data, url);
}
const refresh = p => p.getByRole('button', { name: 'Refresh health' }).click();

test('BUG-13 a working stream cannot mask an unavailable database, and recovery is visible', async t => {
  const f = { health: healthy(), code: 503 };
  f.health.checks.database = false;
  f.health.status = 'degraded';
  const p = await open(t, '/system', f);
  await visible(p, 'Unreachable');
  assert.doesNotMatch(await p.locator('body').innerText(), /System Online/);
  await visible(p, 'System Offline');
  f.health = healthy();
  f.code = 200;
  await refresh(p);
  await visible(p, 'System Operational');
  await visible(p, 'Not configured');
  await snapshot(p, 'system-operational');
  await p.evaluate(() => window.stream.onerror());
  await visible(p, 'System Degraded');
  await p.evaluate(() => window.stream.onopen());
  await visible(p, 'System Operational');
  f.noResponse = true;
  await refresh(p);
  await visible(p, 'System Offline');
  f.noResponse = false;
  await refresh(p);
  await visible(p, 'System Operational');
});

test('BUG-14 checking, provider outage, fallback, recovery and stale results', async t => {
  let release;
  const f = { health: healthy(), hold: new Promise(done => { release = done; }) };
  const p = await open(t, '/system', f);
  try { await visible(p, 'System Checking'); } finally { release(); }
  await visible(p, 'System Operational');
  f.health.providers.cerebras.state = 'unavailable';
  f.health.providers.openai.fallback_used = true;
  f.code = 503;
  await refresh(p);
  await visible(p, 'System Degraded');
  await visible(p, 'Fallback used');
  await snapshot(p, 'provider-degraded');
  f.health = healthy();
  f.code = 200;
  await refresh(p);
  await visible(p, 'System Operational');
  f.health.providers.openai.state = 'stale';
  await p.evaluate(() => window.dispatchEvent(new Event('focus')));
  await visible(p, 'System Unknown');
  await visible(p, 'Stale');
  f.health = healthy();
  f.code = 503;
  await refresh(p);
  await visible(p, 'System Degraded');
});

test('BUG-20 a previous failed decision is historical even when the events arrive out of order', async t => {
  const f = { health: healthy(), events: [true, false].map((available, i) => ({
    id: 2-i, type: 'scam.detected', data: { stage: 'final', decisions_available: available },
  })) };
  const p = await open(t, '/chats', f);
  await visible(p, 'Detection (model opinions)');
  assert.equal(await p.getByText('Decisions unavailable', {exact:true}).count(), 0);
  await visible(p, 'Unavailable at detection');
  f.health.providers.openai.state = 'unavailable';
  f.health.checks.decisions.available = false;
  await p.evaluate(() => window.dispatchEvent(new Event('focus')));
  await visible(p, 'Decisions unavailable');
  f.health = healthy();
  await p.evaluate(() => window.dispatchEvent(new Event('focus')));
  await p.getByText('Decisions unavailable', {exact:true}).waitFor({state:'hidden'});
  await visible(p, 'Unavailable at detection');
});

const intel = n => ({ id:n, kind:'upi', case_id:id, value:'test.'+n+'@okaxis', grounded:1,
  first_seen:new Date(1700000000000 + 1000*n).toISOString() });
test('BUG-15 cards select newest 20 of 30 and expand, preserving filters and live ordering', async t => {
  const f = { intel:Array.from({length:30}, (_,i) => intel(i+1)) };
  f.intel.push({...intel(32), grounded:0}, {...intel(33), category:'rejected'});
  const p = await open(t, '/intel', f);
  const card = p.getByRole('heading', { name:'UPI IDs' }).locator('../..');
  await card.waitFor();
  const values = () => card.locator('.font-mono').allTextContents();
  assert.deepEqual(await values(), f.intel.slice(10,30).reverse().map(x=>x.value));
  await card.getByRole('button',{ name:'Show all 30' }).click();
  assert.equal((await values()).length,30);
  await card.getByRole('button',{ name:'Show less' }).click();
  f.intel.push(intel(31));
  await p.evaluate(ev => window.stream.dispatchEvent(new MessageEvent('intel.extracted',{data: JSON.stringify(ev)})),
      {type:'intel.extracted',case_id:id,ts:intel(31).first_seen,data:intel(31)});
  await card.getByText(intel(31).value).waitFor();
  assert.equal((await values())[0],intel(31).value);
  await p.getByRole('checkbox',{name:/suggestions/i}).check();
  await card.getByText(intel(32).value).waitFor();
  assert.equal(await card.getByText(intel(33).value).count(),0);
  await p.getByRole('checkbox',{name:/rejected/i}).check();
  await card.getByText(intel(33).value).waitFor();
});
test('BUG-15 missing dates sort last and equal dates use persisted id', async t => {
  const f = { intel:[{...intel(31),first_seen:undefined}, intel(1), {...intel(2),first_seen:intel(1).first_seen},
    {...intel(3), kind:'phone'}] };
  const p = await open(t, '/intel', f);
  await visible(p, 'UPI IDs');
  const card = p.getByRole('heading',{name:'UPI IDs'}).locator('../..');
  assert.deepEqual(await card.locator('.font-mono').allTextContents(),[2,1,31].map(n=>intel(n).value));
  assert.equal(await p.getByRole('heading',{name:'Phone Numbers'}).locator('../..').locator('.font-mono').count(),1);
  await visible(p,'No identifiers yet');
});

test('BUG-15 overview and both detail views use the same latest-first order', async t => {
  for (const [page, channel, title, size] of [['/dashboard', 'telegram', 'Latest Identifiers', 8],
      ['/chats', 'telegram', 'Extracted Intel', 20], ['/calls', 'call', 'Extracted Intel', 20]]) {
    const f = { channel, intel:Array.from({length:20}, (_,i) => intel(i+1)) };
    const p = await open(t,page,f);
    await visible(p,intel(20).value);
    const card = p.getByRole('heading',{name:title}).locator('../..');
    assert.deepEqual(await card.locator('.font-mono').allTextContents(),f.intel.slice(-size).reverse().map(i=>i.value));
  }
});

test('BUG-13 and BUG-15 status, event history and intel remain readable on narrow screens', async t => {
  const f = { intel: [intel(1)], events: [{ id: 1, type: 'scam.detected', data: {
    stage: 'final', decisions_available: false, decided_by: 'cerebras', verdict: 'not_scam',
  }}] };
  const p = await open(t,'/system', f);
  await p.setViewportSize({width:390,height:844});
  await visible(p, 'System Operational');
  const fits = () => p.evaluate(() => ['body', 'aside', 'main'].every(tag => {
    const el = document.querySelector(tag);
    return el.scrollWidth <= el.clientWidth + 1;
  }));
  assert.ok(await fits(), 'system status should fit');
  await snapshot(p,'mobile-health');
  for (const [page, label] of [['Intelligence','UPI IDs'],['Live Chats','Unavailable at detection'],['Overview','Latest Identifiers']]) {
    await p.getByRole('button', { name:page, exact:true }).click();
    await visible(p,label);
    assert.ok(await fits(),page+' should fit');
  }
});

test('An isolated demo expects disabled models but still detects losing its stream', async t => {
  const health = { ...healthy(), offline_demo: true };
  health.providers.cerebras.state = health.providers.openai.state = 'not_configured';
  health.checks.models.ok = false;
  const p = await open(t, '/system', { health });
  await visible(p, 'System Local demo');
  await p.evaluate(() => window.stream.onerror());
  await visible(p, 'System Degraded');
  await p.evaluate(() => window.stream.onopen());
  await visible(p, 'System Local demo');
});

test('Operator distinguishes a successful catalogue check from published channels and completed exchanges', async t => {
  const health = { ...healthy(), dashboard_auth: true };
  Object.assign(health.providers.cerebras, { inference_state: 'not_checked', catalog_state: 'healthy', models_listed: true });
  const diagnostics = {
    voice: { voice_enabled: true, voice_configured: true, transport: 'gather', consent_enabled: true },
    channel_status: { voice: { events: { inbound: '2026-01-01T00:00:00Z' }, interaction_completed: false } },
    telegram_registration: { state: 'matched', checked_at: '2026-01-01T00:00:00Z', identity_confirmed: true }
  };
  const p = await open(t, '/system', { health, diagnostics });
  await visible(p, 'Inference untested');
  await p.getByText('Publication disabled').first().waitFor();
  await p.getByText('Practice caller not set').first().waitFor();
  await p.getByText('No complete exchange observed').first().waitFor();
  await p.getByText('Bot identity confirmed').first().waitFor();
  assert.doesNotMatch(await p.locator('body').innerText(), /System Operational|Twilio SMS/);
});
