'use strict';
let bookTimer,bookData,bookOwner,bookRequest=0,bookSyncTimer,bookSync;
let bookFilter='unread',bookMobile='tasks',bookFolded=false;
let liveWS,liveOwner,liveReconnect,liveRefresh,liveKeys,liveReady=false,liveDelay=1000;
const taskLink=t=>`#releases/${t.release}/${t.id}?from=taskbook`;

function employeeLink(p){
  return `<button type="button" class="text-btn employee-link" data-act="employee" data-uid="${p.id}">
    ${icon('link')}${p.employee?'Planfix · '+esc(p.employee):'Связать с Planfix'}</button>`
}

function autoFollowField(){
  const {employee,enabled}=session.autoFollow||{};
  return `<div class="auto-follow"><label class="pref-switch">Автоподписка на задачи
    <input type="checkbox" role="switch" name="autoSubscribe" ${!employee?'disabled':''} ${enabled?'checked':''}></label>
    ${employee?`<p class="muted">Назначенные тесты из Planfix · ${esc(employee)}</p>`:
      me.role==='admin'?employeeLink(me):'<p class="muted">Попросите администратора связать профиль с Planfix.</p>'}</div>`
}

async function employeeDialog(person){
  if(!person)return;
  const nav=navigation;
  const options=await api('planfix/accounts');
  if(nav!==navigation)return;
  if(person.employee&&!options.some(o=>o.id===person.employee))options.push({id:person.employee});
  modal('Сотрудник Planfix',`<form class="stack" id="employee-link" data-uid="${person.id}" data-previous="${esc(person.employee||'')}">
    <p>${esc(person.name)} · @${esc(person.login)}</p>
    <label class="form">Исполнитель тестов<select name="employee">
      <option value="">Без привязки</option>
      ${options.map(o=>`<option value="${esc(o.id)}" ${o.id===person.employee?'selected':''}>${esc([o.name,o.id].filter(Boolean).join(' · '))}</option>`).join('')}
      <option value="custom">Ввести ID вручную</option></select></label>
    <div hidden id="employee-number"><label class="form">ID сотрудника<input disabled name="number" placeholder="user:123" maxlength="20" required></label></div>
    <p class="muted">Список составлен по тестовым подзадачам. Автоподписку каждый включает сам в профиле.${person.employee?' Смена или снятие привязки отключит её и уберёт автоматические подписки.':''}</p>
    ${msg}<button class="btn primary">Сохранить привязку</button></form>`);
  const field=$('#employee-link select');
  field.onchange=()=>{$('#employee-number').hidden=$('#employee-number input').disabled=field.value!=='custom'}
}

function ticketBell(t){
  if(!editable())return '';
  const label=t.subscribed?'Отписаться от задачи':'Подписаться на задачу';
  return `<button type="button" class="ticket-bell" data-act="book-card" aria-pressed="${!!t.subscribed}"
    title="${label}" aria-label="${label} №${t.id}" ${t.followingPending?'disabled':''}>${icon('bell')}</button>`
}

async function changeSubscription(onCard,button,nav){
  const release=board,tid=button.closest('.ticket')?.dataset.task;
  const task=onCard?release.tasks.find(t=>t.id===tid):release.tasks[0];
  const target=onCard?task:release;
  if(!target||target.followingPending)return;
  target.followingPending=true;
  try{
    const data=await api('taskbook/subscription',{release:release.id,task:task.id,subscribe:!target.subscribed});
    if(nav!==navigation||release!==board)return;
    target.subscribed=data.subscribed;
    const key=release.id+'/'+task.id;
    if(liveKeys)data.subscribed?liveKeys.add(key):liveKeys.delete(key);
    taskbookBadge(data.unread);
    if(!onCard)$('#subscription').innerHTML=subscriptionControl(release);
    toast(data.subscribed?'Задача добавлена на дашборд':'Подписка отменена')
  }finally{
    delete target.followingPending;
    if(onCard&&nav===navigation&&release===board){
      const current=$('.ticket[data-task="'+task.id+'"] .ticket-bell');
      if(current){
        const focused=current===document.activeElement,card=current.parentElement;
        current.outerHTML=ticketBell(task);
        if(focused)$('.ticket-bell',card).focus({preventScroll:true})
      }
    }
  }
}

