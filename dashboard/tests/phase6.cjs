// Isolated browser contract tests. The server and decision pipeline have separate integration tests.
const { test } = require('node:test');
const assert = require('node:assert/strict');
const { fixture, now, button, seen, open, snapshot } = require('./browser.cjs');

const scenarios = ['Recruitment offer', 'Authority call', 'KYC request', 'Investment offer',
  'Family assistance', 'Delivery update'].map((title, i) => ({
  id: 'demo-' + i, title, steps: 3, description: 'Investigate a short fictional exchange and follow its supporting messages.',
}));

function sessionFixture() {
  const session = {
    provider: 'simulated', expires_at: '2099-08-02T09:14:00Z',
    limits: { cases: 8, messages: 20, attempts: 100 }, remaining_attempts: 100, scenarios, cases: [],
  };
  const active = new Map();
  const calls = [];
  let counter = 0;
  const f = { ...fixture(), calls, session, active };
  f.intercept = async ({ api, request, route }) => {
    if (!api.startsWith('/api/') && api !== '/health') return false;
    const path = api.replace('/api/v1/playground/', '');
    const body = request.method() === 'POST' ? request.postDataJSON() : null;
    const send = async json => { await route.fulfill({ json }); return true; };
    calls.push({ path, body });
    if (f.delay && await f.delay({ path, body, route, send })) return true;
    if (path === 'session') return send(session);
    if (path === 'reset') {
      active.clear();
      session.cases = [];
      return send(session);
    }
    if (path === 'preview') return send({ messages: body.messages.map(line => ({
      ...line, text: line.text.replace('1379', '[redacted]'),
    })) });
    const [, id, method] = path.split('/');
    if (['cases', 'import'].includes(path)) {
      const c = {
        id: 'play_' + (++counter), status: path === 'import' ? 'closed' : 'open', turns: 0, created_at: now,
        mode: body.mode || 'imported', scenario: body.scenario, fraud_assessment: 'unknown', step: 0,
        interaction_type: 'unknown', conversation_mode: 'neutral', assistance_kind: '', victim_report: false,
        completion_reason: path === 'import' ? 'imported' : '', scam_type: 'unknown',
      };
      const data = {
        case: c, provider: session.provider,
        decision: { reason: '', uncertain: true, explanation: 'A sender claim needs more context.' },
        messages: (body.messages || []).map((line, i) => ({ ...line, id: i + 1, ts: now, provenance: 'imported' })),
        evidence: [], activity: [], report_state: { status: 'not_generated' },
      };
      active.set(c.id, data);
      session.cases.unshift(c);
      return send(data);
    }
    const current = active.get(id);
    if (!current) {
      await route.fulfill({ status: 404 });
      return true;
    }
    const c = current.case;
    if (method === 'messages' || method === 'next') {
      const message_id = current.messages.length + 1;
      c.turns++;
      if (method === 'next') c.step++;
      else c.mode = 'interactive';
      current.messages.push(
        { id: message_id, role: 'sender', text: body.text || 'Fictional message ' + c.step, ts: now },
        { id: message_id + 1, role: 'assistant', text: 'A simulated acknowledgement.', ts: now, provenance: 'clarification' },
      );
      current.evidence = [{ message_id, value: '₹2,400', kind: 'amount', category: 'normalised' }];
      current.activity.push({ id: message_id, message_id, ts: now, label: 'Message recorded' });
    }
    if (method === 'finish' || method === 'report' || (method === 'next' && c.step === 3)) {
      c.status = 'closed';
      c.completed_at = now;
      c.completion_reason = 'investigation_complete';
      current.report_state = { status: 'available', report: { version: 1, summary: 'Synthetic report summary.' } };
    }
    if (method?.startsWith('export.')) {
      await route.fulfill({ contentType: method.endsWith('.pdf') ? 'application/pdf' : 'text/csv', body: 'fixture' });
      return true;
    }
    return send(current);
  };
  return f;
}

async function checkWidth(p) {
  assert.equal(await p.evaluate(() => ['.pg', 'main', '.pg-chat', '.pg-findings'].every(selector => {
    const el = document.querySelector(selector);
    return !el || el.scrollWidth <= el.clientWidth + 1;
  })), true);
}

