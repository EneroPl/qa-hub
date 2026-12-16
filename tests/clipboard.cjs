// Offline Chromium regression test. No account, Planfix or running server required.
// Run with Playwright on NODE_PATH: node tests/clipboard.cjs
const assert=require('node:assert/strict');
const path=require('node:path');
const {chromium}=require('playwright');

async function checkQaKit(page,root){
  // Use real task rendering and the system clipboard, with only synthetic snapshots.
  const task={id:'901',name:'Поиск',status:'В ретест',readiness:'pending',updated:1,total:1,completed:0,
    issues:[{key:'1-1',title:'Unrelated QA issue'}],checks:[],checklist:[{id:44,name:'Тест',status:'На тест',done:false}],
    planfixIssues:[
      {key:'pf-task-45',title:'Bug: Пробел',status:'На тест',description:'Текст <script> в поле\nСтрока два'},
      {key:'pf-task-46',title:'Bug: <img src=x> Выдача',status:' В  РЕТЕСТ '},
      {key:'pf-task-45',title:'Duplicate',status:'На тест'},
      {key:'pf-task-47',title:'Closed',status:'В ретест',done:true},
      {key:'pf-item-45',title:'Checklist item',status:'На тест'},
      ...['На ревью','В работе','Очередь','Выполненная','Завершенная','На ретест','На тестировании'].map(
        (status,i)=>({key:'pf-task-'+(50+i),title:'Excluded '+i,status}))
    ]};
  const release={id:80,tag:'v0.1.0',status:'В работе',tasks:[task]};
  const methods=[];
  await page.route('**/api/me',r=>r.fulfill({json:{user:{id:1,name:'QA',role:'tester'},releases:[release]}}));
  await page.route('**/api/board/80/901',r=>{methods.push(r.request().method());return r.fulfill({json:release})});
  await page.goto(root+'/#releases/80/901?from=taskbook');
  const copy=page.locator('.kit-copy'),preview=page.locator('#kit-selection textarea');
  const clipboard=()=>page.evaluate(async()=> (await navigator.clipboard.readText()).replace(/\r/g,''));
  await page.locator('.kit-toggle').click();
  assert.equal(await page.locator('#kit-selection img').count(),0);
  const boxes=page.locator('#kit-selection input');
  assert.equal(await boxes.count(),2);
  const text=await preview.inputValue();
  for(const value of ['№901','v0.1.0','Поиск','№45 · На тест','№46 · В ретест','> Текст <script> в поле\n> Строка два',
                       'Описание отсутствует','вердикт'])assert(text.includes(value),value);
  assert(!/Unrelated|Excluded|Closed|Duplicate|Checklist item/.test(text));
  for(const width of [320,390,768,1280]){
    await page.setViewportSize({width,height:810});
    assert(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth+1),'overflow '+width)
  }
  await copy.click();
  await page.getByText('Задание скопировано.',{exact:false}).waitFor();
  assert.equal(await clipboard(),text);
  await boxes.first().uncheck();
  assert(!(await preview.inputValue()).includes('№45'));
  await boxes.last().uncheck();
  assert(await copy.isDisabled());
  await boxes.first().check();
  await copy.click();
  await page.getByText('Задание скопировано.',{exact:false}).waitFor();
  const one=await clipboard();
  assert.equal(one,await preview.inputValue());
  assert(!one.includes('№46'));
  task.planfixIssues=task.planfixIssues.slice(5);
  await copy.click();
  await page.locator('#toast').filter({hasText:'Данные задачи изменились'}).waitFor();
  assert(await copy.isDisabled());
  assert.equal(await clipboard(),one);
  assert(methods.length>=5&&methods.every(m=>m==='GET'));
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