function subscriptionControl(data){
  if(!editable())return '';
  if(data.subscriptionClosed)return `<p class="muted">${icon('archive')} ${data.automatic?'Ручные подписки приостановлены до возврата релиза в работу.':'Релиз закрыт. Подписки завершены.'}</p>`;
  return button('book-follow',data.subscribed?'Отписаться':'Подписаться',data.subscribed?'ok':'bell',
    data.subscribed?'btn following':'btn primary')
}
function taskbookBadge(n){
  session.unread=n;
  const link=$('nav a[href="/#taskbook"]');
  if(!link)return;
  let badge=$('.book-badge',link);
  if(!n){badge?.remove();return}
  if(!badge){badge=document.createElement('span');badge.className='book-badge';link.append(badge)}
  badge.textContent=n>99?'99+':String(n);
  badge.setAttribute('aria-label','Непрочитанных уведомлений — '+n)
}

async function readTaskbook(filter,keep=0){
  const path='taskbook?show='+filter;
  const data=await api(path);
  while(data.more&&data.events.length&&data.events.length<keep){
    const next=await api(path+'&before='+data.events.at(-1).id);
    data.events.push(...next.events);
    data.more=next.more;
    if(!next.events.length)break
  }
  return data
}

function stopLive(){
  clearTimeout(liveReconnect);clearTimeout(liveRefresh);
  liveOwner=null;liveKeys=null;liveReady=false;
  const ws=liveWS;liveWS=null;ws?.close()
}

function updateBells(){
  if(!liveKeys||!board||board.subscriptionClosed||!$('.dashboard,.task-detail'))return;
  const detail=$('#subscription');
  for(const task of board.tasks){
    const target=detail?board:task,active=liveKeys.has(board.id+'/'+task.id);
    if(target.followingPending||target.subscribed===active)continue;
    target.subscribed=active;
    if(detail)detail.innerHTML=subscriptionControl(board);
    else{
      const bell=$('.ticket[data-task="'+task.id+'"] .ticket-bell');
      if(bell)bell.outerHTML=ticketBell(task)
    }
  }
}

function refreshLive(){
  clearTimeout(liveRefresh);
  const nav=navigation;
  liveRefresh=setTimeout(async()=>{
    if(!me||nav!==navigation)return;
    if(document.hidden)return;
    if(dlg.open||$('.menu,.panning'))return refreshLive();
    updateBells();
    if($('.book-side')&&board?.tasks.length)return showBookSidebar(board.id,board.tasks[0].id);
    if(!$('.taskbook'))return;
    const rev=bookRequest;
    try{
      const data=await readTaskbook(bookFilter,bookData.events.length);
      if(nav===navigation&&rev===bookRequest&&JSON.stringify(data)!==JSON.stringify(bookData))renderTaskbook(data)
    }catch{
      if(me&&nav===navigation)liveRefresh=setTimeout(refreshLive,5000)
    }
  },500)
}

function startLive(){
  if(!editable()||!session.taskbookSocket||session.setup||!window.WebSocket){stopLive();return}
  if(liveOwner!==me.id)stopLive();
  if(liveWS)return;
  clearTimeout(liveReconnect);
  liveOwner=me.id;
  const ws=liveWS=new WebSocket(session.taskbookSocket);
  ws.onmessage=e=>{
    if(ws!==liveWS||!me)return;
    const data=JSON.parse(e.data);
    if(data.uid!==me.id){stopLive();route();return}
    liveDelay=1000;liveReady=true;
    const keys=new Set(data.keys);
    if(liveKeys){
      const added=data.keys.filter(k=>!liveKeys.has(k)),removed=[...liveKeys].filter(k=>!keys.has(k));
      const list=arr=>arr.length===1?'№'+arr[0].split('/')[1]:arr.length;
      const notice=[added.length&&'Добавлено на дашборд · '+list(added),removed.length&&'Убрано с дашборда · '+list(removed)].filter(Boolean);
      if(notice.length&&!dlg.open)toast(notice.join(' / '))
    }
    liveKeys=keys;
    taskbookBadge(data.unread);
    refreshLive()
  };
  ws.onclose=e=>{
    if(ws!==liveWS)return;
    liveWS=null;liveReady=false;
    if(!me)return;
    if(e.code===4001){stopLive();route();return}
    liveReconnect=setTimeout(startLive,liveDelay);
    liveDelay=Math.min(liveDelay*2,30000)
  }
}
window.addEventListener('pagehide',stopLive);
document.addEventListener('visibilitychange',()=>{if(!document.hidden&&liveReady)refreshLive()});

