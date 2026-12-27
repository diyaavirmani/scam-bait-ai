// Isolated browser regression with fictional viewer responses, no provider calls.
const { chromium } = require('playwright-core');
const assert = require('node:assert/strict');
const fs = require('node:fs/promises');
const [base] = process.argv.slice(2);
assert.match(base,/^http:\/\/127\.0\.0\.1:\d+$/);
(async()=>{
 const browser=await chromium.launch({executablePath:process.env.CHROMIUM_PATH});
 try {
  const p=await browser.newPage({viewport:{width:1440,height:900}});
  const errors=[];
  p.on('pageerror',e=>errors.push(e.message));
  const records=new Map();
  let n=0;
  function completed(i) {return {started:new Date(1767000000000+i*100000).toISOString(),ended:new Date(1767000050000+i*100000).toISOString(),closed:true,mode:'closed',assessment:'suspicious',pattern:'recruitment',summary:'Fictional case '+i,messages:[{sender:true,text:'Fictional message '+i,time:new Date().toISOString(),failed:false}],items:[]};}
  await p.route(base+'/**',async route=>{
    const pathname=new URL(route.request().url()).pathname;
    if(pathname==='/practice/view') {
      const h=route.request().headers();
      if(h['x-practice-code']){
        const token='fixture-'+(++n);records.set(token,completed(n));
        await route.fulfill({json:{token}});return;
      }
      const value=records.get(h['x-practice-view']);
      await route.fulfill({status:value?200:403,json:value||{}});return;
    }
    if(pathname==='/'||pathname.startsWith('/try/')){
      const response=await route.fetch();
      const html=(await response.text()).replace('id="root"','id="root" data-telegram="example_fixture_bot"');
      await route.fulfill({response,body:html});return;
    }
    await route.continue();
  });
  await p.goto(base);
  assert.equal(await p.getByRole('link',{name:'Try it',exact:true}).count(),2);
  await p.getByRole('link',{name:'Try it',exact:true}).first().click();
  await p.getByRole('heading',{name:'Call',exact:true}).waitFor();
  assert.equal(await p.locator('a[href^="tel:"]').count(),0);
  await p.getByRole('button',{name:'Twilio phone'}).click();
  await p.getByLabel('Connect your live transcript').waitFor();
  for(const width of [1440,1280,1024,768,430,390,375]){
    await p.setViewportSize({width,height:900});
    assert.equal(await p.evaluate(()=>document.documentElement.scrollWidth),width);
  }
  await p.setViewportSize({width:1440,height:900});
  async function pair(code) {
    await p.getByLabel('Connect your live transcript').fill(code);
    await p.getByRole('button',{name:'Show my session'}).click();
    await p.getByRole('dialog').waitFor();
    await p.getByRole('button',{name:'Dismiss'}).click();
  }
  await pair('0000000001');
  assert.equal(await p.locator('#collected tbody tr').count(),1);
  const download=p.waitForEvent('download');
  await p.getByRole('button',{name:'CSV',exact:true}).click();
  assert.match(await fs.readFile(await (await download).path(),'utf8'),/call.*suspicious/);
  await p.getByRole('button',{name:'Start another exercise'}).click();
  await pair('0000000002');
  assert.equal(await p.locator('#collected tbody tr').count(),2);
  await p.reload();
  await p.locator('#collected tbody tr').nth(1).waitFor();
  assert.equal(await p.getByRole('dialog').isVisible(),false);
  await p.getByRole('button',{name:'Call',exact:true}).last().click();
  await p.getByText('Fictional case 1',{exact:true}).waitFor();
  assert.equal(await p.getByRole('dialog').isVisible(),false);
  await p.getByRole('button',{name:'Messages',exact:true}).click();
  await p.getByRole('heading',{name:'Messages',exact:true}).waitFor();
  await pair('0000000003');
  assert.equal(await p.locator('#collected tbody tr').count(),3);
  assert.deepEqual(errors,[]);
  console.log('Both channel journeys, seven responsive widths, history, reload, completion, empty CSV passed.');
 } finally {await browser.close();}
})().catch(e=>{console.error(e);process.exitCode=1;});
