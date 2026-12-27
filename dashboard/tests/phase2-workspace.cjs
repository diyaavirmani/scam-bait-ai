// Operator UI regressions using the same local browser fixtures as phase2-review.
const { test } = require('node:test');
const assert = require('node:assert/strict');
const { A, B, C, now, fixture, open, button, seen, shown, pick, snapshot } = require('./browser.cjs');

test('case search does not leak text into the URL or drop the current review', async t => {
  const f = fixture();
  Object.assign(f.details[B].case, { status: 'closed', scam_type: 'job_offer', review_status: 'confirmed_scam' });
  const p = await open(t, f, '/cases?case=' + A);
  await shown(p, A);
  assert.equal(await p.locator('a[href="/playground"]').count(), 0);
  const query = p.getByRole('searchbox');
  await query.fill('job offer');
  await seen(p, '1 of 3 loaded cases');
  await seen(p, 'The open case is outside these results.');
  assert.ok(!p.url().includes('job'));
  await pick(p, B);
  await shown(p, B);
  const status = p.getByRole('combobox', { name: 'Case status' });
  const review = p.getByRole('combobox', { name: 'Human review' });
  const assessment = p.getByRole('combobox', { name: 'Assessment' });
  await status.selectOption('closed');
  await review.selectOption('confirmed_scam');
  await assessment.selectOption('confirmed');
  await shown(p, B);
  await button(p, 'Overview').click();
  await p.goBack();
  await shown(p, B);
  assert.equal(await query.inputValue(), 'job offer');
  assert.equal(await status.inputValue(), 'closed');
  await p.reload();
  await shown(p, B);
  assert.equal(await query.inputValue(), '');
  assert.equal(await review.inputValue(), 'confirmed_scam');
  assert.equal(await assessment.inputValue(), 'confirmed');
  await snapshot(p, 'case-filters');
  await button(p,'Clear filters').click();
  await seen(p, '3 of 3 loaded cases');
  await assessment.selectOption('assistance');
  await shown(p, C);
  await p.setViewportSize({width:320,height:690});
  await snapshot(p, 'case-mobile');
  await button(p,'Status and review filters (1)').press('Enter');
  assert.equal(await assessment.inputValue(), 'assistance');
  await button(p,'Hide filters (1)').press('Enter');
  assert.equal(await assessment.isVisible(), false);
  assert.ok(await p.evaluate(() => document.documentElement.scrollWidth <= innerWidth));
});

test('report sources jump to the right message and only current report content prints', async t => {
  const f = fixture();
  const cd = f.details[A];
  cd.messages = [4, 6].map(id => ({ id, ts: now, case_id: A, role: 'scammer', text: 'Synthetic message ' + id }));
  cd.case.synthetic = true;
  cd.report_state = { status: 'available', report: {
    generated_by: 'deterministic', version: 2, summary: 'Revised case report', analytics: {
      financial: [{ role: 'requested', value: 'INR 100', message_id: 4, correction_message_ids: [6], corrected: true }],
      evidence: { active: 1, human_reviewed: 0, rejected: 0, corrected: 1, unverified: 0 },
      related: [], unresolved: []
    }
  }, versions: [{ report: { summary: 'Superseded report', version: 1 } }] };
  const p = await open(t, f, '/cases?case=' + A);
  await shown(p, A);
  for (const [label, id] of [['Source message ID 4',4],['Updated in 6',6],['Updated in 6',6]]) {
    await button(p,label).click();
    await p.locator('[data-message-id="' + id + '"][aria-current="true"]:focus').waitFor();
  }
  await p.getByText('Previous versions (1)').click();
  await seen(p, 'Superseded report');
  await button(p, 'Print report').waitFor();
  await p.emulateMedia({ media: 'print' });
  const output = await p.locator('body').innerText();
  assert.match(output,/Revised case report/);
  assert.match(output,/INR 100/);
  assert.match(output,/Synthetic/);
  assert.doesNotMatch(output,/Superseded report|Synthetic message|Operator console|Print report/);
  await snapshot(p, 'report-print');
});

test('an unavailable health snapshot is distinguishable from a provider failure', async t => {
  const f = fixture();
  f.intercept = async ({api,route}) => {
    if (api !== '/health') return false;
    await route.abort();
    return true;
  };
  const p = await open(t, f, '/system');
  await seen(p, 'Health data is unavailable. Refresh to check again.');
  const providers = p.getByRole('region', {name: 'AI providers'});
  assert.equal(await providers.getByText('Status unavailable').count(), 2);
  f.intercept = async ({api,route}) => {
    if (api !== '/health') return false;
    await route.fulfill({json: {status:'degraded',checks:{database:true},
      providers:{openai:{state:'unavailable'},cerebras:{state:'not_checked'}}}});
    return true;
  };
  await button(p,'Refresh health').click();
  await seen(p,'Unavailable');
  await seen(p,'Not checked');
  assert.equal(await providers.getByText('Status unavailable').count(),0);
});