function watchTaskbook(){
  clearTimeout(bookTimer);
  if(!editable())return;
  const nav=navigation;
  bookTimer=setTimeout(async()=>{
    if(!me||nav!==navigation)return;
    try{
      if(!liveReady&&!document.hidden&&!dlg.open&&!$('.menu,.panning')){
        const page=$('.taskbook'),rev=bookRequest;
        if(page){
          const data=await readTaskbook(bookFilter,bookData.events.length);
          if(nav===navigation&&rev===bookRequest&&JSON.stringify(data)!==JSON.stringify(bookData))renderTaskbook(data)
        }else{
          const data=await api('taskbook/unread');
          if(nav===navigation&&rev===bookRequest)taskbookBadge(data.unread)
        }
      }
    }catch{ /* Keep the last consistent view and retry on the next tick. */ }
    if(me&&nav===navigation)watchTaskbook()
  },30000)
}

function paintBookSync(){
  const btn=$('[data-act=book-refresh]'),status=$('.book-sync-status');
  if(!btn||!status)return;
  const job=bookSync;
  btn.disabled=!!job?.running;
  btn.classList.toggle('turn',btn.disabled);
  status.hidden=!job;
  if(!job)return;
  const failed=job.failed||[];
  status.classList.toggle('error',!!job.error||!!failed.length);
  if(job.running){
    status.innerHTML=job.waiting?'В очереди на обновление из Planfix…':
      `Обновляем подписки · ${job.done} из ${job.total}<progress aria-label="Проверено задач" value="${job.done}" max="${job.total}"></progress>`
  }else{
    status.textContent=[job.error,failed.length?'Не обновились задачи №'+failed.join(', №'):
      (job.error?'':`Сверено задач · ${job.done} из ${job.total}`),
      job.removed?'Исключено из релиза · '+job.removed:''].filter(Boolean).join(' ')
  }
}

function trackBookSync(job,nav){
  if(nav!==navigation||!me)return;
  clearTimeout(bookSyncTimer);
  bookSync=job;
  paintBookSync();
  bookSyncTimer=setTimeout(async()=>{
    try{
      const current=await api('taskbook/sync');
      if(nav!==navigation||!me)return;
      if(current.running){trackBookSync(current,nav);return}
      bookSync=current.started===job.started?current:{error:'Сверка прервалась. Повторите обновление.'};
      paintBookSync();
      const rev=++bookRequest;
      const data=await readTaskbook(bookFilter,bookData.events.length);
      if(nav!==navigation||rev!==bookRequest)return;
      renderTaskbook(data);
      if(!data.tasks.length)toast('Список подписок обновлён')
    }catch{
      if(nav!==navigation||!me)return;
      bookSync={error:'Не удалось получить результат. Обновите страницу.'};
      paintBookSync()
    }
  },1400)
}