test('Visitor entry, paused playback, manual takeover, message source, refresh, report and reset', async t => {
  const f = sessionFixture();
  const p = await open(t, f, '/playground');
  await seen(p, 'Investigation Playground');
  assert.equal(await p.locator('.pg-scenario').count(), 6);
  assert.ok(f.calls.every(c => c.path === 'session'));
  await snapshot(p, 'playground-start');
  await p.locator('.pg-scenario').first().click();
  await seen(p, 'Ready to play');
  await button(p, 'Next message').click();
  await seen(p, 'Fictional message 1');
  await button(p, 'Take control').click();
  await seen(p, 'Manual chat');
  const input = p.getByLabel('Fictional incoming message');
  await input.fill('Where did this amount come from?');
  await input.press('Shift+Enter');
  await input.press('Enter');
  await seen(p, 'Where did this amount come from?');
  assert.equal(f.active.size, 1);
  assert.equal(f.active.values().next().value.case.turns, 2);
  await button(p, 'Message 3').click();
  await p.locator('[data-message-id="3"][aria-current="true"]').waitFor();
  await snapshot(p, 'playground-source');
  await p.reload();
  await seen(p, 'Where did this amount come from?');
  await button(p, 'Activity').click();
  await seen(p, 'Message recorded');
  await button(p, 'Finish investigation').click();
  await button(p, 'View report').click();
  await seen(p, 'Synthetic report summary.');
  for (const extension of ['PDF', 'CSV']) {
    const file = p.waitForEvent('download');
    await button(p, 'Download ' + extension).click();
    assert.equal((await file).suggestedFilename(), 'play_1.' + extension.toLowerCase());
  }
  await button(p, 'Reset session').click();
  await button(p, 'Clear session').click();
  await seen(p, 'Investigation Playground');
  assert.equal(f.active.size, 0);
  assert.equal(f.calls.filter(call => call.path.endsWith('/next')).length, 1);
  assert.equal(f.calls.filter(call => call.path.endsWith('/messages')).length, 1);
});

test('Transcript preview uses redacted backend text and editable attribution', async t => {
  const f = sessionFixture();
  const p = await open(t, f, '/playground');
  await p.locator('.pg-card').filter({ hasText: 'Analyse conversation' }).click();
  await p.getByLabel('Redacted conversation').fill('Me: Hi\nSender: This is 1379\nPlease check.');
  await button(p, 'Preview conversation').click();
  await seen(p, 'Choose which speaker sent the incoming messages.');
  await p.getByLabel('Which speaker sent').selectOption('Sender');
  await button(p, 'Preview conversation').click();
  await seen(p, 'This is [redacted] Please check.');
  assert.equal(await p.getByLabel('Speaker for message 1').inputValue(), 'assistant');
  await p.getByLabel('Speaker for message 1').selectOption('sender');
  await button(p, 'Analyse conversation').click();
  await seen(p, 'Imported conversation');
  const body = f.calls.find(c => c.path === 'import').body;
  assert.equal(body.messages[0].role, 'sender');
  assert.equal(body.messages[1].text, 'This is [redacted]\nPlease check.');
  assert.equal(await p.evaluate(() => JSON.stringify(sessionStorage).includes('1379')), false);
});

test('Failed turn preserves draft and idempotency reference while delayed reset suppresses its result', async t => {
  const f = sessionFixture();
  const pending = Promise.withResolvers();
  const release = Promise.withResolvers();
  let fails = true;
  f.delay = async ({ path, route }) => {
    if (!path.endsWith('/messages')) return false;
    if (fails) { fails = false; await route.fulfill({ status: 503 }); return true; }
    pending.resolve();
    await release.promise;
    await route.abort().catch(() => {});
    return true;
  };
  const p = await open(t, f, '/playground');
  await p.locator('.pg-card').first().click();
  const input = p.getByLabel('Fictional incoming message');
  await input.fill('draft');
  await input.press('Enter');
  await button(p, 'Retry').waitFor();
  assert.equal(await input.inputValue(), 'draft');
  await button(p, 'Retry').click();
  await pending.promise;
  await button(p, 'Reset session').click();
  await button(p, 'Clear session').click();
  await seen(p, 'Investigation Playground');
  release.resolve();
  const requests = f.calls.filter(c => c.path.endsWith('/messages'));
  assert.equal(requests[0].body.client_id, requests[1].body.client_id);
  await p.locator('.pg-card').first().click();
  assert.equal(await input.inputValue(), '');
});

