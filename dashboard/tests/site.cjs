// Run against an isolated offline demo on loopback. No operator credentials or third-party requests.
const { chromium } = require('playwright-core');
const assert = require('node:assert/strict');
const fs = require('node:fs/promises');
const [base, out] = process.argv.slice(2);

async function main() {
  assert.match(base, /^http:\/\/127\.0\.0\.1:\d+$/);
  await fs.mkdir(out, { recursive: true });
  const browser = await chromium.launch({ executablePath: process.env.CHROMIUM_PATH });
  const errors = [], metrics = { browser: browser.version(), errors, widths: {} };
  try {
    const context = await browser.newContext({ viewport: { width: 390, height: 844 }, isMobile: true, hasTouch: true });
    const p = await context.newPage();
    const requests = [];
    p.on('pageerror', e => errors.push(e.message));
    p.on('request', r => requests.push(r.url()));
    p.on('console', m => { if (m.type() === 'error' && !m.text().includes('404')) errors.push(m.text()); });
    const cdp = await context.newCDPSession(p);
    await cdp.send('Network.enable');
    await cdp.send('Network.emulateNetworkConditions', {
      offline: false, latency: 60, downloadThroughput: 1_250_000, uploadThroughput: 250_000,
    });
    await p.addInitScript(() => {
      window.cls = 0;
      new PerformanceObserver(l => l.getEntries().forEach(e => {
        if (!e.hadRecentInput) window.cls += e.value;
      })).observe({type:'layout-shift', buffered:true});
      new PerformanceObserver(l => { window.lcp = l.getEntries().at(-1).startTime; })
        .observe({type:'largest-contentful-paint', buffered:true});
    });
    p.setDefaultTimeout(8000);
    for (const name of ['cold','warm']) {
      await p.goto(base);
      await p.locator('h1').waitFor();
      await p.evaluate(() => document.fonts.ready);
      await p.waitForFunction(() => window.lcp > 0);
      await p.waitForTimeout(500);
      metrics[name] = await p.evaluate(() => ({
        fcp: performance.getEntriesByName('first-contentful-paint')[0]?.startTime,
        lcp: window.lcp, cls: window.cls,
        files: performance.getEntriesByType('resource').map(r=>[new URL(r.name).pathname,r.transferSize,r.duration]),
      }));
    }
    await p.getByLabel('Navigation menu').click();
    await p.locator('#site-nav[open]').waitFor();
    await p.screenshot({path:out+'/menu.png'});
    await p.keyboard.press('Escape');
    assert.ok(await p.getByLabel('Navigation menu').evaluate(b => b === document.activeElement));
    await p.getByLabel('Navigation menu').click();
    await p.locator('#site-nav a').first().click();
    await p.waitForFunction(() => Math.abs(document.querySelector('#process').getBoundingClientRect().top) < 2);
    await p.goBack();
    await cdp.send('Network.emulateNetworkConditions', {offline:false,latency:0,downloadThroughput:-1,uploadThroughput:-1});
    for (const [slug, name] of [['/','landing'], ['/privacy','privacy'], ['/terms','terms'], ['/contact','contact'], ['/missing','missing']]) {
      const response = await p.goto(base + slug);
      assert.equal(response.status(), slug === '/missing' ? 404 : 200);
      await p.locator('h1').waitFor();
      await p.evaluate(() => document.fonts.ready);
      metrics.widths[name] = [];
      for (const width of [320,360,375,390,412,430,768,820,1024,1280,1366,1440,1536,1920]) {
        await p.setViewportSize({width,height:width === 320 ? 640 : width < 768 ? 844 : width < 1440 ? 720 : 900});
        const dims = await p.evaluate(() => [document.documentElement.scrollWidth, innerWidth]);
        assert.deepEqual(dims,[width,width],slug + ' at ' + width + ' ' + dims);
        if (slug === '/') {
          const tryIt = p.locator('.site-head .cta');
          assert.ok(await tryIt.evaluate(e=>e.getBoundingClientRect().bottom <= innerHeight && e.offsetWidth > 0));
          assert.equal((await tryIt.innerText()).trim(), 'Try it!');
          assert.equal(await tryIt.locator('svg.lucide-arrow-down').count(), 1);
          await tryIt.click();
          assert.equal(await tryIt.getAttribute('aria-expanded'), 'true');
          const options = p.locator('#try-options');
          assert.equal(await options.locator('button:disabled').count(), 2);
          assert.match(await options.locator('button').last().innerText(), /^SMS \(via Telegram\)\s+Messaging unavailable$/);
          assert.equal(await p.locator('#channels h3').last().innerText(), 'SMS (via Telegram)');
          assert.match(await p.locator('#channels .channel').last().getByText(/not carrier SMS/).innerText(), /through Telegram, not carrier SMS/);
          assert.match(await p.locator('.headline button').last().innerText(), /^SMS \(via Telegram\)\s+Unavailable$/);
          assert.ok(await options.evaluate(e => {
            const rect = e.getBoundingClientRect();
            return rect.width > 0 && rect.left >= 0 && rect.right <= innerWidth;
          }));
          if ([390,1440].includes(width)) await p.screenshot({path:out+'/try-'+width+'.png'});
          await p.keyboard.press('Escape');
          assert.ok(await tryIt.evaluate(e => document.activeElement === e));
          assert.equal(await options.isVisible(), false);
          assert.equal(await p.locator('.headline button:disabled').count(), 2);
          assert.equal(await p.locator('.headline a,.mobile-dial').count(), 0);
          assert.equal(await p.locator('#process li').count(), 4);
          assert.match(await p.locator('h1').innerText(), /Scammers talk.[\s]*Our AI listens./);
          assert.equal(await p.locator('.call figcaption').getByText('ScamBait AI').count(), 0);
        }
        if (slug !== '/') assert.equal(await p.getByText('SMS (via Telegram)', {exact:false}).count(), 0);
        assert.equal(await p.locator('.brand svg,.brand img,.brand-mark,.headline .kicker').count(), 0);
        assert.equal(await p.getByText(/AI scam investigation/i).count(), 0);
        if (slug === '/' && width >= 1280) {
          const {left, right, gap} = await p.evaluate(() => {
            const bounds = selector => document.querySelector(selector).getBoundingClientRect();
            return {left: bounds('.headline').left, right: innerWidth - bounds('.call').right,
              gap: bounds('.call').left - bounds('.headline').right};
          });
          assert.ok(left < width * .06 && right < width * .06 && gap > width * .06);
        }
        assert.equal(await p.getByText(/playground/i).count(),0);
        assert.equal(await p.locator('[href*="playground"]').count(),0);
        assert.deepEqual(await p.locator('.site button,.site .cta,.site .outline-link,.site summary').evaluateAll(
          els => els.filter(e => e.clientWidth && (e.scrollWidth > e.clientWidth+1 || e.getBoundingClientRect().right > innerWidth+1)).map(e=>e.textContent)),[]);
        metrics.widths[name].push(width);
        if ([390,1440].includes(width)) await p.screenshot({path:out+'/'+name+width+'.png',fullPage:true});
      }
    }
    assert.ok(requests.every(u => u.startsWith(base + '/') && !u.includes('/api/') && !u.includes('/health')));
    await p.goto(base);
    await p.setViewportSize({width:1280,height:720});
    await p.locator('.headline').waitFor();
    assert.equal(await p.locator('#channels .off').count(), 2);
    assert.equal(await p.locator('#channels a').count(), 0);
    const bar = p.locator('.call .audio path').nth(20);
    await p.waitForFunction(() => document.querySelector('.call .audio path').getAnimations().length > 0);
    const level = () => bar.evaluate(e => getComputedStyle(e).transform);
    const initial = await level();
    await p.waitForFunction(value => getComputedStyle(document.querySelectorAll('.call .audio path')[20]).transform !== value, initial);
    assert.equal(await p.getByRole('button',{name:/^(Pause|Resume) animation$/}).count(), 0);
    await p.locator('.site-head .cta').click();
    await p.locator('h1').click();
    assert.equal(await p.locator('#try-options').isVisible(), false);
    await p.getByRole('navigation', {name:'Main'}).getByText('Channels').click();
    await p.waitForFunction(() => Math.abs(document.querySelector('#channels').getBoundingClientRect().top) < 2);
    await p.locator('#channels').screenshot({path:out+'/channels.png'});
    assert.equal(await p.locator('summary').count(),14);
    await p.locator('summary').first().focus();
    const start=await p.evaluate(()=>performance.now());
    await p.keyboard.press('Enter');
    await p.locator('details[open]').waitFor();
    metrics.faq_ms=await p.evaluate(async()=>{await new Promise(requestAnimationFrame); return performance.now()})-start;
    await p.emulateMedia({reducedMotion:'reduce'});
    assert.equal(await p.evaluate(()=>getComputedStyle(document.documentElement).scrollBehavior),'auto');
    assert.equal(await bar.evaluate(e=>e.getAnimations().length), 0);
    const script = p.locator('.call .transcript, .call .utterance, .call dl');
    assert.deepEqual(await script.evaluateAll(els => els.map(el => getComputedStyle(el).opacity)), Array(6).fill('1'));
    assert.deepEqual(await p.locator('.utterance strong').allTextContents(), ['Suspected Caller','AI Persona','Suspected Caller','AI Persona']);
    assert.match(await p.locator('.call').innerText(), /hiring@example.com/);
    await p.addStyleTag({ content: '.call :is(.transcript, .utterance, dl) { animation-play-state: paused !important; }' });
    await p.emulateMedia({reducedMotion:'no-preference'});
    await p.locator('.call').scrollIntoViewIfNeeded();
    // Inspect the actual animation timeline without relying on the speed of the test device.
    const stages = await script.evaluateAll(els => {
      const animations = els.map(el => el.getAnimations()[0]);
      const box = els[0].closest('figure');
      return [400, 1000, 2350, 3500, 4650, 5700].map(ms => {
        for (const animation of animations) animation.currentTime = ms;
        return { height: box.offsetHeight, visible: els.map(el => Number(getComputedStyle(el).opacity)) };
      });
    });
    assert.deepEqual(stages.map(s => s.visible), Array.from({length:6}, (_,i)=>Array.from({length:6}, (_,j)=>Number(j<=i))));
    assert.equal(new Set(stages.map(s => s.height)).size, 1);
    metrics.frames = await p.evaluate(async () => {
      const times = [];
      for (let i=0;i<24;i++) times.push(await new Promise(resolve=>requestAnimationFrame(resolve)));
      return 23000/(times.at(-1)-times[0]);
    });
    // Deliberately local, non-routable fixture data. Inspect URIs without opening handlers.
    await p.route(base+'/',async route=>{
      const response=await route.fetch();
      const html=(await response.text()).replace('id="root"','id="root" data-voice="+12025550101" data-sms="+12025550102" data-telegram="example_fixture_bot"');
      await route.fulfill({response,body:html});
    });
    await p.addInitScript(()=>{
      Object.defineProperty(navigator,'clipboard',{value:{writeText:async n=>{window.copied=n}}});
    });
    await p.goto(base);
    await p.locator('.headline').waitFor();
    assert.deepEqual(await p.locator('#channels a').evaluateAll(els=>els.map(e=>e.href)),
                     ['tel:+12025550101','https://t.me/example_fixture_bot']);
    await p.evaluate(() => document.fonts.ready);
    for (const [width,height] of [[320,640],[375,667],[390,844],[1024,720],[1366,768],[1440,900]]) {
      await p.setViewportSize({width,height});
      await p.evaluate(() => scrollTo({top:0,behavior:'instant'}));
      assert.deepEqual(await p.locator('.headline a').evaluateAll(els => els.map(e=>e.href)),
        ['tel:+12025550101','https://t.me/example_fixture_bot']);
      assert.ok(await p.locator('.headline a').evaluateAll(els=>els.every(e=>e.getBoundingClientRect().bottom <= innerHeight)));
      assert.ok(await p.evaluate(()=> document.documentElement.scrollWidth === innerWidth));
      if ([390,1440].includes(width)) await p.screenshot({path:out+'/published-'+width+'.png',animations:'disabled'});
    }
    await p.getByText('Copy number').first().click();
    await p.getByText('Number copied').waitFor();
    assert.equal(await p.evaluate(()=>window.copied),'+12025550101');
    await p.evaluate(()=>navigator.clipboard.writeText=async()=>{throw Error('denied')});
    await p.getByText('Copy number').last().click();
    await p.getByText(/copy it manually/).waitFor();
    await p.setViewportSize({width:375,height:667});
    await p.emulateMedia({reducedMotion:'reduce'});
    await p.evaluate(()=>scrollTo(0,0));
    await p.locator('.site-head .cta').click();
    const options = p.locator('#try-options');
    assert.deepEqual(await options.locator('a').evaluateAll(els=>els.map(e=>e.href)),
      ['tel:+12025550101', 'https://t.me/example_fixture_bot']);
    await p.keyboard.press('Tab');
    assert.ok(await options.locator('a').first().evaluate(e => e === document.activeElement));
    await p.keyboard.press('Escape');
    assert.equal(await options.isVisible(), false);
    await p.locator('.site-head .cta').click();
    await p.locator('.site-head .cta').click();
    assert.equal(await options.isVisible(), false);
    assert.equal(await p.locator('.mobile-dial').count(), 0);
    await p.unroute(base+'/');
    await p.route(base+'/',async route=>{
      const response=await route.fetch();
      const html=(await response.text()).replace('id="root"','id="root" data-telegram="example_fixture_bot"');
      await route.fulfill({response,body:html});
    });
    await p.goto(base);
    await p.locator('.headline').waitFor();
    assert.equal(await p.locator('.headline button:disabled').count(),1);
    assert.equal(await p.locator('.headline a').getAttribute('href'),'https://t.me/example_fixture_bot');
    assert.equal(await p.locator('.headline a').innerText(), 'SMS (via Telegram)');
    assert.equal(await p.locator('a[href^="tel:"]').count(),0);
    await p.screenshot({path:out+'/message-only.png'});
    assert.deepEqual(errors,[]);
  } finally {
    await fs.writeFile(out+'/site.json', JSON.stringify(metrics,null,2));
    await browser.close();
  }
}
main().catch(e=>{ console.error(e); process.exitCode=1; });