const qaColumns=[
  ['На тест','review','test'],['На ретест','danger','sync'],['Тестирую','work','play'],
  ['Ожидание','pause','pause'],['Проверено','done','ok']
];
const noBookTest='Без тестовой подзадачи';
let bookSearch='',bookState='',bookSideTop=0;
function bookIdentity(){
  if(bookOwner===me.id)return;
  bookOwner=me.id;bookFilter='unread';bookMobile='tasks';bookFolded=false;
  bookSearch=bookState='';bookData=null;bookSideTop=0
}
const bookStates=t=>t.tests.length?t.tests:[noBookTest];
function matchingTasks(tasks){
  const q=bookSearch.trim().replace(/^№\s*/,'').toLowerCase();
  return tasks.filter(t=>(!bookState||bookStates(t).includes(bookState))&&
    (!q||[t.id,t.name,t.tag].join(' ').toLowerCase().includes(q)||t.testIds?.some(id=>String(id)===q)))
}
function bookControls(tasks){
  const states=[...new Set(tasks.flatMap(bookStates))];
  const order=['В ретест','На ретест','В работе','На тест','Очередь','На паузе','На ревью','Выполненная','Завершенная'];
  const rank=s=>s===noBookTest?99:order.includes(s)?order.indexOf(s):90;
  states.sort((a,b)=>rank(a)-rank(b)||a.localeCompare(b,'ru'));
  if(!states.includes(bookState))bookState='';
  return `<div class="qa-find">
    <label>${icon('search')}<input type="search" placeholder="Номер или название задачи" aria-label="Найти задачу" value="${esc(bookSearch)}"></label>
    <label>${icon('filters')}<select aria-label="Статус тестирования"><option value="">Все статусы тестирования</option>
      ${states.map(s=>`<option ${bookState===s?'selected':''}>${esc(s)}</option>`).join('')}</select></label>
    <button class="text-btn" type="button" hidden>Сбросить фильтры</button>
  </div>`
}
function connectBookFilters(scope,tasks,paint){
  const root=$('.qa-find',scope),input=$('input',root),select=$('select',root),reset=$('button',root);
  function refresh(){
    reset.hidden=!bookSearch&&!bookState;
    const rows=matchingTasks(tasks);
    $('.book-total',scope).textContent=rows.length;
    paint(rows)
  }
  input.oninput=()=>{bookSearch=input.value;refresh()};
  select.onchange=()=>{bookState=select.value;refresh()};
  reset.onclick=()=>{bookSearch=bookState=input.value=select.value='';refresh();input.focus()};
  input.onkeydown=e=>{if(e.key==='Enter'){e.preventDefault();const first=matchingTasks(tasks)[0];if(first)location.hash=taskLink(first)}};
  refresh()
}
function bookSidebar(root,tasks,release,id){
  if(!root?.isConnected)return;
  if(!tasks.length){root.hidden=true;return}
  root.hidden=false;
  root.innerHTML=`<div class="between"><h2>Мои задачи <small class="book-total"></small></h2></div>${bookControls(tasks)}<div class="book-list"></div>`;
  const list=$('.book-list',root);
  connectBookFilters(root,tasks,rows=>{
    list.innerHTML=qaColumns.map(([label])=>{
      const group=rows.filter(t=>t.qaStatus===label);
      if(!group.length)return '';
      return (bookState?'':`<h3>${label} · ${group.length}</h3>`)+group.map(t=>
        `<a href="${taskLink(t)}" ${t.id===id&&t.release===release?'aria-current="page"':''}>
          <small>№${t.id} · ${esc(t.tag)}</small><span>${esc(t.name)}</span>
          ${t.openBugs?`<b title="Открытых багов — ${t.openBugs}">${icon('bug')}${t.openBugs}</b>`:''}</a>`).join('')
    }).join('')||'<p class="muted">Подходящих задач нет</p>'
  });
  list.scrollTop=bookSideTop;
  const current=$('[aria-current]',list);
  if(current&&list.clientHeight){
    const rect=current.getBoundingClientRect(),box=list.getBoundingClientRect();
    if(rect.top<box.top||rect.bottom>box.bottom)list.scrollTop+=rect.top-box.top-30
  }
  list.onscroll=()=>{bookSideTop=list.scrollTop}
}
async function showBookSidebar(release,id){
  bookIdentity();
  const root=$('.book-side');
  if(!root)return;
  if(bookData)bookSidebar(root,bookData.tasks,release,id);
  try{
    const next=await readTaskbook(bookFilter);
    if(!root.isConnected||dlg.open||root.contains(document.activeElement))return;
    bookData=next;
    bookSidebar(root,next.tasks,release,id)
  }catch{if(!bookData&&root.isConnected)root.hidden=true}
}
function bookBugGroups(t){
  const groups=new Map();
  for(const b of t.planfixIssues||[]){
    if(!groups.has(b.status))groups.set(b.status,[]);
    groups.get(b.status).push(b)
  }
  const count=(t.planfixIssues||[]).length;
  return `<section class="box book-bugs">
    <div class="between wrapline"><h2>Баги Planfix · ${count}</h2><span class="muted">Открыто · ${(t.planfixIssues||[]).filter(b=>!b.done).length}</span></div>
    <div class="kit-brief" hidden></div>
    ${[...groups].sort((a,b)=>Number(a[1].every(b=>b.done))-Number(b[1].every(b=>b.done))).map(([stage,bugs])=>
      `<section><h3>${esc(stage)} · ${bugs.length}</h3>${bugs.map(b=>{
        const id=/^pf-task-(\d+)$/.exec(b.key)?.[1];
        return `<details><summary>${esc(b.code)} · ${esc(b.title)}</summary>
          <p>${esc(b.description||'В снимке нет описания.')}</p>
          ${id?pfButton(id,'Открыть в Planfix'):''}
          ${id&&editable()||b.media?.length?mediaButton(id||b.key,b.media?.length):''}
          ${(b.reports||[]).map(r=>`<a class="pf-link" href="${link(r)}">Отчёт QA v${r.version}</a>`).join('')}</details>`
      }).join('')}</section>`).join('')||'<p class="muted">Багов в текущем снимке нет.</p>'}
  </section>`
}

