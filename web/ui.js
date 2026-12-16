'use strict';
const $ = (s, root=document)=>root.querySelector(s);
const app=$('#app'), dlg=$('#dialog');
const paths={
  inbox:'M3 14 6 4h12l3 10v6H3zM3 14h5l2 3h4l2-3h5',
  paperclip:'M21 11 11 21a6 6 0 0 1-8.5-8.5L13 2a4 4 0 0 1 5.7 5.7L8.5 18a2 2 0 0 1-2.9-2.9L15 5.7',
  copy:'M8 8h12v13H8zM15 5V3H3v13h2',
  taskbook:'M7 5H5a2 2 0 0 0-2 2v12a2 2 0 0 0 2 2h14a2 2 0 0 0 2-2V7a2 2 0 0 0-2-2h-2M8 3h8v4H8zM8 13l3 3 5-6',
  bell:'M18 9a6 6 0 0 0-12 0c0 6-2.5 6-2.5 8h17C20.5 15 18 15 18 9M10 20a2.3 2.3 0 0 0 4 0',
  flag:'M5 21V4q3-2 7 0t7 0v10q-3 2-7 0t-7 0',
  chart:'M3 3v18h18M7 15l5-6 4 3 5-8',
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
const badge=r=>`<span class="pill ${r.verdict||''}" title="${esc(r.decision)}">${['ok','fix'].includes(r.verdict)?icon(r.verdict):''}${verdicts[r.verdict]||verdicts.other}</span>`;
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
let session, me, people=[], invites=[], staged, showTimer;
function toast(text){
  const el=$('#toast'); el.hidden=false; el.textContent=text;
  clearTimeout(showTimer); showTimer=setTimeout(()=>el.hidden=true,3400);
}
async function api(path,data,extra={}){
  const opts=data===undefined?{headers:extra}:{method:'POST',headers:{'X-QA':'1','Content-Type':'application/json',...extra},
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
  stopLive();
  clearTimeout(refreshTimer);
  dlg.close(); dismissMenu();
  app.innerHTML=`<div class="sign"><form class="box stack" id="login">${brand}<h2>Вход в сервис</h2>
  <label class="form">Логин<input name="login" required autocomplete="username" autofocus></label>
  <label class="form">Пароль<input type="password" name="password" required autocomplete="current-password"></label>
  ${msg}<button class="btn primary">Войти</button></form></div>`
}
function shell(tab,content){
  const suffix=tab==='board'&&board?.id?'/'+board.id:'';
  const entries=[];
  if(editable())entries.push(['taskbook','Дашборд','/#taskbook']);
  entries.push(['board','Релизы','/#releases'+suffix]);
  if(editable())entries.push(['inbox','На разборе','/#inbox']);
  entries.push(['settings','Настройки','/#settings']);
  const pending=Number(session.inboxCount)||0;
  const inboxBadge=pending?`<span class="inbox-badge" aria-label="Отчётов на разборе · ${pending}">${pending>99?'99+':pending}</span>`:'';
  app.innerHTML=`<header class="top"><div class="wrap">${brand}<nav aria-label="Разделы">${entries.map(([key,label,url])=>`<a ${key===tab?'aria-current="page"':''} href="${url}">${icon(key)}${label}${key==='inbox'?inboxBadge:''}</a>`).join('')}</nav>
  <button class="user" data-act="profile" aria-label="Профиль · ${esc(me.name)}" aria-expanded="false">${avatar(me.name)}<span class="label">${esc(me.name)}</span>${icon('down')}</button>
  </div></header><main class="wrap">${content}</main>`
  taskbookBadge(session.unread||0);
  watchTaskbook()
}
const title=(text,count='',action='')=>`<div class="between title"><div class="section-name"><h1>${text}</h1>${count!==''?`<span class="count">${count}</span>`:''}</div>${action}</div>`;
const search=label=>`<label class="field">${icon('search')}<input type="search" id="query" aria-label="${label}" placeholder="${label}"></label>`;
function historyPanel(r){
  modal('История отчёта',`<div><p class="muted">№${r.task}</p><h2>${esc(r.title)}</h2></div>
   <div class="between">${badge(r)}<span class="muted">${r.checks||0} критериев</span></div>
   <dl><dt>Баги задачи</dt><dd>${r.bugs??'—'}</dd><dt>Попутные находки</dt><dd>${r.side??'—'}</dd><dt>Технические замечания</dt><dd>${r.technical??'—'}</dd>
   <dt>Ветка</dt><dd>${esc(r.branch||'—')}</dd><dt>Сборка</dt><dd>${esc(r.frontend?.slice(0,10)||'—')}</dd>
   <dt>Дата проверки</dt><dd>${date(r.day)}</dd>
   <dt>Релиз в отчёте</dt><dd>${esc(r.release||'Нет данных')}</dd></dl>
   ${pf(r.task)?`<a class="btn" rel="noopener noreferrer" target="_blank" href="${pf(r.task)}">${icon('out')}Задача в Planfix</a>`:''}
   <div>${r.history.map((v,i)=>`<div class="between history"><div><a class="name" href="${link(v)}">v${v.version}${v.rev>1?' · редакция '+v.rev:''}${i?'':' · текущая'}</a>
     <div class="light">${date(v.day)} · ${esc(v.author)} · ${size(v.size)}</div></div>
     <div class="row"><button data-act="copy" data-url="${link(v)}" class="small-btn" aria-label="Скопировать ссылку" title="Копировать ссылку">${icon('link')}</button>
     <a class="small-btn" href="/file/${v.id}/download" aria-label="Скачать v${v.version}" title="Скачать исходный файл">${icon('download')}</a></div></div>`).join('')}</div>`,true)
}
async function viewer(nav){
  const [, ,task,v,rev]=location.pathname.split('/');
  const history=await api('report-history/'+task);
  if(nav!==navigation)return;
  const group={...history[0],history};
  const r=group?.history.find(x=>(!v||v==='v'+x.version)&&(!rev||rev==='r'+x.rev));
  if(!r){app.innerHTML=`<div class="empty"><h2>Отчёт не найден</h2><a href="/#releases">К релизам</a></div>`;return}
  const release=session.releases?.find(row=>row.tag===r.release);
  const back=release?'/#releases/'+release.id+'/'+task:'/#releases';
  document.title='№'+task+' · v'+r.version+' · Yourgood QA';
  app.innerHTML=`<div class="viewer"><div class="trail"><a class="btn" href="${back}" aria-label="К релизу">${icon('back')}<span>${release?'К задаче':'К релизам'}</span></a>
    <button class="version" data-act="history" data-task="${task}">${icon('history')}№${task} · v${r.version}${r.rev>1?' / '+r.rev:''}</button>
    <span class="current">${esc(r.title)}</span>
    <button data-act="copy" data-url="${link(r)}" class="btn" aria-label="Скопировать ссылку">${icon('link')}<span>Ссылка</span></button>
    <a href="/api${link(r)}.md" download="${task}-v${r.version}.md" class="btn" aria-label="Скачать отчёт">${icon('download')}<span>Скачать</span></a></div>
    <div class="reading-area"><article class="md-preview">Загрузка…</article></div>
    </div>`;
  $('[data-act=history]').onclick=()=>historyPanel(group);
  const article=$('.md-preview');
  if(r.format==='md'){
    const view=await api('report-view/'+r.id);
    if(article.isConnected)article.innerHTML=reportView(view);
    return
  }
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
      ${!pending&&p.active&&p.role!=='viewer'?employeeLink(p):''}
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
  const current=$('.settings-page')?.dataset;
  const sections=[['profile','Профиль'],['connections','Подключения']];
  if(me.role==='admin')sections.push(['team','Команда']);
  const profile=`<section id="settings-profile" class="box account-box">
    <div class="between wrapline account-head">
      <div class="profile">${avatar(me.name)}<div class="account">
        <h2>${esc(me.name)}</h2><p class="muted">@${esc(me.login)} · ${names[me.role]}</p>
      </div></div>
      ${button('password',session.setup?'Задать пароль':'Сменить пароль',null,'text-btn')}
    </div>
    ${profileFields()}
  </section>`;
  const connections=`<section id="settings-connections" class="settings-stack" hidden>
    <div class="box connection">
      <div class="between"><div><h3>Адрес сервиса</h3><span class="muted">${esc(sharedLink('/'))}</span></div>
        ${button('copy-site','Скопировать адрес','link','small-btn')}</div>
      ${!session.setup&&editable()?`<div class="between"><div><h3>QA Kit</h3>
        <span class="muted">${session.codexDevices?.length?'Устройств · '+session.codexDevices.length:session.codexCreated?'Ключ активен':'Нет подключений'}</span></div>
        ${button('codex-key','Управление',null,'text-btn')}</div>`:''}
    </div>
    ${planfixSettings()}
  </section>`;
  const team=me.role==='admin'?`<section id="settings-team" class="box people" hidden>
    <div class="between wrapline"><h2>Пользователи · ${people.length}</h2>${session.setup?'':button('invite','Пригласить','add','btn primary')}</div>
    <p class="muted">Участники видят все подключённые релизы, отчёты и вложения.</p>
    ${session.setup?'<p class="info">Задайте пароль владельца, чтобы приглашать коллег.</p>':''}
    ${people.map(p=>memberRow(p)).join('')}
    ${invites.map(p=>memberRow(p,true)).join('')}
  </section>`:'';
  shell('settings',`<div class="settings-page" data-owner="${me.id}">${title('Настройки')}
    <div class="settings-tabs" role="group" aria-label="Раздел настроек">
      ${sections.map(([id,name])=>`<button type="button" data-section="${id}" aria-controls="settings-${id}">${name}</button>`).join('')}
    </div>${profile}${connections}${team}</div>`);
  const page=$('.settings-page');
  const show=section=>{
    page.dataset.section=section;
    for(const tab of page.querySelectorAll('.settings-tabs button')){
      const active=tab.dataset.section===section;
      tab.setAttribute('aria-pressed',String(active));
      $('#settings-'+tab.dataset.section).hidden=!active
    }
  };
  for(const tab of page.querySelectorAll('.settings-tabs button'))tab.onclick=()=>show(tab.dataset.section);
  show(current?.owner===String(me.id)&&sections.some(([id])=>id===current.section)?current.section:'profile')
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
  ${roleSelect(p?p.role:'viewer')}<p class="muted">Наблюдатель видит релизы, задачи, отчёты и сохранённые регрессы. Тестировщик может подписываться на задачи, работать с дашбордом и публиковать результаты. Администратор управляет доступом и правит любые отчёты.</p>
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
const arrow=`<span class="disclosure">${icon('down')}</span>`;

async function inboxPage(nav,id){
  const data=await api('inbox'+(id?'/'+id:''));
  if(nav!==navigation)return;
  document.title='На разборе · Yourgood QA';
  if(!id){
    const list=data.map(i=>`<a href="/#inbox/${i.id}" class="box between inbox-link">
      <span><b>${esc(i.title)}</b><small>${esc([i.author,when(i.created),i.task&&'№'+i.task,i.tag].filter(Boolean).join(' · '))}</small></span>${icon('next')}</a>`).join('');
    session.inboxCount=data.length;
    shell('inbox',title('На разборе',data.length)+`<section class="stack inbox-list">${list||'<div class="box empty"><h2>Все отчёты разобраны</h2><p>Новые отчёты с неоднозначной привязкой появятся здесь.</p></div>'}</section>`);
    return
  }
  if(data.status==='published'){location.replace(data.url);return}
  const releases=[...new Map(data.choices.map(c=>[c.rid,c])).values()];
  const options=releases.map(c=>`<option value="${c.rid}">${esc(c.tag)} · №${c.rid}</option>`).join('');
  shell('inbox',`<a href="/#inbox" class="go-back">${icon('back')} На разборе</a>
    <div class="columns inbox-detail">
      <aside class="box stack"><h2>Привязать отчёт</h2>
        <p class="muted">${esc([data.task&&'№'+data.task,data.tag,...data.keywords].filter(Boolean).join(' · ')||'Проверьте название и содержание отчёта.')}</p>
        ${options?`<form class="stack" id="inbox-review">
          <label class="form">Релиз<select required id="inbox-release"><option value="">Выберите релиз</option>${options}</select></label>
          <label class="form">Задача<select required id="inbox-task"></select></label>
          <div id="inbox-info" class="stack"></div>${msg}<button class="btn primary">Привязать отчёт</button>
        </form>`:`<p class="info">Нет подходящих задач. Обновите состав релиза в Planfix и вернитесь к отчёту.</p>`}
      </aside>
      <article class="box md-preview">${data.view?reportView(data.view):renderMarkdown(data.text)}</article>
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
  menu.innerHTML=`<a href="/#settings">${icon('settings')}Настройки</a>${!session.setup?button('logout','Выйти','logout',''):''}`;
  document.body.append(menu);
  b.setAttribute('aria-expanded','true');
  const rect=b.getBoundingClientRect();
  menu.style.right=Math.max(10,innerWidth-rect.right)+'px';
  menu.style.top=Math.max(6,Math.min(innerHeight-menu.offsetHeight-8,rect.bottom+4))+'px'
}
async function act(b){
  const type=b.dataset.act;
  if(type.startsWith('book-'))return taskbookAction(b);
  if(type.startsWith('qa-'))return boardAction(b);
  if(type==='close')dlg.close();
  if(type==='profile')openMenu(b);
  if(type==='planfix-copy')return copyIssue(b);
  if(type==='copy-screenshot')return copyScreenshot(b);
  if(type==='media-archive'){
    const files=[...b.closest('.issue-assets').querySelectorAll('a[download]')].map(a=>({url:a.getAttribute('href')}));
    return downloadArchive(b,b.dataset.prefix,files,toast)
  }
  if(type==='employee')return employeeDialog(people.find(p=>p.id===Number(b.dataset.uid)));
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
  if(type==='logout'){await api('logout',{});login()}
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
    if(f.id==='prefs')await api('profile',{name:values.name,pinned:Number(values.pinned)||null,compact:!!values.compact,
      ...(editable()&&session.autoFollow?.employee?{employee:session.autoFollow.employee,autoSubscribe:!!values.autoSubscribe}:{})});
    if(f.id==='employee-link'){
      const employee=values.employee==='custom'?'user:'+values.number.trim().replace(/^user:/,''):values.employee||null;
      await api('planfix/accounts',{id:Number(f.dataset.uid),previous:f.dataset.previous||null,employee})
    }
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
  const nav=++navigation;clearTimeout(refreshTimer);clearTimeout(bookTimer);clearTimeout(bookSyncTimer);
  dismissMenu();dlg.close();
  try{
    if(location.hash.startsWith('#join=')){stopLive();return join()}
    const previous=session;
    const account=await api('me',undefined,previous?.directoryStamp?{'X-QA-Directory':previous.directoryStamp}:{});
    if(nav!==navigation)return;
    if(account.releases===null&&account.directoryStamp===previous?.directoryStamp)account.releases=previous.releases;
    session=account;me=session.user;
    startLive();
    if(location.pathname==='/'){
      const home=!location.hash||['#taskbook','#dashboard'].includes(location.hash);
      if(!editable()&&(home||/^#(?:inbox|codex=|taskbook|dashboard)/.test(location.hash))){
        history.replaceState(null,'','/#releases');
        return await releasePage(nav)
      }
      if(home)return await taskbookPage(nav);
      const qualityRoute=location.hash.match(/^#(quality|changes)\/([1-9]\d{0,9})(?:\?([^#]*))?$/);
      if(qualityRoute)return await qualityPage(nav,qualityRoute);
      const inbox=location.hash.match(/^#inbox(?:\/([1-9]\d{0,15}))?$/);
      if(inbox)return await inboxPage(nav,inbox[1]);
      if(location.hash.startsWith('#codex='))return pairPage(nav);
      if(location.hash==='#settings'){
        const [members,pending]=me.role==='admin'?await Promise.all([api('users'),api('invitations')]):[[],[]];
        if(nav!==navigation||!me)return;
        people=members;
        invites=pending;
        document.title='Настройки · Yourgood QA';settings();watchRefresh(session.sync);return
      }
      const legacy=location.hash.match(/^#checks(?:\/(all|\d+)(?:\/(\d+))?)?$/);
      if(legacy||['#reports','#regression'].includes(location.hash)){
        const [,rid,id]=legacy||[];
        if(id&&rid==='all'){location.replace('/reports/'+id);return}
        const target=rid&&session.releases?.some(r=>String(r.id)===rid)?'/'+rid+(id?'/'+id:''):'';
        history.replaceState(null,'','#releases'+target)
      }
      await releasePage(nav)
    }else{
      await viewer(nav)
    }
  }catch(e){
    if(nav===navigation&&!$('#login'))app.innerHTML=`<div class="empty"><h2>Не удалось открыть страницу</h2><p>${esc(e.message)}</p><a href="/">На главную</a></div>`
  }
}
window.addEventListener('hashchange',route);
window.addEventListener('pageshow',e=>{if(e.persisted)route()});
route();
