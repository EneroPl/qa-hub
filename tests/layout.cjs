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
      'report-history/100001':[report]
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
      if(!['attachments.js','task.js','testrequest.js','ui.js','ui.css','board.js','board.css','quality.js','quality.css','taskbook.js','taskbook.css','markdown.js','markdown.css','brand.svg',''].includes(file) && !file.startsWith('reports/')) return route.abort();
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
          for(const el of document.querySelectorAll('header,nav,nav a,.columns,.stack,.box,.profile,.userline,.panel,.btn,.trail,dialog,.history,.quality-view,.q-events,.q-event,.q-metrics,.q-day,.quality-links,.release-summary,.summary-qa,.menu,.account')) {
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
    // A late team response must not replace the page the admin has just selected.
    data.inbox=[];
    await visit('/#releases','.empty');
    let resume,waitStarted;
    const blocked=new Promise(resolve=>resume=resolve);
    const started=new Promise(resolve=>waitStarted=resolve);
    await page.route('**/api/users',async route=>{
      waitStarted();
      await blocked;
      await route.fulfill({json:data.users})
    },{times:1});
    await page.locator('nav a[href="/#settings"]').click();
    await started;
    await page.locator('nav a[href="/#inbox"]').click();
    await page.locator('.inbox-list').waitFor();
    const finished=page.waitForResponse(origin+'/api/users');
    resume();
    await (await finished).finished();
    await page.evaluate(()=>new Promise(resolve=>requestAnimationFrame(()=>requestAnimationFrame(()=>resolve()))));
    assert.equal(await page.locator('nav a[aria-current]').getAttribute('href'),'/#inbox');
    await visit('/#settings','.profile');
    await check('settings');
    for(const setup of [true,false]){
      data.me.setup=setup;
      await page.reload();
      await page.locator('[data-act=profile]').click();
      assert.equal(await page.locator('.menu [data-act=password],.menu a[href="/#inbox"]').count(),0);
      assert.equal(await page.locator('.menu a[href="/#settings"]').count(),1);
      assert.equal(await page.locator('#settings-profile [data-act=password]').innerText(),setup?'Задать пароль':'Сменить пароль');
      await page.locator('[data-act=profile]').click()
    }
    assert(!await page.locator('.people').isVisible()&&!await page.locator('.planfix').isVisible());
    await page.locator('#prefs [name=name]').fill('Временное имя');
    await page.locator('button[data-section=connections]').click();
    assert(await page.locator('[data-act=codex-key]').isVisible());
    await check('connections',[320,360,600,768,1366]);
    await page.locator('button[data-section=profile]').click();
    assert.equal(await page.locator('#prefs [name=name]').inputValue(),'Временное имя');
    const switches=page.locator('#prefs [role=switch]');
    assert.equal(await switches.count(),2);
    assert(await switches.nth(1).isDisabled());
    await switches.first().click();
    assert(await switches.first().isChecked());
    await switches.first().press('Space');
    assert(!await switches.first().isChecked());
    assert(await page.locator('.settings-page').evaluate(e=>Math.abs((e.getBoundingClientRect().left+e.getBoundingClientRect().right)/2-document.documentElement.clientWidth/2)<2));
    data.users=[owner,longest,sample];
    data.invitations=[{...sample,expires:1797570000}];
    await page.reload();
    await page.locator('button[data-section=team]').click();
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
    data.taskbook={tasks:[],events:[],more:false,unread:0,stale:[]};
    await visit('/','.book-welcome');
    assert.equal(await page.locator('nav a[aria-current]').innerText(),'Дашборд');
    await visit('/#releases','.empty');
    assert.deepEqual(await page.locator('nav a').allTextContents(),['Дашборд','Релизы','На разборе','Настройки']);
    data.inbox=[{id:9,title:'Проверка корзины',author:sample.name,created:1797426540}];
    data['inbox/9']={choices:[],keywords:[],text:'# QA · Проверка корзины'};
    data.me.inboxCount=1;
    await page.locator('nav a[href="/#inbox"]').click();
    await page.locator('.inbox-link').waitFor();
    assert.equal(await page.locator('nav [aria-current] .inbox-badge').innerText(),'1');
    await check('inbox',[320,360,768,1366]);
    await page.locator('.inbox-link').click();
    await page.locator('.inbox-detail').waitFor();
    assert.equal(await page.locator('nav [aria-current]').getAttribute('href'),'/#inbox');
    await check('inbox-item',[320,360,768,1366]);
    data.inbox=[];
    data.me.inboxCount=0;
    await page.locator('.go-back').click();
    await page.locator('.inbox-list .empty').waitFor();
    assert.equal(await page.locator('nav .inbox-badge').count(),0);
    data.me.user={...sample,role:'tester'};
    data.me.connected=true;
    data.taskbook={tasks:[],events:[],more:false,unread:0,stale:[]};
    await visit('/#taskbook','.book-welcome');
    await check('book-empty');
    data.me.unread=3;
    data.taskbook.unread=3;
    data.taskbook.tasks=[
      ['Сортировка документов по дате','Очередь','Очередь'],
      ['Фильтр по участникам встречи','В работе','В ретест',2],
      ['Перенос события на другой день','В работе','В работе'],
      ['Повторные встречи в календаре','Выполненная'],
      ['История правок документа','Выполненная','Выполненная'],
      ['Карточка участника проекта','На ревью'],
      ['Выбор часового пояса для встречи','В работе','Очередь'],
    ].map(([name,status,test,openBugs],i)=>({name,status,qaStatus:['Ожидание','На ретест','Тестирую','На тест','Ожидание','Ожидание','Ожидание'][i],development:[{id:250+i,status}],id:String(100001+i),tests:test?[test]:[],release:22,tag:'v3.34.0',openBugs}));
    data.taskbook.events=[
      {id:3,task:'100001',release:22,kind:'added',added:true,created:Date.now()/1000,reason:'Вам назначена тестовая подзадача в Planfix.'},
      {id:2,task:'100002',release:22,kind:'retest',added:true,created:Date.now()/1000,reason:'Тестовая подзадача №123456 · В ретест'},
      {id:1,task:'100004',release:22,kind:'first',created:Date.now()/1000-600,reason:'Разработка выполнена, тестовой подзадачи ещё нет'}
    ];
    await page.reload();
    await page.locator('.notice').first().waitFor();
    assert.deepEqual(await page.locator('.notice-heading span').allTextContents(),['Новая задача','Новая задача','На ретест','Первичный тест']);
    assert.equal(await page.locator('.notice a').first().getAttribute('href'),'#releases/22/100001?from=taskbook');
    assert.equal(await page.locator('.notice-flag').count(),3);
    assert.equal(await page.locator('[data-act=book-refresh]').count(),1);
    const switcher=page.getByRole('switch',{name:'Только непрочитанные'});
    await switcher.click();
    await page.locator('[role=switch][aria-checked=false]').waitFor();
    await switcher.click();
    await page.locator('[role=switch][aria-checked=true]').waitFor();
    await check('book');
    await page.locator('[data-act=book-collapse]').click();
    await check('book-folded',[1024,1366]);
    await page.locator('[data-act=book-collapse]').click();
    await page.setViewportSize({width:360,height:800});
    await page.locator('[data-view=news]').click();
    await check('book-news',[320,360,480,768]);
    await page.locator('[data-view=tasks]').click();
    await page.setViewportSize({width:1366,height:800});
    assert.equal(await page.locator('.taskbook .ticket').count(),7);
    assert.deepEqual(await page.locator('.taskbook .lane-label').allTextContents(),['На тест','На ретест','Тестирую','Ожидание','Проверено']);
    assert.equal(await page.locator('[data-lane="На ретест"] .ticket[data-task="100002"]').count(),1);
    assert.equal(await page.locator('.taskbook .ticket a[draggable="false"]').count(),7);
    assert.equal(await page.locator('.lane.folded').count(),0);
    await page.locator('[data-act=qa-fold-empty]').click();
    assert.equal(await page.locator('.lane.folded').count(),1);
    await page.locator('[data-act=qa-unfold]').click();
    await page.locator('.qa-find select').selectOption('В ретест');
    assert.equal(await page.locator('.taskbook .ticket').count(),1);
    await page.locator('.qa-find input').fill('Нет совпадений');
    assert(await page.locator('.book-none').isVisible());
    await page.locator('.qa-find button').click();
    assert.equal(await page.locator('.taskbook .ticket').count(),7);
    data.me.releases=[{id:22,tag:'v3.34.0'}];
    data['board/22/100002']={...data.me.releases[0],status:'В работе',tasks:[{
      ...data.taskbook.tasks[1],issues:[],checks:[],updated:1,checklist:[],readiness:'pending',
      planfixIssues:[{key:'pf-task-100401',code:'№100401',title:'Bug: Поиск',description:'Только для выбранной задачи',status:'В ретест'},
        {key:'pf-task-100402',code:'№100402',title:'Bug: Порядок',status:'В работе'}]}]};
    await page.locator('.ticket[data-task="100002"] a').click();
    await page.locator('.book-list a[aria-current]').waitFor();
    assert.equal(await page.locator('.book-bugs details').count(),2);
    assert.equal(await page.locator('.book-list a').count(),7);
    await page.locator('.book-side select').selectOption('В ретест');
    assert.equal(await page.locator('.book-list a').count(),1);
    await check('book-focus',[320,390,768,1024,1366,1920]);
    await page.locator('.go-back').click();
    await page.locator('.taskbook .ticket').first().waitFor();
    assert.equal(await page.locator('.taskbook .ticket').count(),1);
    await page.locator('.qa-find button').click();
    data.me.unread=0;
    await visit('/reports/100001','.viewer');
    await check('viewer');
    await page.locator('[data-act=history]').click();
    await check('history',[320,360,600,768,1366]);
    assert.equal(await page.locator('.history a.name').getAttribute('href'),'/reports/100001/v1/r1');
    await page.keyboard.press('Escape');
    data.me.user=owner;
    data.me.releases=[{id:22,tag:'v3.34.0',synced:Date.now()/1000},{id:21,tag:'v3.33.0',synced:Date.now()/1000}];
    data.me.connected=true;
    data.me.planfix='https://example.planfix.ru';
    Object.assign(data.me.releases[0],{status:'В работе',automatic:true});
    Object.assign(data.me.releases[1],{status:'Архив',automatic:false});
    await visit('/#settings','.profile');
    await page.locator('button[data-section=connections]').click();
    await check('integrations',[320,360,600,768,1366]);
    assert.equal(await page.locator('#settings-connections .schedule,#settings-connections a[href*="releases"],#settings-connections [data-act=qa-connect],.settings-page a[href="/#inbox"]').count(),0);
    assert(!/v3\.3[34]\.0/.test(await page.locator('#settings-connections').innerText()));
    const bug={key:'1-1',title:'Ошибка в выборе способа доставки',code:'QA-001',severity:'Major'};
    const entry={id:'100001',name:report.title,status:'Разработка',updated:Date.now()/1000,issues:[bug],checks:[],report,readiness:'untested',total:0,completed:0,checklist:[]};
    const pfBug={key:'pf-task-46',title:'Bug: Документ',code:'№46',status:'В работе',done:false};
    const returned={...entry,id:'100003',name:'Проверка после доработки',status:'Выполненная',
      readiness:'reopened',total:3,completed:2,nested:1,nestedDone:0,report:null,issues:[],planfixIssues:[pfBug],checklist:[
        {id:44,name:'Разработка',done:true,status:'Завершенная'},
        {id:45,name:'Тестирование '+ 'Я'.repeat(80),done:true,status:'Выполненная',nested:1,nestedDone:0,
         children:[{...pfBug,id:46,name:pfBug.title,bug:true}]}]};
    const board={...data.me.releases[0],status:'В работе',automatic:true,tasks:[entry,returned,{...entry,id:'100002',name:'Я'.repeat(80),status:'Очередь разработки',readiness:'ready',total:1,completed:1,report:null,issues:[]}]};
    const stamp=1797426540;
    data['quality/22']={since:stamp-172800,observed:stamp,lastAuto:stamp,seq:6,tasks:18,
      planfix:7,baseline:4,qa:2,counts:{returned:2,reopened:1,added:2},
      days:[{day:'2026-12-13',ready:5,total:16},{day:'2026-12-14',ready:7,total:18},{day:'2026-12-15',ready:12,total:18}],
      events:[{id:4,created:stamp,kind:'returned',available:true,task:'100001',name:entry.name,before:'4 из 4',after:'3 из 4'},
      {id:3,created:stamp-1200,kind:'reopened',available:true,task:'100003',title:'Баг с сохранением документа',issue:'pf-task-46',name:returned.name,before:'Выполненная',after:'В работе'}]};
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
    assert.equal(await page.locator('.source-line .schedule').innerText(),'Каждые 15 мин');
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
    await visit('/#checks/22','.lanes');
    await page.waitForURL('**/#releases/22');
    assert.ok(page.url().endsWith('#releases/22'));
    assert.equal(await page.locator('[href*="#checks"]').count(),0);
    await page.locator('.quality-links [href="#quality/22"]').click();
    await page.locator('.q-days').waitFor();
    await check('quality');
    assert.deepEqual(await page.locator('.q-metric b').allTextContents(),['18','9','2','1']);
    await page.locator('.q-metric a').first().click();
    await page.locator('.q-event').first().waitFor();
    assert.equal(await page.locator('#q-kind').inputValue(),'returned');
    await page.locator('#q-kind').selectOption('all');
    await page.locator('.q-event a').first().waitFor();
    await check('changes');
    await page.locator('.q-event a').last().click();
    await page.locator('#focus-check').waitFor();
    data.me.user=sample;
    await visit('/#checks/22/100001','.task-detail .issue-row');
    assert.ok(page.url().endsWith('#releases/22/100001'));
    assert.equal(await page.locator('[data-act=upload],[data-act=qa-sync]').count(),0);
    assert.deepEqual(writes,[],'Viewer navigation must be read-only');
    data.me.user=owner;
    await visit('/#releases','.lanes');
    await page.locator('[data-act=upload]').click();
    await check('upload',[320,360,600,768,1366]);
    await page.keyboard.press('Escape');
    await check('board');
    assert.equal(await page.locator('.ticket button:not(.ticket-bell),[draggable=true]').count(),0);
    assert.equal(await page.locator('.ticket-bell').count(),3);
    assert.equal(await page.locator('.ticket a button').count(),0);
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
    const devBell=page.locator('.ticket[data-task="100001"] .ticket-bell');
    await page.mouse.move(0,0);
    assert.equal(await devBell.evaluate(el=>getComputedStyle(el).opacity),'0');
    await devCard.hover();
    assert.equal(await devBell.evaluate(el=>getComputedStyle(el).opacity),'1');
    await drag(devBell,-260);
    assert.ok(await readLeft()>=250);
    assert.deepEqual(writes,[],'Panning from the bell must not change a subscription');
    await lanes.evaluate(el=>el.scrollLeft=0);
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
    assert.equal(await page.locator('.ticket-bell').count(),0);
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
    assert.equal(await page.locator('.ticket-bell').count(),0);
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
    const restricted=[];
    page.on('request',r=>{
      if(/\/api\/(?:taskbook|inbox|codex)/.test(r.url()))restricted.push(r.url())
    });
    await visit('/#settings','#settings-profile');
    assert.equal(await page.locator('[name=autoSubscribe],[data-act=codex-key],.people').count(),0);
    await visit('/#releases/22/100001?from=taskbook','.task-detail');
    assert.equal(await page.locator('.kit-generate,[data-act=book-follow],.book-side,[data-act=qa-review]').count(),0);
    for(const suffix of ['/','/#taskbook','/#dashboard','/#inbox','/#inbox/9','/#codex=demo']){
      await visit(suffix,'.ticket');
      await page.waitForURL(origin+'/#releases');
      assert.deepEqual(await page.locator('nav a').allTextContents(),['Релизы','Настройки']);
      assert.equal(await page.locator('.ticket button,[data-act=qa-sync],[data-act=upload],[data-act=qa-plan]').count(),0);
    }
    assert.deepEqual(restricted,[]);
    await check('observer',[320,360,768,1366]);
    data['board/22'].regression={saved:true};
    await page.reload();
    await page.locator('.release-run[data-act=qa-plan]').click();
    await page.locator('.md-case').waitFor();
    assert.equal(await page.locator('[data-md=edit],[data-md=start],[data-md=save]').count(),0);
    assert.equal(await page.locator('[data-md=copy],[data-md=download]').count(),2);
    await page.keyboard.press('Escape');
    await page.locator('.m-untested').click();
    assert.equal(await page.locator('.ticket').count(),1);
    data.me={...data.me,user:owner,releases:[],sources:[22,23],sync:{error:'Нет связи с Planfix'}};
    await page.reload();
    await page.locator('.retry').first().waitFor();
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