function bookTicket(t){
  const test=t.tests.length?'Тест · '+t.tests.join(' · '):'Без тестов';
  const tone=t.qaStatus==='На ретест'?'reopened':t.qaStatus==='Проверено'?'ready':'untested';
  const details=t.development.map(d=>'№'+d.id+' · '+d.status).join('\n');
  return `<article class="ticket" data-task="${t.id}"><a draggable="false" href="${taskLink(t)}">
    <div class="ticket-no" title="${esc(details)}">${t.automatic?'<span title="Автоподписка из Planfix">'+icon('bell')+'</span>':icon('test')}№${t.id}<span>${esc(t.tag)}</span>${icon('next')}</div>
    <strong>${esc(t.name)}</strong>
    <span class="readiness ${tone}">${icon(tone==='ready'?'ok':tone==='reopened'?'sync':'dot')}${esc(test)}</span>
    ${t.observing||t.personal?'<span class="muted">'+(t.personal?'Мои проверки':'Наблюдаю')+'</span>':''}
    ${t.testIds?.length>1?`<small>Завершено тестов · ${t.testDone} из ${t.testIds.length}</small>`:''}
    ${t.qaReason?`<small class="muted">${esc(t.qaReason)}</small>`:''}
    ${Object.keys(t.bugCounts||{}).length?`<div class="book-bug-counts">${Object.entries(t.bugCounts).map(([s,n])=>`<small>${esc(s)} · ${n}</small>`).join('')}</div>`:''}
    ${t.openBugs?`<div class="bug-breakdown"><span class="pf-open">${icon('bug')}Открыто · ${t.openBugs}</span></div>`:''}
  </a></article>`
}

function personalLanes(tasks){
  return `<div class="lanes" role="region" aria-label="Этапы тестирования">${qaColumns.map(([name,tone,symbol],i)=>{
    const group=tasks.filter(t=>(t.qaStatus||'Ожидание')===name);
    return `<section data-lane="${esc(name)}" class="lane ${tone}${group.length?'':' vacant'}">
      <h3><button type="button" class="lane-toggle" data-act="qa-toggle" aria-controls="personal-${i}">
        ${icon(symbol)}<span class="lane-label">${esc(name)}</span><b>${group.length}</b>${icon('collapse')}</button></h3>
      <div id="personal-${i}" class="lane-body">${group.length?group.map(bookTicket).join(''):'<div class="lane-empty">Нет задач</div>'}</div>
    </section>`
  }).join('')}</div>`
}

