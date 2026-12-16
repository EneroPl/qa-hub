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
      if(key==='releases/22/regression/plan.md')return route.fulfill({contentType:'text/markdown',
        body:'# Регресс v3.34.0\n\n- [ ] **case-1** <img src=x> Проверка'});
      if(key==='reports/100001/v1/r1.md')return route.fulfill({contentType:'text/markdown',body:'# QA · Пример\n- Задача: 100001'});
      if(url.pathname.startsWith('/api/') && Object.hasOwn(data,key))
        return route.fulfill({json:data[key], status:data[key] ? 200 : 401});
      const file = url.pathname.slice(1);
      if(file.startsWith('file/'))return route.fulfill({contentType:'text/markdown',body:'# QA · Пример'});
      if(!['ui.js','ui.css','board.js','board.css','markdown.js','markdown.css','brand.svg',''].includes(file) && !file.startsWith('reports/')) return route.abort();
      return route.fulfill({path:path.join(files, !file||file.startsWith('reports/')?'index.html':file)});
    });
    const check = async (label, sizes=widths)=>{
      for (const width of sizes) {
        await page.setViewportSize({width,height:width===600?340:800});
        const failures = await page.evaluate(()=>{
          const result = [];
          const right = document.documentElement.clientWidth;
          if(document.documentElement.scrollWidth>right+1) result.push('page');
          const folded=[...document.querySelectorAll('.lane.folded')];
          if(folded.length){
            const sizes=folded.map(l=>l.getBoundingClientRect());
            if(new Set(sizes.map(s=>s.height)).size!==1)result.push('unequal folded heights');
            if(innerWidth>900&&sizes.some(s=>s.width>32))result.push('wide folded lane');
            if(innerWidth<=900&&sizes.some(s=>s.height>42))result.push('tall folded row');
            if(folded.some(l=>l.scrollWidth>l.clientWidth+1||l.scrollHeight>l.clientHeight+1))result.push('folded overflow');
          }
          for(const el of document.querySelectorAll('header,nav,nav a,.columns,.stack,.box,.profile,.userline,.panel,.btn,.trail,dialog,.history,.check-item,.run-tools,.step-picker,.release-summary,.summary-qa,.menu,.account')) {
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
    assert.equal(await page.locator('[data-act=remove-member]').count(),2);
    await page.locator('[data-act=edit]').first().click();
    assert.equal(await page.locator('#person [name=active]').count(),0);
    const editing=page.waitForRequest(r=>r.method()==='POST' && r.url()===origin+'/api/users');
    await page.locator('#person select').selectOption('viewer');
    await page.locator('#person .primary').click();
    assert.deepEqual((await editing).postDataJSON(),{id:longest.id,role:'viewer',password:''});
    await page.locator('dialog').waitFor({state:'hidden'});
    await page.locator('[data-act=remove-member]').first().click();
    assert.ok((await page.locator('dialog').innerText()).includes(longest.login));
    assert.equal(await page.locator('dialog .actions [data-act=close]:focus').count(),1);
    await check('remove-member',[320,360,600,768,1366]);
    await page.locator('dialog .actions [data-act=close]').click();
    assert.equal(await page.locator('.people > .userline').count(),4);
    assert.equal(await page.locator('.profile .btn').count(),0,'Actions must be outside identity row');
    await page.locator('[data-act=invite]').click();
    await check('invite',[320,360,600,768,1366]);
    await page.keyboard.press('Escape');
    data.me.user=longest;
    await page.reload();
    await page.locator('.profile').waitFor();
    assert.equal(await page.locator('.people').count(),0);
    await check('member');
    const writes=[];
    page.on('request',req=>{if(req.method()!=='GET')writes.push(req.method()+' '+req.url())});
    await visit('/','.check-item');
    assert.deepEqual(await page.locator('nav a').allTextContents(),['Релизы','Проверки','Настройки']);
    await check('materials');
    await page.locator('[data-act=upload]').click();
    await check('upload',[320,360,600,768,1366]);
    await page.keyboard.press('Escape');
    await page.locator('[data-act=history]').click();
    await check('history',[320,360,600,768,1366]);
    assert.equal(await page.locator('.history a.name').getAttribute('href'),'/reports/100001/v1/r1');
    await page.keyboard.press('Escape');
    data.cases=[
      {...scenario,release:'v3.9.0'},
      {...scenario,release:'v3.34.0',taskTitle:'Первая задача',pre:'Открыть документ'},
      {...scenario,release:'v3.34.0',task:'100002',taskTitle:'Вторая задача',id:'reg-2'},
      {...scenario,release:'v3.34.0',id:'reg-3',title:'Длинное название без пробелов '+'Я'.repeat(70),smoke:false,platforms:['pc']},
      {...scenario,release:null,id:'reg-4'}
    ];
    await visit('/#regression','[data-scope=cases][aria-pressed=true]');
    assert.equal(await page.locator('.check-item').count(),2);
    assert.equal(await page.locator('#scenario option').count(),4);
    await visit('/#reports','[data-scope=reports][aria-pressed=true]');
    assert.equal(await page.locator('.check-item').count(),1);
    await page.locator('#query').fill('нет совпадений');
    await page.locator('[data-clear]').click();
    assert.equal(await page.locator('.check-item').count(),2);
    await page.locator('#query').fill('импорт');
    assert.equal(await page.locator('.check-item').count(),1);
    await visit('/reports/100001','.viewer');
    await check('viewer');
    data.me.user=owner;
    data.me.releases=[{id:22,tag:'v3.34.0',synced:Date.now()/1000},{id:21,tag:'v3.33.0',synced:Date.now()/1000}];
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
    const lanes=page.locator('.lanes');
    const checkBoardFit=async count=>{
      assert.equal(await lanes.locator('.lane:not(.folded)').count(),count);
      for(const width of [1280,1366,1440,1536,1707,1920]){
        await page.setViewportSize({width,height:900});
        const head=await page.locator('.release-summary').boundingBox();
        assert.ok(head.y+head.height<=250,'Release header includes regression summary at '+width+'px');
        const overflow=await lanes.evaluate(el=>el.scrollWidth-el.clientWidth);
        assert.equal(overflow,0,count+' open columns at '+width+'px');
      }
    };
    data['board/22']={...board,tasks:[entry,board.tasks[2]]};
    await visit('/#releases/22','.ticket');
    await checkBoardFit(5);
    const planButton=page.locator('.sync-actions [data-act=qa-plan]');
    await planButton.click();
    await page.locator('.md-case').waitFor();
    assert.equal(await page.locator('.md-preview img').count(),0);
    await page.locator('[data-md=edit]').click();
    await page.locator('#md-source').press('End');
    await page.locator('[data-md=view]').click();
    await page.locator('[data-md=start]').click();
    assert.equal(await page.locator('[data-md=publish]').isDisabled(),true);
    await page.locator('.md-case select').selectOption('x');
    assert.equal(await page.locator('[data-md=publish]').isEnabled(),true);
    await check('run',[320,390,768,1366]);
    await page.locator('.md-case select').selectOption(' ');
    await page.keyboard.press('Escape');
    board.columns={tasks:['Разработка','Очередь разработки','Выполненная','Архив','Согласование'],bugs:['В работе','Завершенная']};
    data['board/22']=board;
    data['board/21']={...board,...data.me.releases[1],tasks:[{...entry,status:'Архив',issues:[],report:null,
      planfixIssues:[{...pfBug,status:'Завершенная',done:true}]}]};
    data['board/22/100001']={...board,tasks:[entry]};
    data['board/22/100003']={...board,tasks:[returned]};
    data['board/21/100001']={...data['board/21']};
    await visit('/#checks/22','.source-tree .pf-item');
    assert.equal(await page.locator('.check-item').first().getAttribute('data-id'),returned.id);
    assert.equal(await page.locator('.source-tree .pf-item').count(),3);
    assert.equal(await page.locator('.no-steps').count(),1);
    await check('checks-list');
    await page.locator('[data-scope=cases]').click();
    assert.equal(await page.locator('.check-item').count(),2);
    await page.locator('[data-id="100001"]').click();
    assert.equal(await page.locator('#scenario option').count(),2,'Only matching task and release');
    assert.equal(await page.locator('.evidence a').getAttribute('href'),'/reports/100001/v1/r1');
    assert.ok((await page.locator('.step-body').innerText()).includes('Открыть документ'));
    await page.locator('[data-mode=smoke]').click();
    assert.equal(await page.locator('#scenario option').count(),1);
    await page.locator('[data-mark=repeat]').click();
    await page.locator('[data-mode=all]').click();
    assert.equal(await page.locator('#scenario').inputValue(),'1');
    await check('checks-step');
    await page.locator('[data-mark=ok]').click();
    await page.locator('#device').selectOption('mobile');
    assert.equal(await page.locator('[data-mode=repeat] b').innerText(),'0');
    await page.locator('[data-mark=ok]').click();
    await page.locator('#device').selectOption('');
    assert.equal(await page.locator('[data-mode=repeat] b').innerText(),'1');
    await page.locator('[data-id="100002"]').click();
    await page.locator('#device').selectOption('mobile');
    await page.locator('[data-mark=repeat]').click();
    await page.locator('.repeat-list').click();
    assert.equal(await page.locator('.repeat-rows button').count(),2);
    await check('repeat',[320,390,768,1366]);
    await page.locator('.repeat-rows button').filter({hasText:'100001'}).click();
    assert.equal(await page.locator('#scenario').inputValue(),'0');
    assert.equal(await page.locator('#device').inputValue(),'');
    await page.reload();
    await page.locator('[data-mode=repeat]').click();
    assert.equal(await page.locator('#scenario option').count(),1);
    assert.equal(await page.locator('[data-mark=repeat]').getAttribute('aria-pressed'),'true');
    await page.locator('[data-mark=ok]').click();
    assert.equal(await page.locator('[data-mode=repeat] b').innerText(),'0');
    await page.setViewportSize({width:390,height:840});
    await page.locator('.check-back').click();
    assert.equal(await page.locator('#check-detail').isVisible(),false);
    await page.locator('[data-id="100001"]').click();
    assert.equal(await page.locator('#check-list').isVisible(),false);
    await page.setViewportSize({width:1366,height:768});
    await page.locator('#check-release').selectOption('21');
    await page.locator('a[href="#releases/21/100001"]').waitFor();
    assert.equal(await page.locator('#scenario').count(),0);
    assert.equal(await page.locator('.repeat-list').isVisible(),false);
    assert.equal(await page.locator('.evidence a').count(),0);
    data.me.user=sample;
    await visit('/#checks/22/100001','#scenario');
    assert.equal(await page.locator('[data-act=upload],[data-mark],[data-act=qa-sync]').count(),0);
    assert.equal(await page.locator('.repeat-list').isVisible(),false);
    assert.deepEqual(writes,[],'Monitoring and personal marks are read-only');
    data.me.user=owner;
    await visit('/','.lanes');
    await check('board');
    assert.equal(await page.locator('.ticket button,[draggable=true]').count(),0);
    assert.equal(await page.locator('.ring b').innerText(),'33,3%');
    const labels=()=>page.locator('.lane-label').allTextContents();
    const changeRelease=async id=>{
      await page.locator('#release-picker').selectOption(String(id));
      await page.locator('.segmented [aria-current][href$="/'+id+'"]').waitFor()
    };
    const taskLabels=await labels();
    assert.ok(taskLabels.includes('Согласование'));
    await page.setViewportSize({width:1707,height:850});
    const readLeft=()=>lanes.evaluate(el=>el.scrollLeft);
    const drag=async (target,distance)=>{
      const bounds=await target.boundingBox();
      const x=bounds.x+bounds.width/2,y=bounds.y+bounds.height/2;
      await page.mouse.move(x,y);
      await page.mouse.down();
      await page.mouse.move(x+distance,y+2,{steps:10});
      await page.mouse.up()
    };
    assert.ok(await lanes.evaluate(el=>el.scrollWidth>el.clientWidth));
    const devCard=page.locator('.ticket[data-task="100001"] strong');
    await drag(devCard,-260);
    assert.ok(await readLeft()>=250);
    assert.equal(await page.locator('.task-detail').count(),0);
    const devToggle=page.locator('[data-lane="Разработка"] .lane-toggle');
    await drag(devToggle,260);
    assert.equal(await readLeft(),0);
    assert.equal(await devToggle.getAttribute('aria-expanded'),'true');
    const initialWidth=(await devToggle.locator('..').boundingBox()).width;
    const arch=page.locator('[data-lane="Архив"]');
    const toggle=arch.locator('.lane-toggle');
    assert.equal(await toggle.locator('b').innerText(),'0');
    await toggle.click();
    assert.equal(await toggle.getAttribute('aria-expanded'),'false');
    await changeRelease(21);
    assert.deepEqual(await labels(),taskLabels);
    assert.equal(await toggle.locator('b').innerText(),'1');
    assert.equal(await arch.locator('.ticket').isVisible(),false);
    await page.reload();
    await page.locator('[data-lane="Архив"].folded').waitFor();
    await toggle.press('Enter');
    assert.equal(await arch.locator('.ticket').isVisible(),true);
    await page.locator('[data-act=qa-fold-empty]').click();
    assert.equal(await page.locator('.lane.folded').count(),taskLabels.length-1);
    assert.equal((await arch.locator('h3').boundingBox()).width,initialWidth);
    assert.equal(await lanes.evaluate(el=>el.scrollWidth),await lanes.evaluate(el=>el.clientWidth));
    await check('folded');
    await page.locator('[data-act=qa-unfold]').click();
    assert.equal(await page.locator('.lane.folded').count(),0);
    await page.locator('#query').fill('не существующая карточка');
    assert.deepEqual(await labels(),taskLabels);
    assert.equal(await page.locator('.lane-empty').count(),taskLabels.length);
    await page.locator('#group-by').selectOption('readiness');
    const readinessLabels=await labels();
    assert.equal(readinessLabels.length,6);
    await changeRelease(22);
    assert.deepEqual(await labels(),readinessLabels);
    await page.locator('#group-by').selectOption('status');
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
    await page.locator('.ticket[data-issue="pf-task-46"]').waitFor();
    const bugLabels=await labels();
    assert.ok(!(await page.locator('.ticket[data-issue="pf-task-46"] .ticket-foot').innerText()).includes('В работе'));
    assert.deepEqual(bugLabels,['Очередь','В работе','На паузе','На ревью','Выполненная','Завершенная']);
    await checkBoardFit(6);
    await changeRelease(21);
    assert.deepEqual(await labels(),bugLabels);
    await page.locator('.m-open').click();
    assert.equal(await page.locator('.lane-empty').count(),bugLabels.length);
    await changeRelease(22);
    await page.locator('.ticket[data-issue="pf-task-46"] a').click();
    await page.locator('#focus-check').waitFor();
    assert.equal(await page.locator('#focus-check a').getAttribute('href'),'https://example.planfix.ru/task/46');
    await page.locator('.go-back').click();
    await page.locator('.segmented a[href="#bugs/22"]').click();
    await page.locator('[data-lane="Major"]').waitFor();
    const severityLabels=await labels();
    assert.ok(!(await page.locator('[data-lane="Major"] .ticket-foot').first().innerText()).includes('Major'));
    await changeRelease(21);
    assert.deepEqual(await labels(),severityLabels);
    assert.equal(await page.locator('.lane-empty').count(),severityLabels.length);
    await changeRelease(22);
    await page.locator('#group-by').selectOption('parent');
    assert.ok((await page.locator('.ticket .ticket-foot').first().innerText()).includes('Major'));
    assert.equal(await page.locator('.lane').count(),3);
    assert.equal(await page.locator('.lane-empty').count(),2);
    await page.locator('#group-by').selectOption('severity');
    await page.locator('.ticket[data-issue="1-1"] a').click();
    await page.locator('#focus-issue[open]').waitFor();
    assert.equal(await page.locator('.test-result a').getAttribute('href'),'/reports/100001/v1/r1');
    await check('task');
    data.me.user=sample;
    await visit('/#releases/22','.ticket');
    assert.equal(await page.locator('.ticket button, [data-act=qa-sync], [data-act=upload]').count(),0);
    await planButton.click();
    await page.locator('.md-case').waitFor();
    assert.equal(await page.locator('[data-md=edit],[data-md=start],[data-md=save]').count(),0);
    assert.equal(await page.locator('[data-md=copy],[data-md=download]').count(),2);
    await page.keyboard.press('Escape');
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