test('All guided turns are serial and the mobile panels remain reachable', async t => {
  const f = sessionFixture();
  f.viewport = { width: 360, height: 800 };
  const pending = Promise.withResolvers();
  const release = Promise.withResolvers();
  f.delay = async ({ path, body }) => {
    if (path.endsWith('/next') && body.step === 0) {
      pending.resolve();
      await release.promise;
    }
    return false;
  };
  const p = await open(t, f, '/playground');
  await button(p, 'Try a sample investigation').click();
  await pending.promise;
  await button(p, 'Pause').click();
  release.resolve();
  await seen(p, 'Fictional message 1');
  for (const [width, height] of [[1440, 900], [1366, 768], [1280, 800], [1024, 768],
      [768, 1024], [390, 844], [375, 812], [360, 800]]) {
    await p.setViewportSize({ width, height });
    await checkWidth(p);
    assert.ok((await button(p, 'Finish investigation').boundingBox()).height < 75);
  }
  await snapshot(p, 'playground-mobile');
  await button(p, 'Evidence').click();
  await button(p, 'Message 1').click();
  await seen(p, 'Fictional message 1');
  await button(p, 'Resume').click();
  await button(p, 'View report').click();
  await seen(p, 'Synthetic report summary.');
  assert.deepEqual(f.calls.filter(call => call.path.endsWith('/next')).map(call => call.body.step), [0, 1, 2]);
  await checkWidth(p);
});

test('Committed notifications refresh only the selected case, preserving the draft and unique activity', async t => {
  const f = sessionFixture();
  const p = await open(t, f, '/playground');
  await p.locator('.pg-card').first().click();
  const input = p.getByLabel('Fictional incoming message');
  await input.fill('Unsent content');
  const data = f.active.get('play_1');
  data.provider = 'limited';
  data.case.fraud_assessment = 'needs_review';
  const event = { id: 8, ts: now, label: 'Evidence updated' };
  data.activity = [event, event];
  await p.evaluate(() => {
    window.stream.onerror();
    window.stream.onopen();
    for (let i = 0; i < 2; i++) window.stream.onmessage({ data: JSON.stringify({ case_id: 'play_1' }) });
  });
  await seen(p, 'Limited AI availability');
  assert.equal(await input.inputValue(), 'Unsent content');
  await button(p, 'Activity').click();
  assert.equal(await p.getByText('Evidence updated', { exact: true }).count(), 1);
  assert.equal(f.calls.filter(c => c.path.endsWith('/messages')).length, 0);
});

test('Report failure keeps the transcript and retries against the same completed case', async t => {
  const f = sessionFixture();
  const p = await open(t, f, '/playground');
  await p.locator('.pg-card').first().click();
  await p.getByLabel('Fictional incoming message').fill('A fictional notice.');
  await button(p, 'Send message').click();
  await seen(p, 'A fictional notice.');
  await button(p, 'Finish investigation').click();
  await button(p, 'View report').click();
  await seen(p, 'Synthetic report summary.');
  f.active.get('play_1').report_state.status = 'failed';
  await p.evaluate(() => window.stream.onmessage({ data: JSON.stringify({ case_id: 'play_1' }) }));
  await button(p, 'Regenerate report').waitFor();
  assert.equal(await button(p, 'Download PDF').count(), 0);
  await seen(p, 'A fictional notice.');
  await button(p, 'Regenerate report').click();
  await button(p, 'Download PDF').waitFor();
  assert.equal(f.calls.filter(c => c.path === 'cases/play_1/report').length, 1);
});

test('Unlabelled notices retain their context, suspicious links remain inert and oversized transcripts stay local', async t => {
  const f = sessionFixture();
  const p = await open(t, f, '/playground');
  await p.locator('.pg-card').last().click();
  const input = p.getByLabel('Redacted conversation');
  await input.fill(Array(6).fill('Sender: ' + 'x'.repeat(3800)).join('\n'));
  await button(p, 'Preview conversation').click();
  await seen(p, 'The transcript can contain up to 20,000 characters in total.');
  assert.equal(f.calls.some(c => c.path === 'preview'), false);
  const text = 'Delivery notice: Check https://parcel.invalid/notice';
  await input.fill(text);
  await button(p, 'Preview conversation').click();
  await seen(p, text);
  assert.equal(f.calls.find(c => c.path === 'preview').body.messages[0].text, text);
  assert.deepEqual(await p.locator('a').evaluateAll(links => links.map(a => a.getAttribute('href'))), ['/']);
});