const bookZone={timeZone:'Europe/Moscow'};
const bookDay=d=>d.toLocaleDateString('ru-RU',{...bookZone,day:'numeric',month:'long',year:'numeric'});
function chronicle(data){
  const tasks=new Map(data.tasks.map(t=>[t.release+'/'+t.id,t]));
  const today=bookDay(new Date()),yesterday=bookDay(new Date(Date.now()-86400000));
  let day='';
  const notices=data.events.map(e=>{
    const t=tasks.get(e.release+'/'+e.task);
    if(!t)return '';
    const stamp=new Date(e.created*1000),dateLabel=bookDay(stamp);
    const heading=day===dateLabel?'':`<h3>${dateLabel===today?'Сегодня':dateLabel===yesterday?'Вчера':dateLabel}</h3>`;
    day=dateLabel;
    const time=stamp.toLocaleTimeString('ru-RU',{...bookZone,hour:'2-digit',minute:'2-digit'});
    const again=e.kind==='retest';
    const added=e.added||e.kind==='added';
    const labels=(added?'<span class="new-task">'+icon('bell')+'Новая задача</span>':'')+
      (again?'<span>'+icon('sync')+'На ретест</span>':e.kind==='first'?'<span>'+icon('play')+'Первичный тест</span>':'');
    const action=e.read?'Отметить непрочитанным':'Отметить прочитанным';
    return heading+`<article class="notice ${again?'again':''} ${e.read?'seen':''}">
      <a href="${taskLink(t)}">
        <div class="notice-heading">${labels}
          <time datetime="${stamp.toISOString()}" title="Время по Москве">${time}</time></div>
        <div class="notice-ref">№${t.id} · ${esc(t.tag)}</div>
        <strong>${esc(t.name)}</strong><p>${esc(e.reason)}</p>
      </a>
      <button class="notice-flag" data-act="book-flag" data-id="${e.id}" data-read="${!e.read}" title="${action}"
        aria-label="${action} · задача №${t.id}">${icon('flag')}</button>
    </article>`
  }).join('');
  return `<aside class="chronicle" aria-label="Хроника">
    <div class="book-head">
      <h2><span>Хроника</span><b class="count">${data.unread}</b></h2>
      ${button('book-collapse',bookFolded?'Развернуть хронику':'Свернуть хронику','collapse','small-btn')}
    </div>
    <div class="chronicle-body">
      <div class="book-filters"><button type="button" role="switch" aria-label="Только непрочитанные" aria-checked="${bookFilter==='unread'}" data-act="book-filter">
        <span>Все</span><i></i><span>Непрочитанные</span></button>
        ${editable()&&session.connected?`<button class="text-btn" data-act="book-refresh" title="Обновить все задачи по подпискам из Planfix" aria-label="Обновить все задачи по подпискам из Planfix">${icon('sync')}<span>Обновить</span></button>`:''}
      </div>
      <div class="book-sync-status" role="status" hidden></div>
      <div class="notices">${notices||`<div class="empty">${icon(bookFilter==='unread'?'ok':'history')}<h3>${bookFilter==='unread'?'Нет непрочитанных':'Событий пока нет'}</h3>
        <p class="muted">Здесь появятся новые назначения, первичные тесты и ретесты.</p></div>`}
        ${data.more?button('book-more','Показать ещё','down'):''}</div>
    </div>
  </aside>`
}

