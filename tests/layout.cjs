// Optional browser regression check. No service, accounts or production data required.
// With Playwright on NODE_PATH, run node tests/layout.cjs from qa-hub.
const assert = require('node:assert/strict');
const path = require('node:path');
const { chromium } = require('playwright');
const origin = 'http://qa.test';
const files = path.join(__dirname, '..', 'web');
const owner = {id:1, name:'Test Owner', login:'owner', role:'admin', active:true};
const longest = {id:2, name:'Я'.repeat(60), login:'m'.repeat(40), role:'tester', active:false};
const sample = {id:3, name:'Анна Петрова', login:'a.petrova', role:'viewer', active:true};
const report = {id:1, task:'100001', title:'Карточка товара и выбор способа доставки', day:'2026-12-16',
  author:'Импорт', release:'v3.34.0', verdict:'fix', bugs:3, version:1, rev:1, size:1234567};
const scenario = {id:'reg-1', task:report.task, title:'Проверка корзины', taskTitle:report.title,
  kind:'Проверка', platforms:['mobile'], actions:'Действия', expected:'Результат', smoke:true};
const widths = [320,360,390,430,480,600,760,768,820,900,1024,1280,1366,1440,1920];
const withShots = process.env.QA_SCREENSHOTS;
const problems = new Set();
async function run() {
  const browser = await chromium.launch({headless:true, channel:process.env.QA_BROWSER || 'chrome'});
  try {
    const page = await browser.newPage({viewport:{width:1366,height:768}});
    page.setDefaultTimeout(4000);
    page.on('pageerror', e=>problems.add(e.message));
    const data = {
      me:{user:owner, setup:false, external:true},
      users:[owner], invitations:[],
      reports:[{...report,history:[report]}], cases:[scenario]
    };
    await page.route('**/*', route=>{
      const url = new URL(route.request().url());
      if(url.origin!==origin) return route.abort();
      const key = url.pathname.slice(5);
      if(url.pathname.startsWith('/api/') && Object.hasOwn(data,key))
        return route.fulfill({json:data[key], status:data[key] ? 200 : 401});
      const file = url.pathname.slice(1);
      if(file.startsWith('file/'))return route.fulfill({contentType:'text/html',body:'<p>QA</p>'});
      if(!['ui.js','ui.css','board.js','board.css','brand.svg',''].includes(file) && !file.startsWith('reports/')) return route.abort();
      return route.fulfill({path:path.join(files, !file||file.startsWith('reports/')?'index.html':file)});
    });
    const check = async (label, sizes=widths)=>{
      for (const width of sizes) {
        await page.setViewportSize({width,height:width===600?340:800});
        const failures = await page.evaluate(()=>{
          const result = [];
          const right = document.documentElement.clientWidth;
          if(document.documentElement.scrollWidth>right+1) result.push('page');
          for(const el of document.querySelectorAll('header,nav,nav a,.columns,.stack,.box,.profile,.userline,.panel,.tools,.btn,.trail,dialog,.history,.case,.menu,.reports tr,.account')) {
            if(!el.getClientRects().length) continue;
            const box = el.getBoundingClientRect();
            if(box.left < -1 || box.right > right+1 || el.scrollWidth>el.clientWidth+1)
              result.push(el.className||el.nodeName);
          }
          return [...new Set(result)];
        });
        if(failures.length) problems.add(label+' '+width+'px: '+failures.join(', '));
        if(withShots && [360,768,1366].includes(width))
          await page.screenshot({path:'work/'+withShots+'-'+label+'-'+width+'.png',fullPage:true});
      }
    };
    async function visit(suffix,selector){
      await page.goto(origin+suffix);
      await page.locator(selector).first().waitFor();
    }
    await visit('/#settings','.profile');
    await check('settings');
    data.users=[owner,longest,sample];
    data.invitations=[{...sample,expires:1797570000}];
    await page.reload();
    await page.locator('[data-act=revoke]').waitFor();
    await check('team');
    assert.equal(await page.locator('.people > .userline').count(),4,'Each account and invite must be a separate row');
    assert.equal(await page.locator('.profile .btn').count(),0,'Actions must be outside identity row');
    await page.locator('[data-act=invite]').click();
    await check('invite',[320,360,600,768,1366]);
    await page.keyboard.press('Escape');
    data.me.user=longest;
    await page.reload();
    await page.locator('.profile').waitFor();
    assert.equal(await page.locator('.people').count(),0);
    await check('member');
    await visit('/','.reports');
    await check('catalog');
    await page.locator('[data-act=upload]').click();
    await check('upload',[320,360,600,768,1366]);
    await page.keyboard.press('Escape');
    await page.locator('[data-act=history]').click();
    await check('history',[320,360,600,768,1366]);
    await page.keyboard.press('Escape');
    data.cases=[
      {...scenario,release:'v3.9.0'},
      {...scenario,release:'v3.34.0',taskTitle:'Первая задача',pre:'Открыть документ'},
      {...scenario,release:'v3.34.0',task:'100002',taskTitle:'Вторая задача',id:'reg-2'},
      {...scenario,release:'v3.34.0',id:'reg-3',title:'Длинное название без пробелов '+'Я'.repeat(70)},
      {...scenario,release:null,id:'reg-4'}
    ];
    await visit('/#regression','.reg-task');
    const select=page.locator('#reg-release');
    const group=page.locator('.reg-release').first();
    const task=group.locator('.reg-task').first();
    assert.equal(await page.locator('main input,main select').count(),1);
    assert.deepEqual(await select.locator('option').allTextContents(),['Все релизы','v3.34.0','v3.9.0','Без релиза']);
    assert.equal(await group.locator('.reg-task').count(),2);
    assert.equal(await task.locator('.case').count(),2);
    assert.equal(await page.locator('.case:visible').count(),0);
    assert.equal(await task.locator('.report-link').getAttribute('href'),'/reports/100001');
    await check('regression');
    await task.locator('summary').first().click();
    await task.locator('.case summary').first().click();
    assert.equal(await task.locator('.case-body:visible').count(),1);
    await check('checks');
    await select.selectOption({label:'v3.9.0'});
    assert.equal(await page.locator('.reg-release:visible').count(),1);
    assert.equal(await page.locator('.reg-task:visible').count(),1);
    assert.equal(await page.locator('.reg-heading:visible').innerText(),'Релиз v3.9.0');
    await select.selectOption({label:'Без релиза'});
    assert.equal(await page.locator('.reg-heading:visible').innerText(),'Без релиза');
    await select.selectOption({label:'Все релизы'});
    assert.equal(await page.locator('.reg-release:visible').count(),3);
    assert.equal(await task.locator('.case-body:visible').count(),1);
    await group.locator('summary').first().click();
    await select.selectOption({label:'v3.34.0'});
    assert.equal(await page.locator('.reg-task:visible').count(),2);
    data.cases=[];
    await page.reload();
    await page.locator('.regression .empty').waitFor();
    assert.equal(await page.locator('.reg-release').count(),0);
    await visit('/reports/100001','.viewer');
    await check('viewer');
    data.me.user=owner;
    data.me.releases=[{id:22,tag:'v3.34.0',synced:Date.now()/1000}];
    data.me.connected=true;
    data.me.planfix='https://example.planfix.ru';
    const bug={key:'1-1',title:'Ошибка в выборе способа доставки',code:'QA-001',severity:'Major'};
    const entry={id:'100001',name:report.title,status:'Разработка',updated:Date.now()/1000,issues:[bug],checks:[],report,readiness:'untested',total:0,completed:0,checklist:[]};
    const pfBug={key:'pf-task-46',title:'Bug: Документ',code:'№46',status:'В работе',done:false};
    const returned={...entry,id:'100003',name:'Проверка после доработки',status:'Выполненная',
      readiness:'reopened',total:3,completed:2,nested:1,nestedDone:0,report:null,issues:[],planfixIssues:[pfBug],checklist:[
        {id:44,name:'Разработка',done:true,status:'Завершенная'},
        {id:45,name:'Тестирование '+ 'Я'.repeat(80),done:true,status:'Выполненная',nested:1,nestedDone:0,
         children:[{...pfBug,id:46,name:pfBug.title,bug:true}]}]};
    const board={...data.me.releases[0],status:'В работе',tasks:[entry,returned,{...entry,id:'100002',name:'Я'.repeat(80),status:'Очередь разработки',readiness:'ready',total:1,completed:1,report:null,issues:[]}]};
    data['board/22']=board;
    data['board/22/100001']={...board,tasks:[entry]};
    data['board/22/100003']={...board,tasks:[returned]};
    await visit('/','.lanes');
    await check('board');
    assert.equal(await page.locator('.ticket button,[draggable=true]').count(),0);
    assert.equal(await page.locator('.ring b').innerText(),'33,3%');
    await page.locator('.m-pending').click();
    assert.equal(await page.locator('.ticket').count(),1);
    await page.locator('.ticket .reopened').click();
    await page.locator('.return-note').waitFor();
    assert.equal(await page.locator('.pf-item.checked').count(),2);
    assert.equal(await page.locator('.pf-item a').last().getAttribute('href'),'https://example.planfix.ru/task/46');
    assert.equal(await page.locator('.pf-item small').last().innerText(),'В работе');
    await check('reopened');
    await page.locator('.go-back').click();
    await page.locator('[data-act=qa-reset]').click();
    await page.locator('#group-by').selectOption('verdict');
    await page.locator('.lane h3').getByText('На доработку').waitFor();
    await page.locator('.m-open').click();
    await page.locator('.ticket[data-issue="pf-task-46"] a').click();
    await page.locator('#focus-check').waitFor();
    assert.equal(await page.locator('#focus-check a').getAttribute('href'),'https://example.planfix.ru/task/46');
    await page.locator('.go-back').click();
    await page.locator('.segmented a[href="#bugs/22"]').click();
    await page.locator('.ticket[data-issue="1-1"] a').click();
    await page.locator('#focus-issue[open]').waitFor();
    assert.equal(await page.locator('.test-result a').getAttribute('href'),'/reports/100001/v1/r1');
    await check('task');
    data.me.user=sample;
    await visit('/#releases/22','.ticket');
    assert.equal(await page.locator('.ticket button, [data-act=qa-sync], [data-act=upload]').count(),0);
    await page.locator('.m-untested').click();
    assert.equal(await page.locator('.ticket').count(),1);
    data.me={...data.me,user:owner,releases:[],sources:[22,23],sync:{error:'Нет связи с Planfix'}};
    await visit('/','.retry');
    assert.equal(await page.locator('[data-act=qa-sync]').count(),2);
    await check('retry',[320,360,600,768,1366]);
    data.me=null;
    await visit('/','#login');
    await check('login',[320,360,600,768,1366]);
    assert.deepEqual([...problems],[]);
    console.log('Layout OK at '+widths.join(', ')+' px');
  } finally { await browser.close() }
}
run().catch(error=>{console.error(error);process.exitCode=1});
