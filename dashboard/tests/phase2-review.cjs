// Same Playwright dependencies and environment as phase1.cjs.
const { test } = require('node:test');
const assert = require('node:assert/strict');
const { A, B, C, now, lead, fixture, open, emit, seen, button, pick, shown, note, snapshot } = require('./browser.cjs');

const url = (id = A, message) => '/cases?case=' + id + (message === undefined ? '' : '&message=' + message);
const focus = (page, id) => page.locator('[data-message-id="' + id + '"][aria-current="true"]');
const sender = (case_id, id, text) => ({ id, case_id, ts: now, role: 'scammer', text });
const record = (kind, value, message_id) => ({
  kind, value, norm: value, message_id, category: message_id ? 'observed' : 'unverified',
  basis: message_id ? 'observed' : 'unverified', grounded: !!message_id,
  sources: message_id ? [{ case_id: A, message_id }] : [], reported_by: [message_id ? 'regex' : 'persona'],
  role: 'unspecified', intel_ids: [message_id || 999],
});
function scenario() {
  const f = fixture();
  const a = f.details[A];
  a.messages = [sender(A, 7, 'Please pay INR 500'),
    { id: 11, case_id: A, role: 'persona', ts: now, delivery: 'sent', text: 'What is this for?' },
    sender(A, 35, 'Send to sender@example.invalid')];
  a.evidence_records = [record('amount', 'INR 500', 7), record('email', 'sender@example.invalid', 35),
    record('upi', 'unverified@demo', null)];
  a.item_reviews = [];
  a.intel = a.evidence_records.map(r => ({ ...r, case_id: A, id: r.intel_ids[0] }));
  a.report_state = { status: 'not_generated', report: null, revision: 'first' };
  f.details[B].case.channel = 'call';
  f.details[B].messages = [sender(B, 75, 'Synthetic voice segment')];
  f.details[B].evidence_records = [{ ...record('amount', 'INR 500', 75), sources: [{ case_id: B, message_id: 75 }] }];
  f.details[C].case.channel = 'api';
  const n = { ...lead, shared: [{ ...lead.shared[0], evidence: [
    { case_id: A, message_id: 35 }, { case_id: B, message_id: 75 }] }] };
  f.networks = () => [n];
  return f;
}

test('BUG-09 coalesces network invalidations, refreshes related reports and removes obsolete leads', async t => {
  const f = scenario();
  const p = await open(t, f, '/networks');
  await seen(p, lead.network_id);
  let calls = 0;
  f.networks = () => { calls++; return []; };
  await emit(p, 'network.invalidated');
  await emit(p, 'network.invalidated');
  await p.getByText(/no shared identifiers/i).waitFor();
  assert.equal(calls, 1);
  assert.equal(await p.getByText(lead.network_id).count(), 0);
  f.networks = () => [lead];
  await emit(p, 'case.reviewed', { decision: 'confirmed_scam' });
  await seen(p, lead.network_id);
  f.networks = () => [];
  await emit(p, 'evidence.reviewed', { decision: 'rejected' });
  await p.getByText(/no shared identifiers/i).waitFor();
});

test('BUG-10 correct persisted message through keyboard, refresh, back and forward in a long transcript', async t => {
  const f = scenario();
  f.details[A].messages.unshift(...Array.from({ length: 250 }, (_, i) => sender(A, i + 101, 'Line ' + i)));
  const p = await open(t, f, '/networks');
  await button(p, A + ' message 35').press('Enter');
  await shown(p, A);
  assert.ok(p.url().endsWith(url(A, 35)));
  await focus(p, 35).waitFor();
  assert.match(await focus(p, 35).innerText(), /sender@example.invalid/);
  assert.ok(await focus(p, 35).evaluate(el => el.getBoundingClientRect().bottom <= innerHeight));
  await p.reload();
  await focus(p, 35).waitFor();
  await button(p, 'Message 7').click();
  await focus(p, 7).waitFor();
  await button(p, 'Message 7').click();
  assert.ok(await focus(p, 7).evaluate(el => document.activeElement === el));
  await snapshot(p, 'message-link');
  await pick(p, B);
  await shown(p, B);
  assert.ok(p.url().endsWith(url(B)));
  await p.goBack();
  await focus(p, 7).waitFor();
  await p.goBack();
  await focus(p, 35).waitFor();
  await p.goForward();
  await focus(p, 7).waitFor();
});

test('BUG-10 wrong-case, absent or malformed message never highlights another line', async t => {
  const f = scenario();
  const p = await open(t, f, url(A, 75));
  for (const id of [75, '07', 'invalid', -1, 40]) {
    if (id !== 75) await p.goto(new URL(url(A, id), p.url()).href);
    await shown(p, A);
    await p.getByText(/message is unavailable/i).waitFor();
    assert.equal(await p.locator('[data-message-id][aria-current="true"]').count(), 0);
  }
});