function renderTaskbook(data){
  const el=$('.taskbook');
  if(!el)return;
  const left=$('.lanes',el)?.scrollLeft||0,scroll=$('.notices',el)?.scrollTop||0,y=window.scrollY;
  const typing=document.activeElement?.matches('.qa-find input'),caret=typing?document.activeElement.selectionStart:0;
  const offsets=new Map([...el.querySelectorAll('.lane')].map(l=>[l.dataset.lane,$('.lane-body',l).scrollTop]));
  bookData=data;
  taskbookBadge(data.unread);
  el.classList.toggle('has-tasks',!!data.tasks.length);
  el.classList.toggle('fold-news',bookFolded);
  el.dataset.mobile=bookMobile;
  const mobile=`<div class="book-switch segmented">
    <button data-act="book-tab" data-view="tasks" aria-pressed="${bookMobile==='tasks'}">Мои задачи <b>${data.tasks.length}</b></button>
    <button data-act="book-tab" data-view="news" aria-pressed="${bookMobile==='news'}">Хроника <b>${data.unread}</b></button></div>`;
  el.innerHTML=`${data.tasks.length?mobile+chronicle(data):''}
    <section class="my-tasks">
      <div class="book-head"><h1>Мои задачи <b class="count book-total">${data.tasks.length}</b></h1>
        ${data.tasks.length?`<div class="lane-actions">${button('qa-fold-empty','Свернуть пустые','fold','text-btn')}${button('qa-unfold','Развернуть все','unfold','text-btn')}</div>`:''}
      </div>
      ${data.tasks.length?`${data.stale.length?`<p class="error">Последняя сверка не удалась для ${esc(data.stale.join(', '))}. Показаны сохранённые данные.</p>`:''}
      ${bookControls(data.tasks)}<p class="muted book-none" hidden>Подходящих задач нет</p><div id="kanban"></div>`:
      `<div class="box book-welcome"><div>${icon('bell')}</div><h2>${session.autoFollow?.enabled?'Назначенных задач пока нет':'Подпишитесь на первую задачу'}</h2>
        <p>${session.autoFollow?.enabled?'Назначенные вам тесты появятся здесь после синхронизации с Planfix. ':''}Нажмите колокольчик на карточке релиза, чтобы добавить задачу вручную.</p>
        <a class="btn primary" href="#releases">${icon('board')}Выбрать задачу в релизе</a></div>`}
    </section>`;
  if(!data.tasks.length)return;
  paintBookSync();
  connectBookFilters(el,data.tasks,rows=>{
    $('#kanban',el).innerHTML=personalLanes(rows);
    $('.book-none',el).hidden=!!rows.length;
    const folded=foldedLanes();
    for(const lane of el.querySelectorAll('.lane')){
      setFolded(lane,folded.has(lane.dataset.lane));
      $('.lane-body',lane).scrollTop=offsets.get(lane.dataset.lane)||0
    }
    const lanes=$('.lanes',el);
    enableLanePan(lanes);
    updateLaneTools();
    lanes.scrollLeft=left
  });
  if(typing){const input=$('.qa-find input',el);input.focus({preventScroll:true});input.setSelectionRange(caret,caret)}
  $('.notices',el).scrollTop=scroll;
  window.scrollTo(0,y)
}

async function taskbookPage(nav){
  bookIdentity();
  const data=await readTaskbook(bookFilter);
  if(nav!==navigation)return;
  bookSync=null;
  document.title='Дашборд · Yourgood QA';
  shell('taskbook',`<div class="taskbook ${session.preferences?.compact?'dense':''}"></div>`);
  renderTaskbook(data);
  if(data.sync?.running)trackBookSync(data.sync,nav)
}

async function taskbookAction(b){
  const nav=navigation,act=b.dataset.act,rev=++bookRequest;
  b.disabled=true;
  try{
    if(act==='book-refresh'){
      if(bookSync?.running)return;
      bookSync={running:true,waiting:true};
      paintBookSync();
      try{trackBookSync(await api('taskbook/sync',{}),nav)}
      catch(e){if(nav===navigation){bookSync={error:e.message};paintBookSync()}}
      return
    }
    if(act==='book-card'||act==='book-follow')return await changeSubscription(act==='book-card',b,nav);
    if(act==='book-tab'||act==='book-collapse'){
      if(act==='book-tab')bookMobile=b.dataset.view;
      else bookFolded=!bookFolded;
      renderTaskbook(bookData);return
    }
    if(act==='book-flag'){
      const data=await api('taskbook/read',{id:Number(b.dataset.id),read:b.dataset.read==='true'});
      if(nav!==navigation)return;
      taskbookBadge(data.unread)
    }
    const filter=act==='book-filter'?(bookFilter==='all'?'unread':'all'):bookFilter,append=act==='book-more';
    const cursor=append?'&before='+bookData.events.at(-1).id:'';
    const data=append?await api('taskbook?show='+filter+cursor):
      await readTaskbook(filter,act==='book-flag'?bookData.events.length:0);
    if(nav!==navigation||rev!==bookRequest)return;
    if(append)data.events=[...bookData.events,...data.events];
    bookFilter=filter;
    renderTaskbook(data);
    if(act==='book-filter'&&$('.notices')){
      $('.notices').scrollTop=0;
      $('[data-act=book-filter]').focus({preventScroll:true})
    }
  }finally{b.disabled=act==='book-refresh'&&!!bookSync?.running}
}
