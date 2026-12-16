'use strict';
let bookTimer,bookData,bookOwner,bookRequest=0,bookSyncTimer,bookSync;
let bookFilter='unread',bookMobile='tasks',bookFolded=false;
const taskLink=t=>`#releases/${t.release}/${t.id}?from=taskbook`;

function ticketBell(t){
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
    taskbookBadge(data.unread);
    if(!onCard)$('#subscription').innerHTML=subscriptionControl(release);
    toast(data.subscribed?'Задача добавлена в задачник':'Подписка отменена')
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
  if(data.subscriptionClosed)return `<p class="muted">${icon('archive')} Релиз закрыт. Подписки завершены.</p>`;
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

function watchTaskbook(){
  clearTimeout(bookTimer);
  const nav=navigation;
  bookTimer=setTimeout(async()=>{
    if(!me||nav!==navigation)return;
    try{
      if(!document.hidden&&!dlg.open&&!$('.menu,.panning')){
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

function bookTicket(t){
  const test=t.tests.length?'Тест · '+t.tests.join(' · '):'Без тестов';
  const tone=t.tests.some(s=>/ретест/i.test(s))?'reopened':
    t.tests.length&&t.tests.every(s=>/^(заверш|выполн)/i.test(s))?'ready':'untested';
  const details=t.development.map(d=>'№'+d.id+' · '+d.status).join('\n');
  return `<article class="ticket" data-task="${t.id}"><a draggable="false" href="${taskLink(t)}">
    <div class="ticket-no" title="${esc(details)}">${icon('test')}№${t.id}<span>${esc(t.tag)}</span>${icon('next')}</div>
    <strong>${esc(t.name)}</strong>
    <span class="readiness ${tone}">${icon(tone==='ready'?'ok':tone==='reopened'?'sync':'dot')}${esc(test)}</span>
    ${!t.development.length?'<span class="muted">Нет подзадачи разработки</span>':''}
    ${t.openBugs?`<div class="bug-breakdown"><span class="pf-open">${icon('bug')}Открыто · ${t.openBugs}</span></div>`:''}
  </a></article>`
}

function personalLanes(tasks){
  const groups=new Map(['Очередь','В работе','На паузе','На ревью','Выполненная'].map(name=>[name,[]]));
  for(const t of tasks)groups.get(t.status).push(t);
  return `<div class="lanes" role="region" aria-label="Статусы разработки в Planfix">${[...groups].map(([name,group],i)=>{
    const [,tone,symbol]=laneStyle(name,'status');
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
    const action=e.read?'Отметить непрочитанным':'Отметить прочитанным';
    return heading+`<article class="notice ${again?'again':''} ${e.read?'seen':''}">
      <a href="${taskLink(t)}">
        <div class="notice-heading"><span>${icon(again?'sync':'play')}${again?'На ретест':'Первичный тест'}</span>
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
        <p class="muted">Здесь появятся задачи, поступившие на первый тест или ретест.</p></div>`}
        ${data.more?button('book-more','Показать ещё','down'):''}</div>
    </div>
  </aside>`
}

function renderTaskbook(data){
  const el=$('.taskbook');
  if(!el)return;
  const left=$('.lanes',el)?.scrollLeft||0,scroll=$('.notices',el)?.scrollTop||0,y=window.scrollY;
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
      <div class="book-head"><h1>Мои задачи <b class="count">${data.tasks.length}</b></h1>
        ${data.tasks.length?`<div class="lane-actions">${button('qa-fold-empty','Свернуть пустые','fold','text-btn')}${button('qa-unfold','Развернуть все','unfold','text-btn')}</div>`:''}
      </div>
      ${data.tasks.length?`${data.stale.length?`<p class="error">Последняя сверка не удалась для ${esc(data.stale.join(', '))}. Показаны сохранённые данные.</p>`:''}
      <div id="kanban">${personalLanes(data.tasks)}</div>`:
      `<div class="box book-welcome"><div>${icon('bell')}</div><h2>Подпишитесь на первую задачу</h2>
        <p>Откройте задачу в релизе и нажмите «Подписаться». Здесь появятся ваши задачи по статусам Planfix, а в хронике — уведомления о тестах и ретестах.</p>
        <a class="btn primary" href="#releases">${icon('board')}Выбрать задачу в релизе</a></div>`}
    </section>`;
  if(!data.tasks.length)return;
  paintBookSync();
  const folded=foldedLanes();
  for(const lane of el.querySelectorAll('.lane')){
    setFolded(lane,folded.has(lane.dataset.lane));
    $('.lane-body',lane).scrollTop=offsets.get(lane.dataset.lane)||0
  }
  const lanes=$('.lanes',el);
  enableLanePan(lanes);
  updateLaneTools();
  lanes.scrollLeft=left;
  $('.notices',el).scrollTop=scroll;
  window.scrollTo(0,y)
}

async function taskbookPage(nav){
  if(bookOwner!==me.id){
    bookOwner=me.id;bookFilter='unread';bookMobile='tasks';bookFolded=false
  }
  const data=await readTaskbook(bookFilter);
  if(nav!==navigation)return;
  bookSync=null;
  document.title='Задачник · Yourgood QA';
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