test('BUG-11 Telegram, call, imported and empty transcripts preserve draft and reading position on SSE', async t => {
  const f = scenario();
  const a = f.details[A];
  const p = await open(t, f, url());
  await seen(p, 'Please pay INR 500');
  await seen(p, 'What is this for?');
  assert.match(await p.locator('[data-message-id="11"]').innerText(), /sent/i);
  await note(p).fill('Draft for A');
  a.messages.push(sender(A, 91, 'Latest synthetic message'));
  await emit(p, 'message.received', { message_id: 91, text: 'Latest synthetic message' });
  await seen(p, 'Latest synthetic message');
  await button(p, 'View new messages').waitFor();
  assert.equal(await note(p).inputValue(), 'Draft for A');
  await pick(p, B);
  await seen(p, 'Synthetic voice segment');
  await pick(p, C);
  await seen(p, 'No messages yet');
  f.details[C].messages = [{...sender(C, 107, 'Imported payment request'), provenance: 'imported'}];
  f.details[C].case.imported = 1;
  await p.reload();
  await seen(p, 'Imported payment request');
  assert.match(await p.locator('[data-message-id="107"]').innerText(), /imported/i);
  assert.doesNotMatch(await p.locator('[data-message-id="107"]').innerText(), /scammer/i);
});

test('BUG-12 missing, pending, failed, retry, outdated, regenerate and previous reports', async t => {
  const f = scenario();
  const d = f.details[A];
  const pending = Promise.withResolvers();
  let count = 0;
  f.intercept = async ({api, request, route, id}) => {
    if (!api.endsWith('/report/regenerate')) return false;
    assert.equal(id, A);
    assert.equal(request.postDataJSON().revision, d.report_state.revision);
    count++;
    if (count === 1) {
      await pending.promise;
      d.report_state = { ...d.report_state, status: 'failed', error: 'private provider error' };
    } else {
      const report = { summary: 'Synthetic version ' + count, version: count };
      const versions = [...(d.report_state.versions || []), { report, generated_at: now }];
      d.report_state = { ...d.report_state, status: 'available', error: null, report, generated_at: now, versions };
    }
    await route.fulfill({ json: { report_state: d.report_state } });
    return true;
  };
  const p = await open(t, f, url());
  await button(p, 'Generate report').evaluate(el => { el.click(); el.click(); });
  await seen(p, 'Generating');
  await pick(p, B);
  await shown(p, B);
  assert.doesNotMatch(await p.locator('main').innerText(), /Generating/);
  pending.resolve();
  await pick(p, A);
  await seen(p, 'Failed');
  assert.equal(count, 1);
  assert.doesNotMatch(await p.locator('main').innerText(), /private provider error/);
  await button(p, 'Retry report').click();
  await seen(p, 'Synthetic version 2');
  d.report_state = { ...d.report_state, revision: 'second', status: 'outdated' };
  await emit(p, 'case.summary');
  await seen(p, 'Outdated');
  await button(p, 'Regenerate report').click();
  await seen(p, 'Synthetic version 3');
  await p.getByText(/previous versions/i).click();
  await seen(p, 'Synthetic version 2');
  assert.equal(count, 3);
});

test('BUG-18 finish once, preserve evidence and show committed completion reason', async t => {
  const f = scenario();
  let count = 0;
  f.intercept = async ({api, route, id}) => {
    if (!api.endsWith('/finish')) return false;
    assert.equal(id, A);
    count++;
    Object.assign(f.details[id].case, { status: 'closed', completion_reason: 'manual_review' });
    await route.fulfill({ json: { case: f.details[id].case } });
    return true;
  };
  const p = await open(t, f, url());
  await button(p, 'Finish investigation').evaluate(el => { el.click(); el.click(); });
  await p.getByText(/manual review/i).first().waitFor();
  await seen(p, 'Please pay INR 500');
  assert.equal(count, 1);
  assert.equal(await button(p, 'Finish investigation').count(), 0);
});

test('BUG-21 individual review, failure, duplicate clicks, unsupported suggestions and per-item history', async t => {
  const f = scenario();
  const a = f.details[A];
  const received = [];
  f.intercept = async ({api, request, route, id}) => {
    if (!api.endsWith('/evidence/review')) return false;
    assert.equal(id, A);
    const body = request.postDataJSON();
    received.push(body);
    if (received.length === 1) await route.fulfill({ status: 503, body: 'internal failure' });
    else {
      const item = a.evidence_records.find(r => r.kind === body.kind && r.value === body.value);
      const review = { ...body, id: received.length, created_at: now, norm: item.norm, case_id: id };
      a.item_reviews.push(review);
      Object.assign(item, { category: body.decision === 'confirmed' ? 'human_reviewed' : 'rejected', review });
      await route.fulfill({ json: { review, item_reviews: a.item_reviews } });
    }
    return true;
  };
  const p = await open(t, f, url());
  const section = value => p.getByRole('group', { name: value, exact: true });
  const amount = section('INR 500');
  await amount.getByPlaceholder('Evidence note').fill('Check grouping');
  await amount.getByText('Confirm evidence').click();
  await p.getByText(/evidence review could not be saved/i).waitFor();
  assert.equal(await amount.getByPlaceholder('Evidence note').inputValue(), 'Check grouping');
  await amount.getByText('Confirm evidence').evaluate(el => { el.click(); el.click(); });
  await amount.getByText(/confirmed by reviewer/i).first().waitFor();
  assert.equal(received.length, 2);
  assert.equal(received[1].note, 'Check grouping');
  const model = section('unverified@demo');
  assert.equal(await model.getByText('Confirm evidence').isEnabled(), false);
  await model.getByText('Reject evidence').click();
  await model.getByText(/rejected by reviewer/i).first().waitFor();
  assert.equal(received[2].decision, 'rejected');
  assert.equal(received[2].note, '');
  await amount.getByText(/review history/i).click();
  await amount.getByText(/Check grouping/).first().waitFor();
  await snapshot(p, 'evidence-review');
});

