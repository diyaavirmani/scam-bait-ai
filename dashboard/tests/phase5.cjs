// Uses the same local browser and isolated HTTP fixtures as the earlier dashboard suites.
const assert = require('node:assert/strict');
const { test } = require('node:test');
const { A, B, C, now, fixture, open, seen, emit, button, shown, snapshot } = require('./browser.cjs');

function channels() {
  const f = fixture();
  const rows = f.dashboard.cases;
  for (const [i, channel] of ['sms', 'telegram', 'api'].entries()) {
    Object.assign(rows[i], { channel, external_id: 'private-channel-7700001987', last_message: 'Preview ' + channel });
    f.details[rows[i].id].messages = [
      { id: 101 + i, role: 'persona', case_id: rows[i].id, text: 'Reply ' + channel,
        delivery: ['queued', 'accepted', 'returned'][i], ts: now },
    ];
  }
  Object.assign(rows[0], { communication_stats: { incoming: 2, outgoing: 1, estimated_segments: 2, reported_segments: null } });
  Object.assign(f.dashboard.totals, { cases: 97, active_calls: 2, incoming_sms: 31, telegram_conversations: 14,
    available_reports: 55, channel_counts: { sms: 17, telegram: 14, call: 40, api: 26 } });
  f.dashboard.total_cases = 97;
  return f;
}

const noExposure = async p => {
  assert.doesNotMatch(await p.locator('body').innerText(), /private-channel|7700001987|private-sid|\bread receipt\b/i);
  assert.equal(await p.evaluate(() => document.querySelector('main').scrollWidth <= document.querySelector('main').clientWidth + 1), true);
};

test('All-channel totals come from the server even with only three rows loaded', async t => {
  const p = await open(t, channels(), '/dashboard');
  for (const [name, value] of [['Investigations', 97], ['Current calls', 2], ['Incoming Twilio SMS', 31],
      ['SMS (via Telegram)', 14], ['Available reports', 55]]) {
    const label = p.getByRole('region', { name: 'Investigation totals' }).getByText(name, { exact: true });
    await label.waitFor();
    assert.match(await label.locator('..').innerText(), new RegExp('\\b' + value + '\\b'));
  }
  await snapshot(p, 'channel-overview');
});

test('SMS delivery advances monotonically and a manual finish targets the visible case', async t => {
  const f = channels();
  const finished = [];
  f.intercept = async ({api, id, request, route}) => {
    if (!api.endsWith('/finish')) return false;
    finished.push([id, request.method()]);
    Object.assign(f.details[id].case, { status: 'closed', completion_reason: 'manual_review' });
    await route.fulfill({ json: {} });
    return true;
  };
  const p = await open(t, f, '/chats');
  await button(p, 'Twilio SMS').click();
  await seen(p, 'Reply sms');
  await seen(p, 'Queued');
  await seen(p, 'Preview sms');
  assert.equal(await p.getByText('Preview api').count(), 0);
  await seen(p, 'Estimated SMS segments 2');
  await noExposure(p);
  f.details[A].messages[0].delivery = 'delivered';
  await emit(p, 'message.delivery', { message_id: 101, delivery: 'delivered' });
  await seen(p, 'Delivered');
  await emit(p, 'message.delivery', { message_id: 101, delivery: 'sent' });
  await seen(p, 'Delivered');
  assert.equal(await p.getByText('Sent', {exact:true}).count(), 0);
  await snapshot(p, 'sms-transcript');
  await button(p, 'Finish investigation').click();
  await p.getByText(/manual review/).waitFor();
  assert.deepEqual(finished, [[A,'POST']]);
  await p.setViewportSize({ width: 390, height: 844 });
  await button(p, 'SMS (via Telegram)').click();
  await seen(p, 'Reply telegram');
  await seen(p, 'Telegram accepted');
  assert.doesNotMatch(await p.locator('body').innerText(), /Reply sms|\bDelivered\b/);
  await noExposure(p);
  await button(p, 'HTTP API').click();
  await seen(p, 'Reply api');
  await seen(p, 'Returned to API');
  await button(p, 'All messages').click();
  await seen(p, 'Preview telegram');
});

test('Cases channel filtering keeps deep links and browser history aligned', async t => {
  const f = channels();
  const p = await open(t, f, '/cases?case=' + B + '&message=102');
  await shown(p, B);
  await seen(p, 'Linked message');
  await button(p, 'SMS (via Telegram)').waitFor();
  await button(p, 'Twilio SMS').click();
  await shown(p, A);
  assert.equal(new URL(p.url()).searchParams.get('case'), A);
  assert.equal(new URL(p.url()).searchParams.has('message'), false);
  await noExposure(p);
  await p.reload();
  await shown(p, A);
  assert.equal(await button(p, 'Twilio SMS').getAttribute('aria-pressed'), 'true');
  await p.goBack();
  await shown(p, B);
  await seen(p, 'Linked message');
  await button(p, 'SMS (via Telegram)').waitFor();
  await button(p, 'Twilio Voice').click();
  await seen(p, 'No matching cases loaded');
  await button(p, 'Load more').waitFor();
  assert.equal(await p.getByText('Reply telegram').count(), 0);
});

test('Calls distinguish simulation, terminal failure, duration and uncertain playback', async t => {
  const f = channels();
  Object.assign(f.details[A].case, { channel: 'call', synthetic: 1, status: 'closed', transport_status: 'failed',
    interaction_type: 'mixed', completion_reason: 'call_ended' });
  f.details[A].messages[0].delivery = 'interrupted';
  f.details[A].messages.push({id: 103, case_id:A, role:'persona', text:'Audio generated', ts:now, delivery:'spoken'});
  f.details[A].events = [{id:3,type:'call.status',ts:now,data:{status:'completed',duration_seconds:28}},
    {id:1,type:'call.status',ts:now,data:{status:'live',from_masked:'***1987',call_sid:'private-sid'}},
    {id:2,type:'call.status',ts:now,data:{transport:'failed', status:'ended'}}];
  const p = await open(t, f, '/calls');
  await seen(p, 'Simulated call');
  await seen(p, 'Failed');
  await seen(p, '28 s');
  await seen(p, 'Playback interrupted');
  await seen(p, 'Playback unconfirmed');
  assert.doesNotMatch(await p.locator('body').innerText(), /Status: live/i);
  await noExposure(p);
  await snapshot(p, 'call-history');
});

test('System shows configuration separately from recent failures and pending operations', async t => {
  const f = channels();
  f.intercept = async ({api,route}) => {
    if (api !== '/health') return false;
    await route.fulfill({json:{ status:'ok', checks:{database:true}, providers:{openai:{state:'healthy'},cerebras:{state:'healthy'}},
      channel_status:{sms:{state:'degraded',pending:3}, voice:{state:'disabled',pending:0},telegram:{state:'configured',pending:0}} }});
    return true;
  };
  const p = await open(t, f, '/system');
  await seen(p, 'Twilio SMS');
  await seen(p, 'SMS (via Telegram)');
  await seen(p, '3 pending');
  await seen(p, 'Disabled');
  await seen(p, 'Configured');
  await seen(p, 'System Degraded');
  await snapshot(p, 'channel-health');
});
