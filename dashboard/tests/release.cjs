// Run through scripts/browser_release.py. All state comes from the loopback application.
const { chromium } = require('playwright-core');
const assert = require('node:assert/strict');
const fs = require('node:fs/promises');
const path = require('node:path');
const [origin, output] = process.argv.slice(2);
const input = require('node:readline').createInterface({ input: process.stdin })[Symbol.asyncIterator]();
const sizes = [[320, 640], [360, 800], [375, 812], [390, 844], [412, 915], [430, 932], [768, 1024], [820, 1180], [1024, 768],
  [1280, 720], [1366, 768], [1440, 900], [1536, 864], [1920, 1080]];
const results = { screens: {}, errors: [], workflows: [], requests: {}, timing: {} };
const write = () => fs.writeFile(path.join(output, 'matrix.json'), JSON.stringify(results, null, 2));
const pause = ms => new Promise(r => setTimeout(r, ms));
const btn = (root, name) => root.getByRole('button', { name, exact: true });
const group = (root, name) => root.getByRole('group', { name, exact: true });
const save = async (page, name) => {
  await page.screenshot({ path: path.join(output, name + '.png'), animations: 'disabled' });
};
async function view(page, name, full = true) {
  const checks = results.screens[name] = {};
  for (const [width, height] of full ? sizes : [[1440,900]]) {
    await page.setViewportSize({ width, height });
    await page.evaluate(() => new Promise(resolve => requestAnimationFrame(() => requestAnimationFrame(resolve))));
    const extra = await page.evaluate(() => document.documentElement.scrollWidth - window.innerWidth);
    checks[width] = extra;
    if (extra > 1 || [320, 390, 768, 1440].includes(width)) await save(page, name + '-' + width);
  }
  await page.setViewportSize({ width: 1440, height: 900 });
  await write();
}
async function download(page, label, filename) {
  const next = page.waitForEvent('download');
  await btn(page, label).click();
  const d = await next;
  assert.equal(await d.failure(), null);
  const data = await fs.readFile(await d.path());
  if (filename.endsWith('.pdf')) assert.equal(data.subarray(0,5).toString(), '%PDF-');
  await fs.writeFile(path.join(output, filename), data);
  return filename.endsWith('.json') ? JSON.parse(data.toString()) : data.length;
}
async function main() {
  assert.match(origin, /^http:\/\/127\.0\.0\.1:\d+$/);
  const password = (await input.next()).value;
  const browser = await chromium.launch({ executablePath: process.env.CHROMIUM_PATH });
  const context = await browser.newContext({
    viewport: { width: 1440, height: 900 }, reducedMotion: 'reduce', serviceWorkers: 'block',
    httpCredentials: { username: 'operator', password, origin },
  });
  await context.route('**/*', r => new URL(r.request().url()).origin === origin ? r.continue() : r.abort());
  let offline = false, deliberate = false;
  const p = await context.newPage();
  p.setDefaultTimeout(13000);
  p.on('pageerror', e => results.errors.push(e.message.slice(0,160)));
  p.on('console', msg => {
    if (msg.type() === 'error' && !offline && !deliberate && !msg.text().includes('401')) results.errors.push(msg.text().slice(0,160));
  });
  p.on('request', r => {
    const key = r.method() + ' ' + new URL(r.url()).pathname.replace(/c_[a-f0-9]{12}/g, '{id}');
    results.requests[key] = (results.requests[key] || 0) + 1;
  });
  const navigate = async (url, ready, label) => {
    const now = performance.now();
    await p.goto(origin + url);
    await ready.waitFor();
    results.timing[label] = Math.round(performance.now() - now);
    await pause(280);
  };
  const api = async id => (await context.request.get(origin + '/api/v1/cases/' + id)).json();
  const until = async predicate => {
    for (let i = 0; i < 100; i++) {
      if (await predicate()) return;
      await pause(120);
    }
    throw Error('Committed state did not converge');
  };
  try {
    await navigate('/cases', p.getByText('No cases yet', {exact:true}), 'empty');
    await save(p, 'empty');
    console.log('SEED');
    const ids = JSON.parse((await input.next()).value);
    await p.getByText(ids.api, { exact: true }).first().waitFor({ timeout: 18000 });
    const current = await api(ids.api);
    assert.equal(current.report_state.status, 'available');
    const link = '/cases?case=' + ids.api;
    const selected = p.locator('[data-message-id][aria-current="true"]');
    const intent = p.getByRole('region', {name:'Participant intent'});
    const filter = group(p,'Filter by channel');
    await navigate('/dashboard', p.getByText('Dashboard Overview', {exact:true}), 'overview');
    await view(p, 'overview');
    await btn(p,'Cases and Export').click();
    await btn(filter,'HTTP API').click();
    await until(async () => p.url().includes(ids.api));
    await intent.getByText('Suspected fraud attempt').waitFor();
    await view(p,'investigation');
    // Chromium desktop zoom changes the CSS viewport. Measure equivalent CSS widths.
    results.zoomEquivalent = {};
    for (const zoom of [1.25, 1.5, 2]) {
      await p.setViewportSize({width:1440/zoom,height:900/zoom});
      await intent.waitFor();
      const extra=await p.evaluate(()=>document.documentElement.scrollWidth-innerWidth);
      results.zoomEquivalent[zoom]=extra;
      assert.ok(extra<=1);
    }
    await p.setViewportSize({width:1440,height:900});
    const checklist = intent.locator('summary').filter({hasText:'Investigation checklist'});
    await checklist.click();
    await p.getByText('Participant purpose',{exact:true}).first().waitFor();
    await checklist.evaluate(e=>e.scrollIntoView({block:'center'}));
    await save(p,'checklist');
    await intent.getByText('Message 1',{exact:true}).first().click();
    await selected.waitFor();
    const mid = String(current.participant.message_id);
    assert.equal(await selected.getAttribute('data-message-id'),mid);
    await p.goBack(); await until(async()=>!p.url().includes('message='));
    assert.equal(await btn(filter,'HTTP API').getAttribute('aria-pressed'),'true');
    await p.goForward(); await selected.waitFor();
    await p.reload(); await selected.waitFor();
    await save(p,'source');
    results.workflows.push('filter, history, live arrival and source refresh');
    for (const [url, name] of [['/calls','calls'], ['/chats','sms'], ['/chats','telegram'], ['/intel','intelligence'],
      ['/networks','networks'], ['/system','system']]) {
      await navigate(url, p.locator('main h2, main h1').first(), name);
      if (url === '/chats') {
        await btn(filter, name === 'sms' ? 'Twilio SMS' : 'SMS (via Telegram)').click();
        await intent.waitFor();
        await pause(280);
      }
      if (name === 'intelligence') await btn(p, 'Suspected scams').click();
      await view(p,name);
      if (name === 'networks') {
        const campaigns = p.getByRole('region', {name:'Script campaigns'});
        await campaigns.getByRole('button', {name:/2 cases/}).click();
        await btn(campaigns, 'All campaigns').waitFor();
        await until(async () => await campaigns.getByRole('button', { name:/Synthetic/ }).count() === 2);
        await view(p, 'campaign');
        await btn(campaigns, 'All campaigns').click();
      }
    }
    await navigate(link, group(p,'INR 600'), 'detail');
    const related = p.getByRole('region',{name:'Related investigations'});
    await related.evaluate(e=>e.scrollIntoView({block:'center'}));
    await save(p,'related');
    await related.locator('a').filter({hasText:ids.sms}).click();
    await selected.waitFor();
    assert.ok(p.url().includes(ids.sms));
    assert.equal(await group(p,'INR 600').count(),0);
    await p.goBack(); await group(p,'INR 600').waitFor();
    const evidence = group(p,'INR 600');
    await evidence.evaluate(e=>e.scrollIntoView({block:'center'}));
    await save(p,'evidence');
    const correction = btn(evidence,'Correct value');
    await btn(evidence,'Reject evidence').focus();
    await p.keyboard.press('Tab');
    assert.ok(await correction.evaluate(e => e === document.activeElement));
    await p.keyboard.press('Enter');
    const dialog = p.getByRole('dialog',{name:'Correct evidence'});
    await dialog.waitFor();
    await view(p,'correction');
    assert.ok(await dialog.getByLabel('Supported replacement').evaluate(e => e === document.activeElement));
    await p.keyboard.press('Tab');
    assert.ok(await btn(dialog,'Cancel').evaluate(e => e === document.activeElement));
    await p.keyboard.press('Escape');
    await dialog.waitFor({state:'hidden'});
    assert.ok(await correction.evaluate(e => e === document.activeElement));
    assert.equal((await api(ids.api)).item_reviews.length,0);
    results.workflows.push('keyboard correction and restored focus');
    const counts = async detail => {
      const values = detail.analytics.evidence;
      assert.deepEqual(detail.report_state.report.analytics.evidence,values);
      const { active, human_reviewed, corrected, rejected, unverified } = values;
      const facts = p.getByRole('region',{name:'Report facts'}).first();
      await facts.getByText(active+' supported, including '+human_reviewed+' confirmed by a reviewer.',{exact:true}).waitFor();
      await facts.getByText(corrected+' corrected · '+rejected+' excluded · '+unverified+' unverified',{exact:true}).waitFor();
      return values;
    };
    const before = await counts(current);
    const review = async (control, n) => {
      const r = p.waitForResponse(r=>r.url().endsWith('/evidence/review') && r.request().method()==='POST');
      await control.click();
      assert.equal((await r).status(),200);
      await until(async()=>{const c=await api(ids.api);return c.item_reviews.length===n && c.report_state.status==='available'
        && c.report_state.report.version===n+1;});
      await p.getByText(new RegExp('version '+(n+1)+', generated','i')).first().waitFor();
      return counts(await api(ids.api));
    };
    const replacement = group(p,'INR 800');
    const confirmed = await review(btn(replacement,'Confirm evidence'),1);
    assert.equal(confirmed.human_reviewed,before.human_reviewed+1);
    assert.equal(confirmed.active,before.active);
    await replacement.getByText('Confirmed by reviewer',{exact:true}).waitFor();
    await replacement.getByText('Review history (1)',{exact:true}).waitFor();
    await correction.click();
    await dialog.getByLabel('Supported replacement').selectOption('INR 800');
    const corrected = await review(btn(dialog,'Save correction'),2);
    assert.equal(corrected.active,confirmed.active-1);
    assert.equal(corrected.corrected,confirmed.corrected+1);
    await evidence.getByText('Replaced by reviewer',{exact:true}).waitFor();
    await evidence.getByText('Review history (1)',{exact:true}).click();
    await evidence.getByText(/^corrected to INR 800,/).waitFor();
    await save(p,'history');
    const changed = await api(ids.api);
    assert.ok(!JSON.stringify(changed.checklist).includes('INR 600'));
    assert.ok(changed.analytics.financial.some(f=>f.value==='INR 800'));
    const handle = group(p,'lantern.demo@okaxis');
    const rejected = await review(btn(handle,'Reject evidence'),3);
    assert.equal(rejected.rejected,corrected.rejected+1);
    assert.equal(rejected.active,corrected.active-1);
    await handle.getByText('Rejected by reviewer',{exact:true}).waitFor();
    await handle.getByText('Review history (1)',{exact:true}).waitFor();
    results.evidenceCounts = {before,confirmed,corrected,rejected};
    await related.waitFor({state:'detached'});
    assert.equal((await api(ids.sms)).related.length,0);
    results.workflows.push('confirm, correct, reject, history and link removal');
    const history = p.locator('summary').filter({hasText:'Previous versions'});
    await history.evaluate(e=>e.scrollIntoView({block:'center'}));
    await save(p,'report');
    await history.click();
    await save(p,'versions');
    const past = await download(p,'Download version 1 JSON','first.json');
    assert.equal(past.status,'historical');
    const now = await download(p,'Download JSON','report.json');
    assert.equal(now.report.version,4);
    assert.equal(now.report.analytics.evidence.human_reviewed,1);
    assert.equal(now.report.analytics.related.length,0);
    assert.equal(now.report.analytics.financial.some(r=>r.value==='INR 600'),false);
    await download(p,'PDF','report.pdf');
    results.workflows.push('refreshed report and historical JSON and current PDF');
    offline=true;
    await context.setOffline(true);
    await p.evaluate(()=>window.dispatchEvent(new Event('offline')));
    await pause(700);
    await save(p,'offline');
    await context.setOffline(false);
    await p.evaluate(()=>window.dispatchEvent(new Event('online')));
    await until(async()=>await p.getByText(/Live updates on/).count()>0);
    await pause(500);
    offline=false;
    const visible=await p.locator('[data-message-id]').evaluateAll(rows=>rows.map(r=>r.dataset.messageId));
    assert.equal(visible.length,new Set(visible).size);
    assert.equal(visible.length,current.messages.length);
    results.workflows.push('offline recovery and message uniqueness');
    deliberate=true;
    await navigate('/cases?case=c_eeeeeeeeeeee',btn(p,'Retry').first(),'error');
    await save(p,'error');
    await navigate('/playground',p.locator('.pg-card').first(),'playground');
    deliberate=false;
    await view(p,'playground');
    await p.locator('.pg-card').first().click();
    await p.getByLabel('Fictional incoming message').fill('I got a call from someone claiming to be from my bank. What should I do?');
    await btn(p,'Send message').click();
    await p.locator('.pg-incoming').first().waitFor();
    await p.getByLabel('Fictional incoming message').fill('I already paid ₹900. Please help.');
    await btn(p,'Send message').click();
    await p.getByText('Possible harm reported').first().waitFor();
    await view(p,'assistance');
    await btn(p,'Finish investigation').click();
    await btn(p,'View report').click();
    await btn(p,'Download JSON').waitFor();
    await view(p,'completed');
    const help = await download(p,'Download JSON','assistance.json');
    assert.equal(help.report.participant.intent,'recovery_assistance');
    assert.equal(help.report.analytics.related.length,0);
    assert.equal(help.report.generated_by,'deterministic');
    results.workflows.push('assistance and report without suspect attribution');
    for(const [screen,widths] of Object.entries(results.screens)){
      for(const [width,overflow] of Object.entries(widths)) assert.ok(overflow<=1,screen+' overflow at '+width+': '+overflow);
    }
    assert.deepEqual(results.errors,[]);
    console.log('Passed',results.workflows.length,'workflow groups');
  } catch(e) {
    await save(p,'failure');
    throw e;
  } finally {
    await write();
    await browser.close();
  }
}
main().catch(e=>{console.error(e);process.exitCode=1;});
