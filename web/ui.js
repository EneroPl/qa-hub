'use strict';
const $ = (s, root=document)=>root.querySelector(s);
const app=$('#app'), dlg=$('#dialog');
const paths={
  collapse:'M11 6l-6 6 6 6M19 6l-6 6 6 6',
  fold:'M3 12h7m-3-3 3 3-3 3m14-3h-7m3-3-3 3 3 3M3 4h18M3 20h18',
  unfold:'M10 12H3m3-3-3 3 3 3m8-3h7m-3-3 3 3-3 3M3 4h18M3 20h18',
  board:'M3 4h18v16H3zM9 4v16M15 4v16M6 8v4M12 8v7M18 8v2',
  sync:'M21 5v6h-6M3 19v-6h6M4 8a9 9 0 0 1 16-1l1 4M3 13l1 4a9 9 0 0 0 16-1',
  bug:'M8 7a4 4 0 0 1 8 0M6 13H2m20 0h-4M5 5l3 3m11-3-3 3M7 18l-4 3m14-3 4 3M6 9h12v6a6 6 0 0 1-12 0zM12 14v7',
  play:'M7 4l12 8-12 8z', pause:'M9 6v12m6-12v12',
  next:'M9 5l7 7-7 7', list:'M9 6h12M9 12h12M9 18h12M3 6h1M3 12h1M3 18h1',
  dot:'M21 12a9 9 0 1 1-18 0 9 9 0 0 1 18 0',
  eye:'M2 12q10-16 20 0-10 16-20 0M15 12a3 3 0 1 1-6 0 3 3 0 0 1 6 0',
  reports:'M6 2h8l5 5v15H5V2zM14 2v6h5M9 12h6M9 16h5',
  checks:'M3 6l2 2 4-5M12 6h9M3 16l2 2 4-5M12 16h9',
  test:'M9 5H5v16h14V5h-4 M9 3h6v4H9z M8 14l3 3 5-6',
  settings:'M3 7h7m4 0h7M3 17h11m4 0h3M10 4v6m8 4v6',
  down:'M6 9l6 6 6-6', close:'M6 6l12 12M6 18 18 6', up:'M12 20V4m-6 6 6-6 6 6',
  asc:'M12 20V4m-5 5 5-5 5 5', desc:'M12 4v16m-5-5 5 5 5-5',
  upload:'M12 16V3m-5 5 5-5 5 5M4 15v5h16v-5',
  download:'M12 3v13m-5-5 5 5 5-5M4 16v5h16v-5', back:'M20 12H4m6-6-6 6 6 6',
  search:'M17 10a7 7 0 1 1-14 0 7 7 0 0 1 14 0zm-2 5 6 6',
  release:'M3 4h8l10 10-8 8L3 12zM7 8h1',
  filters:'M3 5h18M6 12h12M9 19h6',
  user:'M16 7a4 4 0 1 1-8 0 4 4 0 0 1 8 0zM4 21v-2a8 5 0 0 1 16 0v2',
  history:'M3 11a9 9 0 1 1 2 7M3 5v6h6m3-4v6l3 2',
  more:'M5 12h.1M12 12h.1M19 12h.1',
  ok:'M21 12a9 9 0 1 1-18 0 9 9 0 0 1 18 0zM8 12l3 3 5-6',
  fix:'M9 4 3 10l6 6M3 10h11a6 6 0 0 1 6 6v3',
  archive:'M3 4h18v5H3zM5 9v11h14V9M10 13h4',
  link:'M9 15l6-6M7 12l-2 2a4 4 0 1 0 6 6l3-3m-4-10 3-3a4 4 0 1 1 6 6l-2 2',
  out:'M14 4h6v6M20 4 10 14M10 5H4v15h15v-6', logout:'M10 4H4v16h6m-1-8h12m-5-5 5 5-5 5',
  add:'M12 4v16M4 12h16', db:'M4 6c0-5 16-5 16 0s-16 5-16 0v12c0 5 16 5 16 0V6M4 12c0 5 16 5 16 0',
};
const icon=n=>`<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="${n==='more'?3.8:1.8}" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="${paths[n]}"/></svg>`;
const esc=t=>String(t??'').replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
const brand=`<a class="brand" href="/"><img src="/brand.svg" alt=""><span>Yourgood <b>QA</b></span></a>`;
const names={admin:'Администратор',tester:'Тестировщик',viewer:'Наблюдатель'};
const verdicts={ok:'Принять',fix:'На доработку',other:'Без вердикта'};
const badge=r=>`<span class="pill ${r.verdict||''}" title="${esc(r.decision)}">${['ok','fix'].includes(r.verdict)?icon(r.verdict):''}${verdicts[r.verdict]||'Архив'}</span>`;
const date=day=>day?day.split('-').reverse().join('.'):'—';
const size=n=>(n/1048576).toLocaleString('ru',{maximumFractionDigits:1})+' МиБ';
const avatar=name=>`<span class="avatar">${esc(name.split(/\s+/).map(w=>w[0]).join('').slice(0,2).toUpperCase())}</span>`;
const link=r=>'/reports/'+r.task+'/v'+r.version+'/r'+r.rev;
const pf=id=>session?.planfix&&/^\d+$/.test(id)?session.planfix+'/task/'+id:'';
const sharedLink=path=>session?.linkBase?session.linkBase+'/'+(path==='/'?'':'#'+path):location.origin+path;
const button=(act,label,symbol,cls='btn')=>`<button type="button" data-act="${act}" class="${cls}" title="${esc(label)}" aria-label="${esc(label)}">${symbol?icon(symbol):''}${cls==='small-btn'?'':esc(label)}</button>`;
const closeBtn=button('close','Закрыть','close','small-btn');
const roleSelect=(role)=>`<label class="form">Роль<select name="role">${Object.entries(names).map(([k,v])=>`<option value="${k}" ${role===k?'selected':''}>${v}</option>`).join('')}</select></label>`;
const pwd=(label,name='password',required=true)=>`<label class="form">${label}<input type="password" name="${name}" autocomplete="${name==='old'?'current':'new'}-password" minlength="10" maxlength="256" ${required?'required':''}></label>`;
const msg='<div class="error" role="alert"></div>';
let session, me, reports=[], people=[], invites=[], staged, showTimer;
const byTask=task=>reports.find(r=>r.task===task);
function toast(text){
  const el=$('#toast'); el.hidden=false; el.textContent=text;
  clearTimeout(showTimer); showTimer=setTimeout(()=>el.hidden=true,3400);
}
async function api(path,data,extra={}){
  const opts=data===undefined?{}:{method:'POST',headers:{'X-QA':'1','Content-Type':'application/json',...extra},
    body:data instanceof File?data:JSON.stringify(data)};
  const res=await fetch('/api/'+path,opts);
  const body=await res.json().catch(()=>({error:'Не удалось прочитать ответ сервера.'}));
  if(!res.ok){
    if(res.status===401&&path!=='login'){me=null; login()}
    throw Error(body.error||'Сервис недоступен.')
  }
  return body
}
function error(e){
  const area=dlg.open?$('.error',dlg):$('.error',app);
  if(area)area.textContent=e.message;else toast(e.message)
}
function modal(title,body,drawer=false){
  dlg.className=drawer?'drawer':'';
  dlg.innerHTML=`<div class="between dhead"><h2 id="dialog-title">${esc(title)}</h2>${closeBtn}</div><div class="inside stack">${body}</div>`;
  if(!dlg.open)dlg.showModal()
}
function dismissMenu(){
  const menu=$('.menu');
  if(!menu)return;
  $('.user')?.setAttribute('aria-expanded','false');
  menu.remove()
}
dlg.addEventListener('click',e=>{if(e.target===dlg&&dlg.classList.contains('drawer')&&e.clientX<dlg.getBoundingClientRect().left)dlg.close()});
dlg.onclose=()=>{
  const key=$('#codex-token',dlg);
  if(key)key.value='';
  if(staged?.token&&staged.action!=='duplicate')api('cancel',{token:staged.token}).catch(()=>{});
  staged=null
};
function login(){
  clearTimeout(refreshTimer);
  dlg.close(); dismissMenu();
  app.innerHTML=`<div class="sign"><form class="box stack" id="login">${brand}<h2>Вход в сервис</h2>
  <label class="form">Логин<input name="login" required autocomplete="username" autofocus></label>
  <label class="form">Пароль<input type="password" name="password" required autocomplete="current-password"></label>
  ${msg}<button class="btn primary">Войти</button></form></div>`
}
function shell(tab,content){
  const context=tab==='board'?board?.id:location.hash.match(/^#checks\/(\d+)/)?.[1];
  const release=session.releases?.find(r=>r.id===Number(context));
  const suffix=release?'/'+release.id:'';
  const task=tab==='board'&&release?location.hash.match(/^#(?:releases|bugs|pfbugs)\/\d+\/(\d+)/)?.[1]:null;
  const entries=[['board','Релизы','/#releases'+suffix],['checks','Проверки','/#checks'+suffix+(task?'/'+task:'')],['settings','Настройки','/#settings']];
  app.innerHTML=`<header class="top"><div class="wrap">${brand}<nav aria-label="Разделы">${entries.map(([key,label,url])=>`<a ${key===tab?'aria-current="page"':''} href="${url}">${icon(key)}${label}</a>`).join('')}</nav>
  <button class="user" data-act="profile" aria-label="Профиль · ${esc(me.name)}" aria-expanded="false">${avatar(me.name)}<span class="label">${esc(me.name)}</span>${icon('down')}</button>
  </div></header><main class="wrap">${content}</main>`
}
const title=(text,count='',action='')=>`<div class="between title"><div class="section-name"><h1>${text}</h1>${count!==''?`<span class="count">${count}</span>`:''}</div>${action}</div>`;
const search=label=>`<label class="field">${icon('search')}<input type="search" id="query" aria-label="${label}" placeholder="${label}"></label>`;
function historyPanel(r){
  modal('История отчёта',`<div><p class="muted">№${r.task}</p><h2>${esc(r.title)}</h2></div>
   <div class="between">${badge(r)}<span class="muted">${r.checks||0} критериев</span></div>
   <dl><dt>Баги задачи</dt><dd>${r.bugs??'—'}</dd><dt>Попутные находки</dt><dd>${r.side??'—'}</dd><dt>Технические замечания</dt><dd>${r.technical??'—'}</dd>
   <dt>Ветка</dt><dd>${esc(r.branch||'—')}</dd><dt>Сборка</dt><dd>${esc(r.frontend?.slice(0,10)||'—')}</dd>
   <dt>Статус в отчёте${r.asof?' от '+esc(r.asof):''}</dt><dd>${esc(r.status||'Нет данных')}</dd>
   <dt>Релиз в отчёте</dt><dd>${esc(r.release||'Нет данных')}</dd></dl>
   ${pf(r.task)?`<a class="btn" rel="noopener noreferrer" target="_blank" href="${pf(r.task)}">${icon('out')}Задача в Planfix</a>`:''}
   <div>${r.history.map((v,i)=>`<div class="between history"><div><a class="name" href="${link(v)}">v${v.version}${v.rev>1?' · редакция '+v.rev:''}${i?'':' · текущая'}</a>
     <div class="light">${date(v.day)} · ${esc(v.author)} · ${size(v.size)}</div></div>
     <div class="row"><button data-act="copy" data-url="${link(v)}" class="small-btn" aria-label="Скопировать ссылку" title="Копировать ссылку">${icon('link')}</button>
     <a class="small-btn" href="/file/${v.id}/download" aria-label="Скачать v${v.version}" title="Скачать исходный файл">${icon('download')}</a></div></div>`).join('')}</div>`,true)
}
async function viewer(){
  const [, ,task,v,rev]=location.pathname.split('/');
  const group=byTask(task);
  const r=group?.history.find(x=>(!v||v==='v'+x.version)&&(!rev||rev==='r'+x.rev));
  if(!r){app.innerHTML=`<div class="empty"><h2>Отчёт не найден</h2><a href="/#checks/all">К проверкам</a></div>`;return}
  document.title='№'+task+' · v'+r.version+' · Yourgood QA';
  app.innerHTML=`<div class="viewer"><div class="trail"><a class="btn" href="/#checks/all/${encodeURIComponent(task)}" aria-label="К проверкам">${icon('back')}<span>Проверки</span></a>
    <button class="version" data-act="history" data-task="${task}">${icon('history')}№${task} · v${r.version}${r.rev>1?' / '+r.rev:''}</button>
    <span class="current">${esc(group.title)}</span>
    <button data-act="copy" data-url="${link(r)}" class="btn" aria-label="Скопировать ссылку">${icon('link')}<span>Ссылка</span></button>
    <a href="/api${link(r)}.md" download="${task}-v${r.version}.md" class="btn" aria-label="Скачать отчёт">${icon('download')}<span>Скачать</span></a></div>
    <div class="reading-area"><article class="md-preview">Загрузка…</article></div>
    </div>`;
  const article=$('.md-preview');
  const doc=await fetchMarkdown('/api'+link(r)+'.md');
  if(article.isConnected)article.innerHTML=renderMarkdown(doc.text)
}

function showUpload(){
  modal('Загрузить отчёт',`<label for="file" class="drop">${icon('upload')}<h3>Перетащите Markdown сюда</h3>
  <span class="text-btn">или выберите файл</span></label><input type="file" id="file" accept=".md,text/markdown">
  <span class="muted">Отчёт QA в формате .md до 2 МиБ. Номер задачи и версию прочитаем из документа.</span>${msg}`);
  const drop=$('.drop',dlg);
  drop.ondragover=e=>{e.preventDefault();drop.classList.add('hover')};
  drop.ondragleave=()=>drop.classList.remove('hover');
  drop.ondrop=e=>{e.preventDefault();preview(e.dataTransfer.files[0]).catch(error)};
  $('#file').onchange=e=>preview(e.target.files[0]).catch(error)
}
async function preview(file){
  if(!file)return;
  if(!/\.md$/i.test(file.name)||file.size>2*1048576)throw Error('Нужен файл .md до 2 МиБ.');
  modal('Проверка файла',`<p>${esc(file.name)} · ${size(file.size)}</p>${msg}`);
  const holder=$('.inside',dlg);
  const r=await api('preview',file,{'X-Report-Name':encodeURIComponent(file.name),'Content-Type':'application/octet-stream'});
  if(!dlg.open||!holder.isConnected){if(r.action!=='duplicate')await api('cancel',{token:r.token});return}
  staged=r;
  const notes={new:'Первая публикация этой задачи в сервисе.',duplicate:'Этот файл уже есть в сервисе. Дубликат не будет создан.',revision:'Изменился файл той же версии. Предыдущая редакция останется в истории.',retest:'Этот файл создаст новую версию после ретеста.'};
  modal('Проверка отчёта',`<div><div class="muted">№${r.task} · v${r.version} · ${date(r.day)}</div><h2>${esc(r.title)}</h2></div>
  <div class="between">${badge(r)}<span class="muted">${r.bugs} по задаче · ${r.side} попутно</span></div>
  <dl><dt>Загружает</dt><dd>${esc(me.name)}</dd><dt>Ветка</dt><dd>${esc(r.branch||'—')}</dd><dt>Релиз</dt><dd>${esc(r.release||'—')}</dd></dl>
  <p class="info">${notes[r.action]}</p>${r.action==='retest'?'<label class="row"><input type="checkbox" id="confirmed">Повторная проверка завершена</label>':''}
  ${msg}<div class="actions">${button('close','Закрыть')}${r.action==='duplicate'?`<a class="btn primary" href="/reports/${r.task}/v${r.version}">Открыть версию</a>`:button('publish','Опубликовать','upload','btn primary')}</div>`)
}
function memberRow(p, pending=false){
  const editable=!pending && p.id!==1 && p.id!==me.id;
  const note=pending?'Приглашение до '+new Date(1000*p.expires).toLocaleString('ru-RU',{dateStyle:'short',timeStyle:'short'}):
    p.active?'':'Доступ отключён';
  return `<div class="userline">
    <div class="row">${avatar(p.name)}<div class="account">
      <b>${esc(p.name)}</b>${!pending&&p.id===me.id?' <span class="muted">(вы)</span>':''}
      <p class="muted">@${esc(p.login)}</p>
      ${note?`<p class="note">${note}</p>`:''}
    </div></div>
    <span class="role">${names[p.role]}</span>
    ${editable||pending?`<div class="member-actions">${pending?
      `<button class="text-btn" data-act="revoke" data-uid="${p.id}">Отозвать</button>`:
      `<button class="text-btn" data-act="edit" data-uid="${p.id}">Изменить</button>
       <button class="text-btn remove-member" data-act="remove-member" data-uid="${p.id}" aria-label="Удалить @${esc(p.login)}">Удалить</button>`}</div>`:''}
  </div>`
}
function settings(){
  const profile=`<section class="box stack account-box">
    <h2>Мой профиль</h2>
    <div class="profile">${avatar(me.name)}<div class="account">
      <h3>${esc(me.name)}</h3><p class="muted">@${esc(me.login)}</p>
    </div></div>
    ${profileFields()}
    <div class="connection">
      <p class="muted">Роль</p><p>${names[me.role]}</p>
      <p class="muted">${session.external?'Адрес сервиса':'Локальная копия на этом ПК'}</p>
      <div class="between"><span>${esc(sharedLink('/'))}</span>${button('copy-site','Скопировать адрес','link','small-btn')}</div>
      ${!session.setup&&editable()?`<p class="muted">Доступ Codex к документам</p>
      <div class="between wrapline"><span>${session.codexDevices?.length?'Подключено устройств · '+session.codexDevices.length:session.codexCreated?'Ключ активен':'Нет подключений'}</span>
        ${button('codex-key','Управление',null,'text-btn')}</div>`:''}
      ${editable()?`<p class="muted">Входящие отчёты</p><a class="text-btn" href="/#inbox">На разборе · ${session.inboxCount||0}</a>`:''}
    </div>
    <div class="account-actions">
      ${button('password',session.setup?'Задать пароль':'Сменить пароль',null,session.setup?'btn primary':'btn')}
      ${session.setup?'':button('logout','Выйти','logout')}
    </div>
  </section>`;
  const team=me.role==='admin'?`<section class="box people">
    <div class="between wrapline"><h2>Пользователи</h2>${session.setup?'':button('invite','Пригласить','add','btn primary')}</div>
    <p class="muted">Участники видят все подключённые релизы, отчёты и вложения.</p>
    ${session.setup?'<p class="info">Задайте пароль владельца, чтобы включить вход по логину и добавлять коллег.</p>':''}
    ${people.map(p=>memberRow(p)).join('')}
    ${invites.map(p=>memberRow(p,true)).join('')}
  </section>`:'';
  shell('settings',title('Настройки')+`<div class="columns">${profile}<div class="stack">${planfixSettings()}${team}</div></div>`)
}
function codexDialog(){
  const active=!!session.codexCreated;
  modal('Доступ Codex',`<p>Для нового устройства начните подключение в QA Kit и подтвердите код в браузере. Смена пароля отключит все устройства.</p>
    ${(session.codexDevices||[]).map(d=>`<div class="between wrapline"><span><b>QA Kit · ${esc(d.code)}</b><br><small>Подключено ${when(d.created)}</small></span>
      <button class="text-btn" data-act="codex-disconnect" data-id="${d.id}">Отключить</button></div>`).join('')}
    <details><summary>Ручная настройка ключа${active?' · активен':''}</summary>
      <p class="muted">${active?'Создан '+esc(when(session.codexCreated))+'. После отзыва перестанет работать на всех устройствах, где его вводили вручную.':'Для предыдущих версий QA Kit можно создать персональный ключ.'}</p>
      ${button(active?'codex-revoke':'codex-create',active?'Отозвать ключ':'Создать ключ')}</details>
    ${msg}<div class="actions">${button('close','Закрыть')}</div>`)
}
async function pairPage(nav){
  const request=location.hash.slice(7);
  try{
    const pair=await api('codex',{action:'inspect',request});
    if(nav!==navigation)return;
    app.innerHTML=`<div class="sign"><section class="box stack">${brand}<h2>Подключить QA Kit</h2>
      <p>Сверьте этот код с кодом на устройстве, где вы запустили подключение.</p>
      <strong class="pair-code">${esc(pair.code.slice(0,4))} ${esc(pair.code.slice(4))}</strong>
      <p>QA Kit сможет читать состав релизов, планы и отчёты, публиковать ваши проверки и результаты регресса от имени <b>@${esc(me.login)}</b>.</p>
      <p class="muted">Если вы не начинали подключение или код не совпадает, отклоните запрос.</p>${msg}
      <div class="actions">${button('codex-deny','Отклонить')}${button('codex-accept','Код совпадает','ok','btn primary')}</div></section></div>`;
    for(const b of app.querySelectorAll('.actions button'))b.onclick=async()=>{
      const approve=b.dataset.act==='codex-accept';
      b.disabled=true;
      try{
        await api('codex',{request,code:pair.code,action:approve?'approve':'decline'});
        if(nav!==navigation)return;
        history.replaceState(null,'','/#settings');
        await route();toast(approve?'QA Kit подключён. Можно вернуться в Codex.':'Запрос отклонён')
      }catch(e){b.disabled=false;error(e)}
    }
  }catch(e){
    if(nav===navigation&&me)app.innerHTML=`<div class="empty"><h2>Подключение недоступно</h2><p>${esc(e.message)}</p><a href="/#settings">К настройкам</a></div>`
  }
}
function person(p){
  modal(p?'Изменить пользователя':'Пригласить коллегу',`<form id="person" class="stack">
  ${p?`<b>${esc(p.name)} · @${esc(p.login)}</b><input type="hidden" name="uid" value="${p.id}">`:
  '<label class="form">Имя<input name="name" maxlength="60" required></label><label class="form">Логин<input name="login" autocomplete="off" maxlength="40" required></label>'}
  ${roleSelect(p?p.role:'viewer')}<p class="muted">Наблюдатель читает отчёты. Тестировщик может публиковать проверки. Администратор управляет доступом и правит любые отчёты.</p>
  ${p?pwd('Новый пароль, если требуется','password',false):'<p class="info">Одноразовая ссылка действует 24 часа. Получатель задаст пароль самостоятельно.'+(session.external?'':' Сейчас ссылка работает только на этом ПК.')+'</p>'}
  ${msg}<div class="actions">${button('close','Отмена')}<button class="btn primary">${p?'Сохранить':'Создать ссылку'}</button></div></form>`)
}
function confirmRemoval(p){
  modal('Удалить пользователя?',`<p><b>${esc(p.name)}</b> · @${esc(p.login)}</p>
    <p>Все сеансы завершатся, устройства QA Kit отключатся. Логин можно будет использовать снова.</p>
    <p>Отчёты и результаты регресса сохранятся с именем автора. Восстановить учётную запись нельзя.</p>
    ${msg}<div class="actions">${button('close','Отмена')}
      <button class="btn confirm-removal" data-act="confirm-removal" data-uid="${p.id}">Удалить пользователя</button>
    </div>`);
  $('.actions [data-act=close]',dlg).focus()
}
async function join(){
  const token=location.hash.slice(6);
  try{
    const info=await api('join',{token});
    app.innerHTML=`<div class="sign"><form class="box stack" id="join">${brand}<h2>Приглашение в команду</h2>
    <p>${esc(info.name)} · ${names[info.role]}</p><p>Ваш логин <b>${esc(info.login)}</b></p>
    ${pwd('Придумайте пароль от 10 символов')}${pwd('Повторите пароль','confirm')}
    ${msg}<button class="btn primary">Принять приглашение</button></form></div>`
  }catch(e){app.innerHTML=`<div class="empty"><h2>${esc(e.message)}</h2><a href="/">На главную</a></div>`}
}
const plurals=new Intl.PluralRules('ru');
function amount(n,one,few,many){
  return n+' '+({one,few}[plurals.select(n)]||many)
}
const arrow=`<span class="disclosure">${icon('down')}</span>`;
// One read-only workspace for a release snapshot, published reports and imported scenarios.
const platformNames={pc:'ПК',mobile:'Мобильный веб',a14:'Android 14',a16:'Android 16'};
const platformLabel=id=>Object.hasOwn(platformNames,id)?platformNames[id]:id;
const reviewKey=(c,platform)=>JSON.stringify([String(c.task),c.release,c.id,platform]);
function focusReason(t){
  const n=openBugs(pfIssues(t));
  if(t.readiness==='reopened')return [0,'Вернулась в работу','red'];
  if(t.readiness==='unknown')return [1,'Нет данных Planfix','amber'];
  if(n)return [2,'Открыто багов · '+n,'red'];
  if(t.readiness==='untested')return [3,'Без тестов','amber'];
  if(t.readiness==='ready')return [5,'Готова','green'];
  return [4,'Чек-лист · '+t.completed+'/'+t.total,''];
}
function checkTasks(snapshot,scenarios){
  const items=new Map();
  const make=(id,name,report,task)=>({id,name,report,task,steps:[],reason:task?focusReason(task):[0,report?.release||'Без релиза','']});
  for(const t of snapshot?.tasks||[])items.set(t.id,make(t.id,t.name,t.report,t));
  if(!snapshot)for(const r of reports)items.set(r.task,make(r.task,r.title,r));
  for(const c of scenarios){
    const id=String(c.task);
    if(snapshot&&(!items.has(id)||String(c.release||'').trim().toLowerCase()!==snapshot.tag.toLowerCase()))continue;
    if(!items.has(id))items.set(id,make(id,c.taskTitle,null));
    const item=items.get(id);
    if(!item.report&&!snapshot&&!item.steps.length)item.reason[1]=c.release||'Без релиза';
    item.steps.push({...c,platforms:Array.isArray(c.platforms)?c.platforms:[]});
  }
  return [...items.values()].sort((a,b)=>a.reason[0]-b.reason[0]||
    openBugs(pfIssues(b.task||{}))-openBugs(pfIssues(a.task||{}))||b.steps.length-a.steps.length);
}
async function checksPage(nav){
  const [,scope,requested]=location.hash.match(/^#checks(?:\/(all|[1-9]\d{0,9})(?:\/([\w.-]{1,64}))?)?$/)||[];
  const releases=session.releases||[];
  const archive=scope==='all'||['#reports','#regression'].includes(location.hash);
  const rid=archive?null:Number(scope)||session.preferences?.pinned||releases[0]?.id;
  const [groups,scenarios,snapshot]=await Promise.all([api('reports'),api('cases'),rid?api('board/'+rid):null]);
  if(nav!==navigation)return;
  reports=groups;
  const items=checkTasks(snapshot,scenarios);
  const current=rid||'all';
  const options=releases.map(r=>`<option value="${r.id}" ${r.id===rid?'selected':''}>${esc(r.tag)}</option>`).join('');
  document.title='Проверки · '+(snapshot?snapshot.tag+' · ':'')+'Yourgood QA';
  shell('checks',`<div class="checks">
    <div class="check-head">
      <h1>Проверки</h1>
      <label class="tag-picker">${icon(snapshot?'release':'archive')}${esc(snapshot?.tag||'Все материалы')}${icon('down')}
        <select id="check-release" aria-label="Релиз или все материалы">${options}<option value="all" ${!rid?'selected':''}>Все материалы</option></select>
      </label>
      <span class="muted">${snapshot?'Planfix · '+when(snapshot.synced):'Все отчёты и сценарии, включая материалы без релиза'}</span>
      <button class="repeat-list" hidden>${icon('history')}К повтору <b></b></button>
      ${editable()?button('upload','Загрузить отчёт','upload','btn primary'):''}
    </div>
    ${snapshot?.error?`<p class="error">${esc(snapshot.error)} Показаны сохранённые данные.</p>`:''}
    <div class="check-grid">
      <aside class="panel check-index">
        <div class="index-head">
          <div class="between"><h2>Задачи <span id="matches"></span></h2>${snapshot?`<a href="#releases/${rid}">К доске ${icon('board')}</a>`:''}</div>
          ${search('Номер, задача или автор')}
          <div class="index-tabs" aria-label="Материалы">
            <button data-scope="all">Все</button><button data-scope="reports">С отчётом</button><button data-scope="cases">Со сценариями</button>
          </div>
        </div>
        <div id="check-list"></div>
        ${snapshot?`<a class="all-checks" href="#checks/all">${icon('archive')}Все материалы ${icon('next')}</a>`:''}
      </aside>
      <div id="check-detail"></div>
    </div></div>`);
  $('#check-release').onchange=e=>location.hash='#checks/'+e.target.value;
  const index=$('#check-list'),detail=$('#check-detail'),grid=$('.check-grid');
  let filter=location.hash==='#reports'?'reports':location.hash==='#regression'?'cases':'all';
  let selected=items.find(item=>item.id===requested);
  if(selected)grid.classList.add('reading');
  const storageKey='qa.review.v1.'+me.id;
  let marks=new Map();
  try{marks=new Map(JSON.parse(sessionStorage.getItem(storageKey)||'[]'))}catch{}
  const repeatButton=$('.repeat-list');
  function showRepeats(){
    if(!editable())return;
    const rows=[];
    for(const item of items)for(const c of item.steps)for(const platform of ['',...c.platforms]){
      if(marks.get(reviewKey(c,platform))==='repeat')rows.push({item,c,platform})
    }
    repeatButton.hidden=!rows.length;
    $('b',repeatButton).textContent=rows.length;
    repeatButton.onclick=()=>{
      const label=({item,c,platform})=>['№'+item.id,c.release,platformLabel(platform)||'Все платформы',c.id].filter(Boolean).join(' · ');
      modal('К повтору · '+rows.length,`<p class="muted">Ваши отметки по всем задачам ${snapshot?'релиза '+esc(snapshot.tag):'из всех материалов'} в этой вкладке.</p>
        <button class="btn copy-repeat">${icon('reports')}Скопировать список</button>
        <div class="repeat-rows">${rows.map((row,i)=>`<button data-jump="${i}"><span class="muted">${esc(label(row))}</span>
          <strong>${esc(row.c.title)}</strong></button>`).join('')}</div>`,true);
      $('.copy-repeat',dlg).onclick=async()=>{
        const text=rows.map(row=>label(row)+' · '+row.c.title).join('\n');
        try{await navigator.clipboard.writeText(text);toast('Список скопирован')}
        catch{modal('К повтору',`<textarea readonly rows="8">${esc(text)}</textarea>`);$('textarea',dlg).select()}
      };
      $('.repeat-rows',dlg).onclick=e=>{
        const b=e.target.closest('[data-jump]');
        if(!b)return;
        const row=rows[Number(b.dataset.jump)];
        dlg.close();filter='all';$('#query').value='';
        selected=row.item;
        drawList(row);
        openSelected()
      }
    }
  }
  function saveMarks(){
    try{sessionStorage.setItem(storageKey,JSON.stringify([...marks]))}catch{toast('Отметки сохранятся до ухода со страницы')}
    showRepeats()
  }
  function drawList(focus){
    const q=$('#query').value.trim().toLowerCase().replace(/^.*\/task\/|^[№#]\s*/,'');
    const found=items.filter(item=>{
      if(filter==='reports'&&!item.report||filter==='cases'&&!item.steps.length)return false;
      const r=item.report;
      return !q||[item.id,item.name,r?.title,r?.release,r?.author,r?.branch].join(' ').toLowerCase().includes(q);
    });
    for(const b of document.querySelectorAll('[data-scope]'))b.setAttribute('aria-pressed',String(b.dataset.scope===filter));
    $('#matches').textContent=found.length;
    index.innerHTML=found.map(({id,name,reason,steps,report})=>`<button class="check-item" data-id="${esc(id)}">
      <span class="index-caption"><span>№${esc(id)}</span><span class="reason ${reason[2]}">${esc(reason[1])}</span></span>
      <strong>${esc(name)}</strong>
      ${steps.length||report?`<span class="index-caption sources">${steps.length?`${icon('list')}${amount(steps.length,'сценарий','сценария','сценариев')}`:''}${report?`${icon('reports')}v${report.version}`:''}</span>`:''}
      </button>`).join('')||`<p class="index-empty">${items.length?'Нет совпадений':'Пока нет задач'}${q||filter!=='all'?'<button class="text-btn" data-clear>Сбросить</button>':''}</p>`;
    activate(found.includes(selected)?selected:found[0],focus);
  }
  function activate(item,focus){
    for(const b of index.querySelectorAll('.check-item'))b.setAttribute('aria-pressed',String(b.dataset.id===item?.id));
    if(!focus&&item&&item===selected&&$('.check-overview',detail))return;
    selected=item;
    detail.innerHTML='';
    if(!item){
      grid.classList.remove('reading');
      detail.innerHTML=`<div class="panel empty">${icon('search')}<h2>${items.length?'Нет подходящих задач':'Здесь появятся проверки'}</h2>
        ${snapshot?'<a href="#checks/all">Смотреть материалы всех релизов</a>':editable()?'<p class="muted">Загрузите отчёт или подключите релиз в настройках.</p>':''}</div>`;
      return
    }
    const {id,name,report:r,task:t,steps}=item;
    const group=byTask(id);
    const historyLink=group?`<button class="version" data-act="history" data-task="${esc(id)}">${icon('history')}История · ${group.history.length}</button>`:'';
    const bugs=t?openBugs(pfIssues(t)):0;
    detail.innerHTML=`<button class="text-btn check-back">${icon('back')}К списку задач</button>
      <section class="panel check-overview">
        <div class="check-meta"><span>№${esc(id)}</span>${t?`<a href="#releases/${rid}/${id}">Карточка задачи ${icon('next')}</a>`:''}${pfButton(id,'Planfix')}</div>
        <h2>${esc(name)}</h2>
        ${t?`<details class="source-checks" ${steps.length?'':'open'}>
          <summary>${icon('test')}Чек-лист Planfix <b>${t.readiness==='unknown'?'Нет данных':t.total?t.completed+' из '+t.total:'Без тестов'}</b>
            ${t.readiness==='reopened'?'<span class="pf-open">Вернулась в работу</span>':''}
            ${bugs?`<span class="pf-open">${icon('bug')}Открыто · ${bugs}</span>`:''}${arrow}</summary>
          <div class="source-tree">Загружаем пункты…</div></details>`:''}
        <div class="evidence">
          ${icon('reports')}${r?`<strong>Отчёт v${r.version}</strong>${badge(r)}<span>${esc([!t&&r.release,date(r.day),r.author].filter(Boolean).join(' · '))}</span>
          ${historyLink}<a class="btn" target="_blank" rel="noopener" href="${link(r)}">Открыть отчёт ${icon('out')}</a>`:
          `<span>${group?'В этом релизе нет отчёта':'Отчёт пока не загружен'}</span>${historyLink}`}
        </div>
      </section><div id="run"></div>`;
    $('.check-back').onclick=()=>{
      grid.classList.remove('reading');
      history.replaceState(null,'','#checks/'+current);
      window.scrollTo(0,0);$('.check-item[aria-pressed=true]')?.focus()
    };
    if(t){
      const box=$('.source-checks'),tree=$('.source-tree');
      let loaded=false;
      const show=async()=>{
        if(!box.open||loaded)return;
        loaded=true;
        try{
          const data=await api('board/'+rid+'/'+id);
          const task=data.tasks[0];
          if(!tree.isConnected)return;
          if(task.updated!==t.updated){tree.textContent='Данные изменились. Обновите страницу.';return}
          tree.innerHTML=task.readiness==='unknown'?'Обновите данные на доске релиза.':task.checklist?.length?
            planfixRows(task.checklist):'В Planfix нет пунктов для этой задачи.'
        }catch(e){loaded=false;tree.textContent=e.message}
      };
      box.ontoggle=show;show()
    }
    scenarioRunner(item,marks,saveMarks,focus)
  }
  function openSelected(){
    grid.classList.add('reading');
    history.replaceState(null,'','#checks/'+current+'/'+encodeURIComponent(selected.id));
    index.querySelector('[aria-pressed=true]')?.scrollIntoView({block:'nearest'});
    window.scrollTo(0,0)
  }
  $('#query').oninput=()=>drawList();
  $('.index-tabs').onclick=e=>{
    const b=e.target.closest('[data-scope]');
    if(b){filter=b.dataset.scope;drawList()}
  };
  index.onclick=e=>{
    if(e.target.closest('[data-clear]')){filter='all';$('#query').value='';drawList();return}
    const b=e.target.closest('.check-item');
    if(!b)return;
    const item=items.find(i=>i.id===b.dataset.id);
    if(item!==selected)activate(item);
    openSelected()
  };
  showRepeats();
  drawList();
  index.querySelector('[aria-pressed=true]')?.scrollIntoView({block:'nearest'});
  window.scrollTo(0,0)
}
function scenarioRunner(item,marks,saveMarks,focus){
  const host=$('#run'),steps=item.steps;
  if(!steps.length){
    host.innerHTML=`<div class="no-steps">${icon('list')}Для этой задачи пока нет сценариев из отчётов QA.</div>`;
    return
  }
  const devices=[...new Set(steps.flatMap(c=>c.platforms||[]))];
  let platform=focus?.platform||'',mode='all',current=focus?.c;
  const key=c=>reviewKey(c,platform);
  const mark=c=>marks.get(key(c));
  const subset=list=>list.filter(c=>mode==='all'||(mode==='smoke'?c.smoke:mark(c)==='repeat'));
  function draw(){
    const eligible=steps.filter(c=>!platform||c.platforms?.includes(platform));
    const repeat=eligible.filter(c=>mark(c)==='repeat');
    if(mode==='repeat'&&!repeat.length)mode='all';
    const list=subset(eligible);
    if(!list.includes(current))current=list.find(c=>!mark(c))||list[0];
    const i=list.indexOf(current),c=current,done=list.filter(s=>mark(s)==='ok').length;
    const tab=(id,label,n)=>`<button data-mode="${id}" aria-pressed="${mode===id}" ${!n?'disabled':''}>${label} <b>${n}</b></button>`;
    const note=editable()?`<div class="run-note">${icon('user')}Отметки для «${esc(platformLabel(platform)||'Все платформы')}» действуют только в этой вкладке и не влияют на готовность релиза.</div>`:'';
    host.innerHTML=`<section class="panel run-panel">
      <div class="run-tools"><h2>Сценарии</h2>
        <div class="index-tabs">${tab('all','Все',eligible.length)}${tab('smoke','Смоук',eligible.filter(s=>s.smoke).length)}
          ${editable()?tab('repeat','К повтору',repeat.length):''}</div>
        <select aria-label="Платформа" id="device"><option value="">Все платформы</option>
          ${devices.map(p=>`<option value="${esc(p)}" ${p===platform?'selected':''}>${esc(platformLabel(p))}</option>`).join('')}</select>
      </div>
      ${c?`<div class="step-picker">
        <button class="small-btn" aria-label="Предыдущий сценарий" data-step="-1" ${i===0?'disabled':''}>${icon('back')}</button>
        <span>${i+1} из ${list.length}</span>
        <label><strong>${esc(c.title)}</strong>${icon('down')}
          <select id="scenario" aria-label="Выбрать сценарий">${list.map((s,j)=>`<option value="${j}" ${j===i?'selected':''}>${j+1}. ${esc(s.title)}${mark(s)==='repeat'?' · К повтору':mark(s)==='ok'?' · Проверено':''}</option>`).join('')}</select>
        </label>
        <button class="small-btn" aria-label="Следующий сценарий" data-step="1" ${i===list.length-1?'disabled':''}>${icon('next')}</button>
      </div>
      <div class="step-body" aria-live="polite">
        <div class="step-meta">${esc([c.id,c.kind,c.smoke&&'Смоук',!item.task&&(c.release||'Без релиза'),(c.platforms||[]).map(platformLabel).join(', ')].filter(Boolean).join(' · '))}</div>
        ${c.pre?`<h3>Предусловия</h3><p>${esc(c.pre)}</p>`:''}
        <h3>Действия</h3><p>${esc(c.actions||'Не указаны')}</p>
        <div class="expected"><h3>${icon('ok')}Ожидаемый результат</h3><p>${esc(c.expected||'Не указан')}</p></div>
      </div>
      ${editable()?`<div class="mark-tools">
        <span>Проверено <b>${done} из ${list.length}</b></span>
        <button class="btn flag" data-mark="repeat" aria-pressed="${mark(c)==='repeat'}">${icon('history')}К повтору</button>
        <button class="btn primary" data-mark="ok" aria-pressed="${mark(c)==='ok'}">${icon('ok')}${mark(c)==='ok'?'Снять отметку':'Проверено'}</button>
      </div>`:''}`:'<p class="index-empty">Для этой платформы нет сценариев смоук-теста.</p>'}
    </section>${note}`;
    $('#device').onchange=e=>{platform=e.target.value;current=null;mode='all';draw()};
    if(c)$('#scenario').onchange=e=>{current=list[Number(e.target.value)];draw()};
    host.onclick=async e=>{
      const b=e.target.closest('button');
      if(!b||b.disabled)return;
      if(b.dataset.mode){mode=b.dataset.mode;current=null}
      else if(b.dataset.step)current=list[i+Number(b.dataset.step)];
      else if(editable()&&b.dataset.mark){
        if(mark(c)===b.dataset.mark)marks.delete(key(c));
        else{
          marks.set(key(c),b.dataset.mark);
          current=[...list.slice(i+1),...list.slice(0,i)].find(s=>!mark(s))||c
        }
        saveMarks()
      }else return;
      draw();
      const next=['step','mode','mark'].find(k=>b.dataset[k]);
      if(next)$(`[data-${next}="${b.dataset[next]}"]`,host)?.focus({preventScroll:true});
      if(host.getBoundingClientRect().top<0)host.scrollIntoView({block:'start'})
    }
  }
  draw()
}
async function inboxPage(nav,id){
  const data=await api('inbox'+(id?'/'+id:''));
  if(nav!==navigation)return;
  document.title='На разборе · Yourgood QA';
  if(!id){
    const list=data.map(i=>`<a href="/#inbox/${i.id}" class="box between inbox-link">
      <span><b>${esc(i.title)}</b><small>${esc([i.author,when(i.created),i.task&&'№'+i.task,i.tag].filter(Boolean).join(' · '))}</small></span>${icon('next')}</a>`).join('');
    shell('',title('На разборе',data.length)+`<section class="stack inbox-list">${list||'<div class="box empty"><h2>Все отчёты разобраны</h2><p>Новые отчёты с неоднозначной привязкой появятся здесь.</p></div>'}</section>`);
    return
  }
  if(data.status==='published'){location.replace(data.url);return}
  const releases=[...new Map(data.choices.map(c=>[c.rid,c])).values()];
  const options=releases.map(c=>`<option value="${c.rid}">${esc(c.tag)} · №${c.rid}</option>`).join('');
  shell('',`<a href="/#inbox" class="go-back">${icon('back')} На разборе</a>
    <div class="columns inbox-detail">
      <aside class="box stack"><h2>Привязать отчёт</h2>
        <p class="muted">${esc([data.task&&'№'+data.task,data.tag,...data.keywords].filter(Boolean).join(' · ')||'Проверьте название и содержание отчёта.')}</p>
        ${options?`<form class="stack" id="inbox-review">
          <label class="form">Релиз<select required id="inbox-release"><option value="">Выберите релиз</option>${options}</select></label>
          <label class="form">Задача<select required id="inbox-task"></select></label>
          <div id="inbox-info" class="stack"></div>${msg}<button class="btn primary">Привязать отчёт</button>
        </form>`:`<p class="info">Нет подходящих задач. Обновите состав релиза в Planfix и вернитесь к отчёту.</p>`}
      </aside>
      <article class="box md-preview">${renderMarkdown(data.text)}</article>
    </div>`);
  if(!options)return;
  const release=$('#inbox-release'),task=$('#inbox-task'),form=$('#inbox-review'),submit=$('button',form);
  const selected=()=>data.choices.find(c=>c.rid===Number(release.value)&&c.task===task.value);
  task.onchange=()=>{
    const c=selected();
    submit.disabled=!c||c.error;
    $('#inbox-info').innerHTML=!c?'':c.error?'<p class="error">Сначала обновите снимок релиза в QA Hub.</p>':
      `<p>${esc(c.name)}</p>${c.previous?`<a class="text-btn" target="_blank" rel="noopener" href="/reports/${c.task}">Открыть текущий отчёт v${c.version}</a>
      <label class="row"><input type="checkbox" required id="inbox-retest">Подтверждаю новый ретест и публикацию v${c.version+1}</label>`:''}`
  };
  release.onchange=()=>{
    task.innerHTML='<option value="">Выберите задачу</option>'+data.choices.filter(c=>c.rid===Number(release.value))
      .map(c=>`<option value="${c.task}">№${c.task} · ${esc(c.name)}</option>`).join('');
    task.disabled=!release.value;
    task.onchange()
  };
  release.value=data.suggested?.rid||(releases.length===1?releases[0].rid:'');
  release.onchange();
  if(data.suggested){task.value=data.suggested.task;task.onchange()}
  form.onsubmit=async e=>{
    e.preventDefault();e.stopPropagation();
    const c=selected();
    if(!c||submit.disabled)return;
    submit.disabled=true;
    try{
      const result=await api('inbox/'+id,{rid:c.rid,tag:c.tag,task:c.task,name:c.name,previous:c.previous,retest:!!$('#inbox-retest')?.checked});
      if(nav===navigation)location.replace(result.url)
    }catch(err){error(err);submit.disabled=false}
  }
}
function openMenu(b){
  const menu=document.createElement('div');menu.className='menu';
  menu.innerHTML=`${editable()?`<a href="/#inbox">${icon('reports')}На разборе · ${session.inboxCount||0}</a>`:''}<a href="/#settings">${icon('settings')}Настройки</a>${button('password',session.setup?'Задать пароль':'Сменить пароль','user','')}${!session.setup?button('logout','Выйти','logout',''):''}`;
  document.body.append(menu);
  b.setAttribute('aria-expanded','true');
  const rect=b.getBoundingClientRect();
  menu.style.right=Math.max(10,innerWidth-rect.right)+'px';
  menu.style.top=Math.max(6,Math.min(innerHeight-menu.offsetHeight-8,rect.bottom+4))+'px'
}
async function act(b){
  const type=b.dataset.act;
  if(type.startsWith('qa-'))return boardAction(b);
  if(type==='close')dlg.close();
  if(type==='profile')openMenu(b);
  if(type==='history')historyPanel(byTask(b.dataset.task));
  if(type==='upload')showUpload();
  if(type==='codex-key')codexDialog();
  if(type==='codex-disconnect'){
    if(!confirm('Отключить это устройство от QA Hub?'))return;
    await api('codex',{action:'disconnect',id:Number(b.dataset.id)});
    await route();toast('Устройство отключено');return
  }
  if(type==='codex-create'||type==='codex-revoke'){
    b.disabled=true;
    try{
      const data=await api('codex',{action:type==='codex-create'?'create':'revoke'});
      session.codexCreated=data.created||null;
      if(location.hash==='#settings')settings();
      if(!data.token){dlg.close();toast('Ключ Codex отозван');return}
      modal('Ключ для QA Kit',`<p>Сохраните ключ в защищённом хранилище QA Kit. Он показывается один раз. Не отправляйте его в чат.</p>
        <label class="form">X-QA-Codex<input readonly id="codex-token" autocomplete="off"></label>
        <div class="actions">${button('close','Закрыть')}${button('codex-copy','Скопировать ключ','link','btn primary')}</div>`);
      $('#codex-token').value=data.token
    }finally{b.disabled=false}
  }
  if(type==='codex-copy'){
    const field=$('#codex-token');field.select();
    try{await navigator.clipboard.writeText(field.value);b.textContent='Скопировано'}catch{b.textContent='Нажмите Ctrl+C'}
  }
  if(type==='copy'||type==='copy-site'){
    const site=type==='copy-site';
    const url=sharedLink(site?'/':b.dataset.url);
    try{await navigator.clipboard.writeText(url);if(dlg.open){b.innerHTML=icon('ok');setTimeout(()=>b.innerHTML=icon('link'),1800)}else toast(site?'Адрес сервиса скопирован':'Ссылка скопирована')}
    catch{modal(site?'Адрес сервиса':'Ссылка на отчёт',`<input readonly value="${esc(url)}">`);$('input',dlg).select()}
  }
  if(type==='publish'){
    b.disabled=true;
    try{
      await api('publish',{token:staged.token,action:staged.action,confirmed:!!$('#confirmed')?.checked});
      staged=null;dlg.close();await route();toast('Отчёт опубликован')
    }finally{b.disabled=false}
  }
  if(type==='logout'){await api('logout',{});try{sessionStorage.removeItem('qa.review.v1.'+me.id)}catch{}login()}
  if(type==='password')modal('Пароль учётной записи',`<form id="pwd" class="stack"><p>Логин <b>${esc(me.login)}</b></p>
    ${session.setup?'':pwd('Текущий пароль','old')}${pwd('Новый пароль от 10 символов')}${pwd('Повторите пароль','confirm')}
    ${session.codexCreated||session.codexDevices?.length?'<p class="info">Смена пароля отключит все устройства Codex.</p>':''}
    ${msg}<button class="btn primary">Сохранить пароль</button></form>`);
  if(type==='invite')person();
  if(type==='revoke'){await api('invitations',{revoke:Number(b.dataset.uid)});await route();toast('Приглашение отозвано')}
  if(type==='invite-copy'){
    const field=$('#invite-link');field.select();
    try{await navigator.clipboard.writeText(field.value);b.textContent='Скопировано'}catch{b.textContent='Нажмите Ctrl+C'}
  }
  if(type==='edit')person(people.find(p=>p.id===Number(b.dataset.uid)))
  if(type==='remove-member')confirmRemoval(people.find(p=>p.id===Number(b.dataset.uid)));
  if(type==='confirm-removal'){
    const {id,login}=people.find(p=>p.id===Number(b.dataset.uid));
    b.disabled=true;
    try{
      await api('users/delete',{id,login,confirmed:true});
      dlg.close();await route();toast('Пользователь @'+login+' удалён')
    }finally{b.disabled=false}
  }
}
document.addEventListener('click',e=>{
  const b=e.target.closest('[data-act]');
  const again=$('.menu')&&b?.dataset.act==='profile';
  dismissMenu();
  if(b&&!again)act(b).catch(error);
});
document.addEventListener('keydown',e=>{if(e.key==='Escape')dismissMenu()});
window.addEventListener('resize',dismissMenu);
window.addEventListener('scroll',dismissMenu);
document.addEventListener('submit',async e=>{
  e.preventDefault();const f=e.target, values=Object.fromEntries(new FormData(f)), submit=$('button:not([type=button])',f);
  submit.disabled=true;
  try{
    if(f.id==='login')await api('login',values);
    if(f.id==='prefs')await api('profile',{name:values.name,pinned:Number(values.pinned)||null,compact:!!values.compact});
    if(f.id==='release-sync')return await boardSubmit(f,values);
    if(f.id==='join'){
      if(values.password!==values.confirm)throw Error('Пароли не совпадают.');
      await api('join',{token:location.hash.slice(6),password:values.password});
      history.replaceState(null,'','/');await route();return
    }
    if(f.id==='person'){
      if(!values.uid){
        const created=await api('invitations',values);
        await route();
        modal('Приглашение создано',`<p>Скопируйте ссылку для ${esc(values.name)}. Она показывается один раз и действует сутки.</p>
          <input readonly aria-label="Ссылка" id="invite-link" value="${esc(created.url)}">
          ${!session.external?'<div class="info">Локальная ссылка работает только на этом ПК.</div>':''}
          ${button('invite-copy','Скопировать ссылку','link','btn primary')}`);return
      }
      await api('users',{id:Number(values.uid),role:values.role,password:values.password})
    }
    if(f.id==='pwd'){
      if(values.password!==values.confirm)throw Error('Пароли не совпадают.');
      await api('password',values)
    }
    dlg.close();await route();
    if(f.id!=='login')toast('Изменения сохранены')
  }catch(e){error(e)}finally{submit.disabled=false}
});
let navigation=0;
async function route(){
  const nav=++navigation;clearTimeout(refreshTimer);
  dismissMenu();dlg.close();
  try{
    if(location.hash.startsWith('#join='))return join();
    const account=await api('me');
    if(nav!==navigation)return;
    session=account;me=session.user;
    if(location.pathname==='/'){
      const inbox=location.hash.match(/^#inbox(?:\/([1-9]\d{0,15}))?$/);
      if(inbox)return await inboxPage(nav,inbox[1]);
      if(location.hash.startsWith('#codex='))return pairPage(nav);
      if(location.hash==='#settings'){
        people=me.role==='admin'?await api('users'):[];
        invites=me.role==='admin'?await api('invitations'):[];
        document.title='Настройки · Yourgood QA';settings();watchRefresh(session.sync);return
      }
      if(location.hash.startsWith('#releases')||location.hash.startsWith('#bugs')||location.hash.startsWith('#pfbugs')||
         (!location.hash && (session.releases?.length||session.connected))){
        await releasePage(nav);return
      }
      await checksPage(nav)
    }else{
      const result=await api('reports');if(nav!==navigation)return;
      reports=result;await viewer()
    }
  }catch(e){
    if(nav===navigation&&!$('#login'))app.innerHTML=`<div class="empty"><h2>Не удалось открыть страницу</h2><p>${esc(e.message)}</p><a href="/">На главную</a></div>`
  }
}
window.addEventListener('hashchange',route);
window.addEventListener('pageshow',e=>{if(e.persisted)route()});
route();