test('BUG-21 switching cases while a review is pending isolates notes and errors', async t => {
  const f = scenario();
  const pending = Promise.withResolvers();
  f.intercept = async ({api, route}) => {
    if (!api.endsWith('/evidence/review')) return false;
    await pending.promise;
    await route.fulfill({ status: 503 });
    return true;
  };
  const p = await open(t, f, url());
  const first = p.getByPlaceholder('Evidence note').first();
  await first.fill('Never transfer this draft');
  await button(p, 'Reject evidence').first().click();
  await pick(p, B);
  await shown(p, B);
  assert.equal(await first.inputValue(), '');
  const response = p.waitForResponse(r => r.url().endsWith('/evidence/review'));
  pending.resolve();
  await response;
  assert.doesNotMatch(await p.locator('main').innerText(), /could not be saved/i);
});

test('BUG-22 outdated model output is labelled beside current structured downloads on mobile', async t => {
  const f = scenario();
  f.viewport = { width: 390, height: 844 };
  f.details[A].report_state = { status: 'outdated', report: { summary: 'Old summary', version: 1 }, generated_at: now };
  const p = await open(t, f, url());
  await shown(p, A);
  await p.getByText(/structured evidence.*outdated/i).waitFor();
  assert.ok(await p.locator('main').evaluate(el => el.scrollWidth <= el.clientWidth));
  await p.getByRole('group', { name: 'INR 500', exact: true }).scrollIntoViewIfNeeded();
  await snapshot(p, 'mobile-review');
});

test('BUG-09 dependent case report refreshes after another case leaves its network', async t => {
  const f = scenario();
  const d = f.details[B];
  d.report_state = { status: 'available', report: { version: 1, summary: 'Related case report' } };
  const p = await open(t, f, url(B));
  await seen(p, 'Related case report');
  await p.getByText(/net_test/).first().waitFor();
  d.report_state.status = 'outdated';
  f.networks = () => [];
  await emit(p, 'network.invalidated', { cause: 'evidence.reviewed' });
  await seen(p, 'Outdated');
  assert.doesNotMatch(await p.locator('main').innerText(), /net_test/);
});

test('BUG-22 reject stale download metadata and refresh to a matched package', async t => {
  const f = scenario();
  const d = f.details[A];
  const downloads = [];
  const p = await open(t, f, url());
  p.on('download', d => downloads.push(d.suggestedFilename()));
  await shown(p, A);
  f.intercept = async ({api, route}) => {
    if (!api.includes('/export.')) return false;
    d.report_state = { status: 'available', revision: 'changed', report: { summary: 'New copy', version: 2 } };
    await route.fulfill({body: 'synthetic', headers: {
      'X-Case-Revision': 'changed', 'X-Report-Version': '2', 'X-Report-Status': 'available',
      'X-Package-Id': 'package-a', 'X-SHA256': 'synthetic-checksum',
    }});
    return true;
  };
  await button(p, 'CSV').click();
  await seen(p, 'New copy');
  await p.getByText(/Check the refreshed version/).waitFor();
  assert.deepEqual(downloads, []);
  for (const ext of ['PDF', 'CSV']) {
    const delivered = p.waitForEvent('download');
    await button(p, ext).click();
    await delivered;
  }
  assert.equal(await p.getByText(/package package-a/).count(), 2);
  assert.deepEqual(downloads, [A + '.pdf', A + '.csv']);
});

test('BUG-09 reconnect refreshes missed network changes without touching the review draft', async t => {
  const f = scenario();
  const p = await open(t, f, url());
  await p.getByText(/net_test/).first().waitFor();
  await note(p).fill('Keep while reconnecting');
  await p.evaluate(() => window.stream.onerror());
  f.networks = () => [];
  await p.evaluate(() => window.stream.onopen());
  await p.getByText(/net_test/).first().waitFor({ state: 'hidden' });
  assert.equal(await note(p).inputValue(), 'Keep while reconnecting');
});

test('BUG-11 a delayed call line refreshes the review transcript after it is committed', async t => {
  const f = scenario();
  f.details[A].case.channel = 'call';
  const p = await open(t, f, url());
  await shown(p, A);
  const next = 'Additional caller details';
  f.details[A].messages.push(sender(A, 90, next));
  await emit(p, 'transcript.committed', { message_id: 90 });
  await p.locator('[data-message-id="90"]').waitFor({ timeout: 3500 });
  assert.equal(await p.getByText(next, { exact: true }).count(), 1);
});
