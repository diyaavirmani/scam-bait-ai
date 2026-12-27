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
      await p.waitForTimeout(500);
      metrics[name] = await p.evaluate(() => ({
        fcp: performance.getEntriesByName('first-contentful-paint')[0]?.startTime,
        lcp: window.lcp, cls: window.cls,
        files: performance.getEntriesByType('resource').map(r=>[new URL(r.name).pathname,r.transferSize,r.duration]),
      }));
    }
    await p.getByLabel('Navigation menu').click();
    await p.keyboard.press('Escape');
    assert.ok(await p.getByLabel('Navigation menu').evaluate(b => b === document.activeElement));
    await p.getByLabel('Navigation menu').click();
    await p.locator('#site-nav a').first().click();
    assert.ok(await p.locator('#process').evaluate(s => Math.abs(s.getBoundingClientRect().top) < 2));
    await p.goBack();
    await cdp.send('Network.emulateNetworkConditions', {offline:false,latency:0,downloadThroughput:-1,uploadThroughput:-1});
    for (const [slug, name] of [['/','landing'], ['/privacy','privacy'], ['/terms','terms'], ['/contact','contact'], ['/missing','missing']]) {
      const response = await p.goto(base + slug);
      assert.equal(response.status(), slug === '/missing' ? 404 : 200);
      await p.locator('h1').waitFor();
      await p.evaluate(() => document.fonts.ready);
      metrics.widths[name] = [];
      for (const width of [320,360,390,430,768,1024,1280,1366,1440,1920]) {
        await p.setViewportSize({width,height:width === 320 ? 640 : width < 768 ? 844 : width < 1440 ? 720 : 900});
        const dims = await p.evaluate(() => [document.documentElement.scrollWidth, innerWidth]);
        assert.deepEqual(dims,[width,width],slug + ' at ' + width + ' ' + dims);
        if (slug === '/') {
          assert.ok(await p.locator('.headline .cta').evaluate(e=>e.getBoundingClientRect().bottom <= innerHeight));
        }
        metrics.widths[name].push(width);
        if ([390,1440].includes(width)) await p.screenshot({path:out+'/'+name+width+'.png',fullPage:true});
      }
    }
    assert.ok(requests.every(u => u.startsWith(base + '/') && !u.includes('/api/') && !u.includes('/health')));
    await p.goto(base);
    await p.setViewportSize({width:1280,height:720});
    metrics.frames = await p.evaluate(async () => {
      const el = document.querySelector('.headline a');
      const times = [];
      el.style.backgroundColor = '#1e40af';
      for (let i=0;i<24;i++) times.push(await new Promise(resolve=>requestAnimationFrame(resolve)));
      return 23000/(times.at(-1)-times[0]);
    });
    await p.locator('a[href*="scenario=recruitment"]').click();
    await p.getByText('Start: A job offer').click();
    await p.getByText('Next message',{exact:true}).first().waitFor();
    await p.reload();
    await p.getByText('Next message',{exact:true}).first().waitFor();
    assert.deepEqual(errors,[]);
  } finally {
    await fs.writeFile(out+'/site.json', JSON.stringify(metrics,null,2));
    await browser.close();
  }
}
main().catch(e=>{ console.error(e); process.exitCode=1; });
