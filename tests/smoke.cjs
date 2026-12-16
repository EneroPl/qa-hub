// Run via tests/browser_smoke.py. No external requests, persistent sessions or production data.
const assert=require('node:assert/strict');
const fs=require('node:fs');
const {chromium}=require('playwright');
const base=process.env.QA_TEST_URL;
assert(/^http:\/\/127\.0\.0\.1:\d+$/.test(base));
const headers={Origin:base,'X-QA':'1','Content-Type':'text/markdown'};
const errors=[];
async function login(browser,role){
  const page=await browser.newPage();
  page.setDefaultTimeout(10000);
  page.on('pageerror',err=>errors.push(err.message));
  await page.route('**/*',r=>new URL(r.request().url()).origin===base?r.continue():r.abort());
  await page.addInitScript(()=>{
    const original=window.setTimeout;
    window.setTimeout=(fn,ms,...args)=>original(fn,ms===30000?300:ms,...args);
    // This fixture serves WSGI only. Exercise the regular HTTP fallback.
    window.WebSocket=undefined;
  });
  await page.goto(base);
  await page.fill('#login [name=login]',role);
  await page.fill('#login [name=password]',process.env.QA_TEST_PASSWORD);
  await page.click('#login button');
  await page.waitForSelector(role==='viewer'?'.release-summary':'.book-welcome');
  return page
}
async function run(){
  const browser=await chromium.launch({headless:true,channel:process.env.QA_BROWSER||'chrome'});
  try{
    const reader=await login(browser,'viewer');
    assert.deepEqual(await reader.locator('nav a').allTextContents(),['Релизы','Настройки']);
    assert.equal(await reader.locator('.ticket-bell,[data-act=qa-plan]').count(),0);
    assert.equal((await reader.request.get(base+'/api/taskbook')).status(),403);
    const tester=await login(browser,'tester');
    await tester.click('a[href="/#releases"]');
    await tester.waitForSelector('.ticket-bell',{state:'attached'});
    const admin=await login(browser,'admin');
    await admin.click('nav a[href="/#inbox"]');
    await admin.waitForSelector('.inbox-list .empty');
    await admin.click('nav a[href="/#settings"]');
    await admin.waitForSelector('[data-section=team]');
    await admin.click('[data-section=connections]');
    assert.equal(await admin.locator('#settings-connections .schedule').count(),0);
    const upload=await admin.request.post(base+'/api/reports/901.md',{
      headers,data:fs.readFileSync('examples/task-901.md')
    });
    assert.equal(upload.status(),200);
    for(const page of [tester,reader])await page.waitForSelector('.ticket-ver');
    await tester.click('.sync-actions [data-act=qa-plan]');
    await tester.click('[data-md=edit]');
    const draft=tester.locator('#md-source');
    const edited=(await draft.inputValue())+'\nЧерновик проверки';
    await draft.fill(edited);
    const plan=base+'/api/releases/800/regression/plan.md';
    const response=await admin.request.get(plan);
    const saved=await admin.request.post(plan,{
      headers:{...headers,'If-Match':response.headers().etag},data:await response.body()
    });
    assert.equal(saved.status(),200);
    await tester.waitForSelector('[data-snapshot-changed]');
    assert.equal(await draft.inputValue(),edited);
    await reader.waitForSelector('.release-run[data-act=qa-plan]');
    tester.once('dialog',d=>d.accept());
    await tester.keyboard.press('Escape');
    await tester.waitForSelector('.release-run .run-title b:text-is("План сохранён")');
    const requests=[];
    reader.on('request',r=>requests.push(new URL(r.url()).pathname));
    await reader.goto(base+'/reports/901/v1/r1');
    await reader.waitForSelector('.viewer .md-preview h1, .viewer .md-preview h2');
    assert(requests.includes('/api/report-history/901'));
    assert(!requests.includes('/api/reports'));
    assert.deepEqual(errors,[]);
    console.log('Browser smoke OK: three roles, QA updates, protected draft, scoped report history')
  }finally{await browser.close()}
}
run().catch(error=>{console.error(error);process.exitCode=1});
