// Offline Chromium regression test. No account, Planfix or running server required.
// Run with Playwright on NODE_PATH: node tests/clipboard.cjs
const assert=require('node:assert/strict');
const path=require('node:path');
const {chromium}=require('playwright');

async function checkQaKit(page,root){
  // Use real task rendering and the system clipboard, with only synthetic snapshots.
  const task={id:'901',name:'Поиск',status:'В ретест',readiness:'pending',updated:1,total:1,completed:0,
    issues:[{key:'1-1',title:'Unrelated QA issue',environment:'Инбокс, экран шириной 375 px.',
      steps:'1) Открыть DevTools и включить эмуляцию мобильного устройства.\n2) Установить viewport 390x844, DPR 2.\n3) При ширине окна 375 CSS px открыть уведомление.\n4) Изменить масштаб карты на 150%.',
      expected:'Ширина кнопки 44 px.',actual:'Высота строки 52 px.',
      media:[{url:'/api/media/a.png',label:'Подпись вложения QA',mime:'image/png'}]}],checks:[],checklist:[{id:44,name:'Тест',status:'На тест',done:false}],
    planfixIssues:[
      {key:'pf-task-45',title:'Bug: Пробел',status:'На тест',description:'Текст <script> в поле\nСтрока два'},
      {key:'pf-task-46',title:'Bug: <img src=x> Выдача',status:' В  РЕТЕСТ '},
      {key:'pf-task-45',title:'Duplicate',status:'На тест'},
      {key:'pf-task-47',title:'Closed',status:'В ретест',done:true,
        description:'Шаги воспроизведения\n1. Задать экран 375×812 px, масштаб 100%. Загрузить Инбокс.\n2. Установить ширину окна 390 px.\n3. Установить масштаб браузера 100%.\n4. Повернуть телефон.\n5. На экране 20 карточек. При ширине 375 px открыть первую.'},
      {key:'pf-item-45',title:'Checklist item',status:'На тест'},
      ...['На ревью','В работе','Очередь','Выполненная','Завершенная','На ретест','На тестировании'].map(
        (status,i)=>({key:'pf-task-'+(50+i),title:'Excluded '+i,status}))
    ]};
  const release={id:80,tag:'v0.1.0',status:'В работе',tasks:[task]};
  await page.route(/\/bug-media\/\d+\?check=1$/,r=>{
    const bug=new URL(r.request().url()).pathname.split('/').pop();
    return r.fulfill({json:{bug,available:bug==='719'}})
  });
  const methods=[];
  await page.route('**/api/me',r=>r.fulfill({json:{user:{id:1,name:'QA',role:'tester'},connected:true,releases:[release]}}));
  await page.route('**/api/board/80/901',r=>{methods.push(r.request().method());return r.fulfill({json:release})});
  let calls=0,denied=false;
  const materials={ref:'ab'.repeat(16),rid:80,task:'901',tag:release.tag,expires:Math.floor(Date.now()/1000)+86400};
  await page.route('**/api/board/80/901/test-context',r=>{
    calls++;
    assert.equal(r.request().headers()['x-qa'],'1');
    return denied?r.fulfill({status:502,json:{error:'Недоступно'}}):r.fulfill({json:{
      id:'901',title:'Поиск',description:'Основная постановка\n<img src=x>\n[ПК] Навести курсор\n[Android] Жест назад\n[iOS] Свайп вправо\nСкриншот 29. Android 16, 375 px. Контрольный пример с равными полями.',materials,images:[{id:'IMG-01',name:'Кадр',mime:'image/png',size:50},{id:'IMG-02',name:'Android.png',mime:'image/png',size:60},{id:'IMG-03',name:'iOS.png',mime:'image/png',size:65}],warnings:[]}})
  });
  await page.goto(root+'/#releases/80/901?from=taskbook');
  const copy=page.locator('.kit-copy'),preview=page.locator('.kit-preview textarea');
  const clipboard=()=>page.evaluate(async()=> (await navigator.clipboard.readText()).replace(/\r/g,''));
  await page.locator('.kit-generate').click();
  await page.locator('.kit-preview summary').click();
  assert.equal(await page.locator('.kit-dialog img').count(),0);
  const boxes=page.locator('.kit-items input'),context=page.locator('.kit-include input'),env=page.locator('#kit-env');
  assert.equal(await boxes.count(),12);
  assert.equal(await page.locator('.kit-items :checked').count(),2);
  assert(!await context.isChecked());
  assert.equal(calls,0);
  const text=await preview.inputValue();
  for(const value of ['№901','v0.1.0','№45 · На тест','№46 · В ретест','> Текст <script> в поле\n> Строка два',
                       'Описание отсутствует','вердикт'])assert(text.includes(value),value);
  assert(!/Поиск|Unrelated|Excluded|Closed|Duplicate|Checklist item/.test(text));
  const backend=page.locator('#kit-backend'),branch=page.locator('#kit-branch'),backBranch=page.locator('#kit-backend-branch');
  const options=['stage','canary','develop','Свой вариант'];
  for(const select of [env,backend])assert.deepEqual(await select.locator('option').allTextContents(),options);
  assert.equal(await env.inputValue(),'stage');
  assert(text.includes('Целевое окружение — stage.'));
  assert(!await branch.isVisible()&&!await backend.isVisible()&&!await backBranch.isVisible());
  for(const width of [320,390,768,1280]){
    await page.setViewportSize({width,height:810});
    assert(await page.locator('.kit-dialog').evaluate(el=>el.scrollWidth<=el.clientWidth+1&&el.scrollHeight<=el.clientHeight+1),'overflow '+width)
  }
  await copy.click();
  await page.getByText('Запрос скопирован.').waitFor();
  assert.equal(await clipboard(),text);
  await page.locator('.kit-all').click();
  assert.equal(await page.locator('.kit-items :checked').count(),12);
  const allBugs=await preview.inputValue();
  for(const s of ['Пункт №45','Closed','Excluded 0','Unrelated QA issue','Баги, выбранные вручную'])assert(allBugs.includes(s),s);
  // Browser-only setup may arrive untagged from either Planfix or a local QA report.
  const platforms=page.locator('#kit-device'),plain=page.locator('#kit-plain');
  assert(allBugs.includes('Подпись вложения QA'));
  await plain.check();
  assert(!/Медиа|Подпись вложения QA|bug-qa-/.test(await preview.inputValue()));
  await plain.uncheck();
  for(const value of ['android','ios']){
    await platforms.selectOption(value);
    for(const usePlain of [false,true]){
      await plain.setChecked(usePlain);
      const mobile=await preview.inputValue();
      for(const action of ['1. Загрузить Инбокс.','2. Повернуть телефон.','3. На экране 20 карточек. Открыть первую.','1) Открыть уведомление.',
                            '2) Изменить масштаб карты на 150%.','Ширина кнопки 44 px.','Высота строки 52 px.'])
        assert(mobile.includes(action),value+' missing '+action);
      assert(!/экран шириной|ширин[ау] окна|375|390|812|844|viewport|масштаб браузера|100%|DPR|DevTools|эмуляци/i.test(mobile),mobile);
    }
    await plain.uncheck()
  }
  await platforms.selectOption('pc');
  assert((await preview.inputValue()).includes('Задать экран 375×812 px, масштаб 100%.'));
  await platforms.selectOption('all');
  assert((await preview.inputValue()).includes('только на ПК'));
  assert.equal(await preview.inputValue(),allBugs);
  await page.locator('.kit-all').click();
  assert(await copy.isDisabled());
  await boxes.nth(1).check();
  assert(!(await preview.inputValue()).includes('№45'));
  await env.selectOption('canary');
  await context.check();
  await page.locator('.kit-context').filter({hasText:'Изображений — 3'}).waitFor();
  const device=page.locator('#kit-device');
  assert.deepEqual(await device.locator('option').allTextContents(),['Все устройства','Браузер ПК','Мобильное приложение Android','Мобильное приложение iOS']);
  for(const [key,yes,no] of [
    ['pc',['Навести курсор','Браузер ПК'],['Жест назад','Свайп вправо','IMG-02','IMG-03']],
    ['android',['Жест назад','IMG-02'],['Свайп вправо','Навести курсор','IMG-03']],
    ['ios',['Свайп вправо','IMG-03'],['Жест назад','Навести курсор','IMG-02']],
    ['all',['Навести курсор','Жест назад','Свайп вправо','IMG-02','IMG-03'],[]]]){
    await device.selectOption(key);
    const draft=await preview.inputValue();
    for(const s of [...yes,'IMG-01'])assert(draft.includes(s),key+' missing '+s);
    for(const s of no)assert(!draft.includes(s),key+' unexpected '+s)
  }
  assert.equal(calls,1);
  assert(!(await preview.inputValue()).includes('iVBOR'));
  await copy.click();
  await page.getByText('Запрос скопирован.').waitFor();
  const full=await clipboard();
  for(const value of ['canary','## Контекст основной задачи №901','> Поиск','> Основная постановка\n> <img src=x>','QA-Hub-Materials: '+materials.ref,'> IMG-01 · Кадр · PNG · 50 Б','№46'])assert(full.includes(value),value);
  assert.equal(full,await preview.inputValue());
  assert(!/№45|base64|data:image|https?:|\/api\//.test(full));
  await context.uncheck();
  await env.selectOption('custom');
  assert(await copy.isDisabled());
  assert(await branch.isVisible()&&await backend.isVisible()&&!await backBranch.isVisible());
  await branch.fill('   ');
  assert(await copy.isDisabled());
  await branch.fill('feature/inbox-123');
  assert((await preview.inputValue()).includes('Фронтенд — ветка «feature/inbox-123». Бэкенд — окружение stage.'));
  for(const target of ['canary','develop','stage']){
    await backend.selectOption(target);
    assert((await preview.inputValue()).includes('Бэкенд — окружение '+target+'.'));
    assert(!await backBranch.isVisible())
  }
  await backend.selectOption('custom');
  assert(await backBranch.isVisible()&&await copy.isDisabled());
  await backBranch.fill('  ');
  assert(await copy.isDisabled());
  await backBranch.fill(' fix/api-42 ');
  const pair=await preview.inputValue();
  assert(pair.includes('Фронтенд — ветка «feature/inbox-123». Бэкенд — ветка «fix/api-42».'));
  for(const [width,height] of [[320,568],[390,844],[600,340],[768,750],[1366,768]]){
    await page.setViewportSize({width,height});
    assert(await page.locator('.kit-dialog').evaluate(box=>{
      const body=box.querySelector('.kit-body'),cta=box.querySelector('.kit-copy').getBoundingClientRect();
      return box.scrollWidth<=box.clientWidth+1&&body.scrollWidth<=body.clientWidth+1&&
             cta.bottom<=innerHeight&&cta.top>=0
    }),'custom branch overflow '+width)
  }
  await copy.click();
  await page.getByText('Запрос скопирован.').waitFor();
  assert.equal(await clipboard(),pair);
  await backend.selectOption('canary');
  assert(!await backBranch.isVisible());
  assert(!(await preview.inputValue()).includes('fix/api-42'));
  await env.selectOption('develop');
  assert(!await backend.isVisible()&&!await branch.isVisible()&&!await backBranch.isVisible());
  assert((await preview.inputValue()).includes('Целевое окружение — develop.'));
  assert(!/feature\/inbox|fix\/api|Бэкенд|canary/.test(await preview.inputValue()));
  await env.selectOption('custom');
  await backend.selectOption('stage');
  await branch.fill('qa-123');
  await copy.click();
  await page.getByText('Запрос скопирован.').waitFor();
  const one=await clipboard();
  assert.equal(one,await preview.inputValue());
  assert(one.includes('qa-123')&&!/base64|Основная постановка|canary|QA-Hub-Materials|IMG-01/.test(one));
  await page.keyboard.press('Escape');
  await page.locator('.kit-generate').click();
  assert(!await context.isChecked());
  assert.equal(await env.inputValue(),'stage');
  assert.equal(await branch.inputValue(),'');
  assert.equal(await backBranch.inputValue(),'');
  denied=true;
  await context.check();
  await page.locator('.kit-context').filter({hasText:'Недоступно'}).waitFor();
  assert(await copy.isDisabled());
  await context.uncheck();
  task.planfixIssues=task.planfixIssues.slice(5);
  await copy.click();
  await page.locator('#toast').filter({hasText:'Данные задачи изменились'}).waitFor();
  assert(await page.locator('.kit-generate').isEnabled());
  await page.locator('.kit-generate').click();
  assert.equal(await page.locator('.kit-items :checked').count(),0);
  assert(await copy.isDisabled());
  await boxes.first().check();
  assert(!await copy.isDisabled());
  await page.keyboard.press('Escape');
  assert.equal(await clipboard(),one);
  assert(methods.length>=5&&methods.every(m=>m==='GET'));
  task.issues=[];task.planfixIssues=[];task.checklist=[];
  await page.reload();
  await page.locator('.kit-generate').click();
  assert.equal(await boxes.count(),0);assert(await copy.isDisabled());
  await page.keyboard.press('Escape');
  release.requestStamp='example';
  task.planfixIssues=Array.from({length:20},(_,i)=>({key:'pf-task-'+(700+i),
    title:'Bug: Уведомление '+i+' '+(i===6?'test'.repeat(120):'для выбранной задачи'),
    status:i%3?'На тест':'В ретест',description:'Шаг '+i}));
  // Planfix can retain the captions in plain text even when no files are available.
  task.planfixIssues.at(-1).description=[
    '1. Открыть меню видео.','2. Сделать скриншот.',
    'Видео 3. Меню и выбор касанием на 414 px · смотреть с 0:02 · 126537-03.mp4',
    'Скриншот 28. Android 14, 412 px. В строке с префиксом слева заметно больше места.',
    'Медиа','Подпись кадра без номера','Фактический результат','Видео не воспроизводится.',
    '**Медиа**:','![Скриншот 12. Кадр](image.png)','Ретесты','Проверить ещё раз.',
    'Видео 3.5 МБ не прикрепляется.','- [Android] **Видео №4:** Касание',
    '![Кадр](image.png)'
  ].join('\n');
  let registered;
  await page.route('**/api/board/80/901/test-request',r=>{
    assert.equal(r.request().method(),'POST');
    registered=r.request().postDataJSON();return r.fulfill({json:{changed:false}})
  });
  await page.reload();
  await page.locator('.kit-generate').click();
  assert.equal(await page.locator('.kit-items :checked').count(),20);
  for(const [width,height] of [[1366,768],[390,844],[320,568],[667,375]]){
    await page.setViewportSize({width,height});
    assert(await page.locator('.kit-items').evaluate(list=>list.scrollHeight>list.clientHeight&&
      list.clientHeight<=302&&list.scrollWidth<=list.clientWidth+1));
    assert(await copy.evaluate(el=>el.getBoundingClientRect().bottom<=innerHeight))
  }
  await page.locator('.kit-all').click();assert(await copy.isDisabled());
  await boxes.last().check();await device.selectOption('android');await copy.click();
  await page.getByText('Запрос скопирован.').waitFor();
  assert.deepEqual(registered,{bugs:['719'],context:false,stamp:'example',device:'android'});
  const last=await clipboard();
  assert(last.includes('№719')&&!last.includes('№718'));
  // A standalone export must keep the last registered QA Kit selection intact.
  let mediaCalls=0,archive;
  const imageUrl='/api/media/a.png';
  await page.route('**/api/board/80/901/bug-media/719',r=>{
    mediaCalls++;
    return r.fulfill({json:{bug:'719',files:[{url:imageUrl,label:'Экран Android',mime:'image/png'}],warnings:[]}})
  });
  await page.route('**/api/media/archive',r=>{
    archive=r.request().postDataJSON();
    return r.fulfill({contentType:'application/zip',body:Buffer.from('PK')})
  });
  denied=false;
  const standalone=page.locator('#kit-plain'),save=page.locator('.kit-download');
  await standalone.check();
  await context.check();
  await page.locator('.kit-context').filter({hasText:'Изображений — 2'}).waitFor();
  assert.equal(mediaCalls,0);
  assert(await save.isEnabled());
  for(const [width,height] of [[1366,768],[390,844],[320,568],[667,375]]){
    await page.setViewportSize({width,height});
    assert(await page.locator('.kit-dialog').evaluate(box=>box.scrollWidth<=box.clientWidth+1&&
      box.querySelector('.kit-body').scrollWidth<=box.querySelector('.kit-body').clientWidth+1&&
      box.querySelector('.kit-download').getBoundingClientRect().bottom<=innerHeight),'MD '+width);
  }
  await page.setViewportSize({width:320,height:568});
  await page.locator('.kit-choice').last().scrollIntoViewIfNeeded();
  await page.locator('.kit-choice [data-media="719"]').waitFor();
  assert.equal(await page.locator('.kit-choice [data-media]:visible').count(),1);
  assert.equal(await page.evaluate(()=>issueBody({title:'Без файла',media:[]}).includes('issue-assets')),false);
  for(const platform of ['all','pc','ios','android']){
    await device.selectOption(platform);
    const md=await preview.inputValue();
    for(const kept of ['1. Открыть меню видео.','2. Сделать скриншот.','Видео не воспроизводится.','Ретесты','Проверить ещё раз.','Видео 3.5 МБ не прикрепляется.'])
      assert(md.includes(kept),platform+' missing '+kept);
    assert.doesNotMatch(md,/медиа|вложения|Видео 3\. |Видео №4|Скриншот \d|смотреть с|Меню и выбор|с префиксом|Контрольный пример|Подпись кадра|\.mp4|\.png/i);
  }
  const beforeGallery=await preview.inputValue();
  await page.locator('.kit-choice [data-media="719"]').click();
  const gallery=page.locator('.media-dialog');
  await gallery.locator('figure').waitFor();
  assert.equal(mediaCalls,1);
  assert(await gallery.evaluate(box=>box.scrollWidth<=box.clientWidth+1&&
    box.querySelector('.media-body').scrollWidth<=box.querySelector('.media-body').clientWidth+1));
  await gallery.locator('figure button').click();
  await gallery.getByText(/Изображение скопировано/).waitFor();
  const zip=page.waitForEvent('download');
  await gallery.locator('.media-archive').click();
  assert.equal((await zip).suggestedFilename(),'bug-719.zip');
  assert.deepEqual(archive,{prefix:'bug-719',files:[imageUrl]});
  const single=page.waitForEvent('download');
  await gallery.locator('a[download]').click();
  assert.equal((await single).suggestedFilename(),'bug-719-01.png');
  await gallery.locator('.kit-close').click();
  await gallery.waitFor({state:'detached'});
  assert(await boxes.last().isChecked());
  const draft=await preview.inputValue();
  assert.equal(draft,beforeGallery);
  for(const name of ['# Проверка багов','№719','Жест назад','## Результат проверки'])assert(draft.includes(name),name);
  assert(!/QA Kit|Codex|QA-Hub-Materials|\/api\/|IMG-0|task-901-03|Свайп вправо|<img|№718/.test(draft));
  registered=null;
  const file=page.waitForEvent('download');
  await save.click();
  const md=await file;
  assert.equal(md.suggestedFilename(),'test-901-android.md');
  assert.equal(require('node:fs').readFileSync(await md.path(),'utf8'),draft);
  await copy.click();
  await page.getByText('Запрос скопирован.').waitFor();
  assert.equal(await clipboard(),draft);
  assert.equal(registered,null);
  await standalone.uncheck();
  const restored=await preview.inputValue();
  for(const kept of ['QA-Hub-Materials: '+materials.ref,'Видео 3.','Скриншот 28.','Скриншот 29.','Подпись кадра без номера'])
    assert(restored.includes(kept),kept);
  assert(!await save.isVisible());
  console.log('Standalone MD OK. Private context, media, clipboard and downloads.');
  console.log('QA Kit OK. Exact bug statuses, descriptions, selection, duplicate and stale snapshot handling.')
}

async function run(){
  const browser=await chromium.launch({headless:true,channel:process.env.QA_BROWSER||'chrome'});
  try{
    const context=await browser.newContext({permissions:['clipboard-read','clipboard-write']});
    context.setDefaultTimeout(5000);
    const page=await context.newPage(),editor=await context.newPage();
    const root='http://127.0.0.1';
    const errors=[];
    page.on('pageerror',e=>errors.push(e.message));
    const sample=await page.evaluate(()=>{
      const canvas=document.createElement('canvas');
      canvas.width=375;canvas.height=812;
      const g=canvas.getContext('2d');
      g.fillStyle='#1677bb';g.fillRect(0,0,375,812);
      return canvas.toDataURL().split(',')[1]
    });
    let unavailable=false;
    await context.route('**/*',route=>{
      const {origin,pathname}=new URL(route.request().url());
      if(origin==='http://localhost'&&pathname==='/')return route.fulfill({
        contentType:'text/html',body:'<main contenteditable="true"></main>'
      });
      if(origin!==root)return route.abort();
      if(pathname==='/api/me')return route.fulfill({status:401,json:{}});
      if(pathname==='/api/media/a.png'&&unavailable)return route.fulfill({status:404,json:{}});
      if(/^\/api\/media\/[ab]\.png$/.test(pathname))return route.fulfill({
        contentType:'image/png',body:Buffer.from(sample,'base64')
      });
      if(!/^\/([a-z]+\.(js|css|svg))?$/.test(pathname))return route.abort();
      return route.fulfill({path:path.join(__dirname,'..','web',pathname==='/'?'index.html':pathname.slice(1))})
    });
    await editor.goto('http://localhost/');
    await page.bringToFront();
    await page.goto(root);
    await page.waitForSelector('#login');
    await page.evaluate(()=>{
      document.querySelector('#app').innerHTML=reportView([{
        title:'Проверка (фронт)',environment:'Браузер',steps:'Открыть\nПроверить',
        expected:'Видно <одну> карточку',actual:'Две карточки',media:[
          {label:'Первый <кадр>',mime:'image/png',url:'/api/media/a.png'},
          {label:'Второй кадр',mime:'image/png',url:'/api/media/b.png'},
          {label:'Запись',mime:'video/webm',url:'/api/media/c.webm'}
        ]
      }])
    });
    const copy=page.locator('.copy-issue');
    const read=()=>page.evaluate(async()=>{
      const [item]=await navigator.clipboard.read();
      return {html:await (await item.getType('text/html')).text(),text:await navigator.clipboard.readText()}
    });
    await copy.click();
    await page.locator('#toast').filter({hasText:'Встроено изображений — 2'}).waitFor();
    const {html,text}=await read();
    assert.match(text.replace(/\r/g,''),/^Проверка\n\nОкружение\nБраузер\n\nШаги воспроизведения\n1\. Открыть\n2\. Проверить/);
    assert(!text.includes('base64'));
    assert(text.includes(root+'/api/media/c.webm'));
    assert.equal(html.split('data:image/png;base64,').length-1,2);
    assert(!html.includes('<кадр>'));
    await editor.bringToFront();
    await editor.click('main');
    await editor.keyboard.press('Control+v');
    await editor.waitForFunction(()=>document.images.length===2&&[...document.images].every(i=>i.naturalWidth===375));
    assert.equal(await editor.locator('strong').first().textContent(),'Проверка');
    assert.match(await editor.locator('main').innerText(),/Две карточки\n\nМедиа/);
    assert.equal(await editor.locator('main a').last().getAttribute('href'),root+'/api/media/c.webm');
    await page.bringToFront();
    await page.locator('[data-act=copy-screenshot]').first().click();
    await page.locator('#toast').filter({hasText:'Изображение скопировано'}).waitFor();
    assert.deepEqual(await page.evaluate(async()=>{
      const [item]=await navigator.clipboard.read();
      const img=await createImageBitmap(await item.getType('image/png'));
      return [img.width,img.height]
    }),[375,812]);
    unavailable=true;
    await copy.click();
    await page.locator('#toast').filter({hasText:'Только по ссылке'}).waitFor();
    const partial=await read();
    assert.equal(partial.html.split('data:image/png;base64,').length-1,1);
    assert(partial.html.includes(root+'/api/media/a.png'));
    unavailable=false;
    await page.evaluate(()=>{navigator.clipboard.write=()=>Promise.reject(Error('No permission'))});
    await copy.click();
    await page.waitForSelector('#dialog textarea');
    await page.keyboard.press('Control+c');
    assert.equal((await read()).html.split('data:image/png;base64,').length-1,2);
    await checkQaKit(page,root);
    assert.deepEqual(errors,[]);
    console.log('OK. Two embedded images, HTML and plain text, paste, PNG, missing file and manual Ctrl+C.')
  }finally{await browser.close()}
}
run().catch(e=>{console.error(e);process.exitCode=1});
