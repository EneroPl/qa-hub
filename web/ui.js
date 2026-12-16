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
let session, me, reports=[], people=[], invites=[], cases=[], active, staged, showTimer, sortKey='day', order=-1;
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
dlg.addEventListener('click',e=>{if(e.target===dlg&&e.clientX<dlg.getBoundingClientRect().left)dlg.close()});
dlg.onclose=()=>{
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
  const entries=[['board','Релизы','/#releases'],['reports','Отчёты','/#reports'],['test','Регресс','/#regression'],['settings','Настройки','/#settings']];
  app.innerHTML=`<header class="top"><div class="wrap">${brand}<nav aria-label="Разделы">${entries.map(([key,label,url])=>`<a ${key===tab?'aria-current="page"':''} href="${url}">${icon(key)}${label}</a>`).join('')}</nav>
  <button class="user" data-act="profile" aria-label="Профиль · ${esc(me.name)}" aria-expanded="false">${avatar(me.name)}<span class="label">${esc(me.name)}</span>${icon('down')}</button>
  </div></header><main class="wrap">${content}</main>`
}
const title=(text,count='',action='')=>`<div class="between title"><div class="section-name"><h1>${text}</h1>${count!==''?`<span class="count">${count}</span>`:''}</div>${action}</div>`;
function select(id,label,options,symbol){
  return `<label class="choose">${icon(symbol)}<span>${label}</span>${icon('down')}<select id="${id}" aria-label="${label}"><option value="">${label}</option>${Object.entries(options).map(([k,v])=>`<option value="${esc(k)}">${esc(v)}</option>`).join('')}</select></label>`
}
const search=label=>`<label class="field">${icon('search')}<input type="search" id="query" aria-label="${label}" placeholder="${label}"></label>`;
function filters(redraw){
  $('#query').oninput=redraw;
  document.querySelectorAll('.choose select').forEach(el=>el.onchange=()=>{
    el.parentElement.classList.toggle('on',!!el.value);
    $('span',el.parentElement).textContent=el.selectedOptions[0].text;redraw()
  })
}
const choices=values=>Object.fromEntries([...new Set(values)].map(a=>[a,a]));
function catalog(){
  const upload=me.role==='viewer'?'':`<button class="btn primary" data-act="upload">${icon('upload')}<span>Загрузить<span class="long"> отчёт</span></span></button>`;
  shell('reports',title('Отчёты',reports.length,upload)+`<section class="panel">
    <div class="tools">${search('Номер или название задачи')}
    ${select('verdict','Все вердикты',verdicts,'filters')}
    ${select('release','Все релизы',choices(reports.map(x=>x.release||'Без релиза')),'release')}
    ${select('author','Все авторы',choices(reports.map(x=>x.author)),'user')}</div>
    <div id="results"></div></section>`);
  filters(drawReports);drawReports()
}
function drawReports(){
  const q=$('#query').value.trim().toLowerCase().replace(/^.*\/task\/|^№\s*/,'');
  const list=reports.filter(r=>(r.task+' '+r.title+' '+r.branch).toLowerCase().includes(q)
    &&(!$('#verdict').value||r.verdict===$('#verdict').value)
    &&(!$('#release').value||(r.release||'Без релиза')===$('#release').value)
    &&(!$('#author').value||r.author===$('#author').value));
  list.sort((a,b)=>order*String(a[sortKey]??'').localeCompare(String(b[sortKey]??''),'ru',{numeric:true}));
  const rows=list.map(r=>`<tr data-open="${r.task}">
    <td><div class="row task"><span class="doc">${icon('reports')}</span><div>
    <a class="name" href="/reports/${r.task}">${esc(r.title)}</a>
    <div class="meta">${pf(r.task)?`<a href="${pf(r.task)}" target="_blank" rel="noopener noreferrer" title="Открыть в Planfix">№${r.task}</a>`:esc(r.task)}
    <i></i><button class="version" data-act="history" data-task="${r.task}" title="История версий">${icon('history')}v${r.version}</button></div></div></div></td>
    <td class="release">${esc(r.release||'—')}</td><td class="status">${badge(r)}</td>
    <td class="bugs"><span class="num ${!r.bugs?'zero':''}" title="Баги задачи · попутно ${r.side||0} · технических замечаний ${r.technical||0}">${r.bugs??'—'}</span></td>
    <td class="hide-md"><div class="owner" title="${esc(r.author)}">${icon(r.uid?'user':'archive')}${esc(r.author)}</div></td>
    <td class="day">${date(r.day)}</td>
    <td><button class="small-btn" data-task="${r.task}" data-act="menu" aria-label="Действия с отчётом №${r.task}">${icon('more')}</button></td></tr>`).join('');
  const heading=(key,label)=>`<button class="sort" data-act="sort" data-key="${key}">${label}${sortKey===key?icon(order>0?'asc':'desc'):''}</button>`;
  const all=list.flatMap(r=>r.history);
  $('#results').innerHTML=(rows?`<table class="reports"><thead><tr>
    <th class="titlecol">${heading('title','Задача')}</th><th>Релиз Planfix</th><th>Вердикт QA</th><th>${heading('bugs','Баги')}</th><th class="hide-md">Загрузил</th><th>${heading('day','Проверка')}</th><th class="end"></th>
    </tr></thead><tbody>${rows}</tbody></table>`:`<div class="empty">${icon('search')}<h3>${reports.length?'Ничего не найдено':'Здесь пока нет отчётов'}</h3>${reports.length?button('reset','Сбросить фильтры','','text-btn'):''}</div>`)+
    `<div class="foot" aria-live="polite"><span>Показано ${list.length} из ${reports.length}</span><span>${icon('db')}Файлов с учётом версий · ${all.length}　 ${size(all.reduce((n,x)=>n+x.size,0))}</span></div>`
}
function historyPanel(r){
  modal('История отчёта',`<div><p class="muted">№${r.task}</p><h2>${esc(r.title)}</h2></div>
   <div class="between">${badge(r)}<span class="muted">${r.checks||0} критериев</span></div>
   <dl><dt>Баги задачи</dt><dd>${r.bugs??'—'}</dd><dt>Попутные находки</dt><dd>${r.side??'—'}</dd><dt>Технические замечания</dt><dd>${r.technical??'—'}</dd>
   <dt>Ветка</dt><dd>${esc(r.branch||'—')}</dd><dt>Сборка</dt><dd>${esc(r.frontend?.slice(0,10)||'—')}</dd>
   <dt>Статус в отчёте${r.asof?' от '+esc(r.asof):''}</dt><dd>${esc(r.status||'Нет данных')}</dd>
   <dt>Релиз в отчёте</dt><dd>${esc(r.release||'Нет данных')}</dd></dl>
   ${pf(r.task)?`<a class="btn" rel="noopener noreferrer" target="_blank" href="${pf(r.task)}">${icon('out')}Задача в Planfix</a>`:''}
   <div>${r.history.map((v,i)=>`<div class="between history"><div><a class="name" href="${link(v)}">v${v.version}${v.rev>1?' · редакция '+v.rev:''}${i?'':' · текущая'}</a>
     <div class="light">${v.legacy?'Архив':date(v.day)} · ${esc(v.author)} · ${size(v.size)}</div></div>
     <div class="row"><button data-act="copy" data-url="${link(v)}" class="small-btn" aria-label="Скопировать ссылку" title="Копировать ссылку">${icon('link')}</button>
     <a class="small-btn" href="/file/${v.id}/download" aria-label="Скачать v${v.version}" title="Скачать HTML">${icon('download')}</a></div></div>`).join('')}</div>`,true)
}
function viewer(){
  const [, ,task,v,rev]=location.pathname.split('/');
  const group=byTask(task);
  const r=group?.history.find(x=>(!v||v==='v'+x.version)&&(!rev||rev==='r'+x.rev));
  if(!r){app.innerHTML=`<div class="empty"><h2>Отчёт не найден</h2><a href="/#reports">К отчётам</a></div>`;return}
  document.title='№'+task+' · v'+r.version+' · Yourgood QA';
  app.innerHTML=`<div class="viewer"><div class="trail"><a class="btn" href="/#reports" aria-label="К отчётам">${icon('back')}<span>Отчёты</span></a>
    <button class="version" data-act="history" data-task="${task}">${icon('history')}№${task} · v${r.version}${r.rev>1?' / '+r.rev:''}</button>
    <span class="current">${esc(group.title)}</span>
    <button data-act="copy" data-url="${link(r)}" class="btn" aria-label="Скопировать ссылку">${icon('link')}<span>Ссылка</span></button>
    <a href="/file/${r.id}/download" class="btn" aria-label="Скачать отчёт">${icon('download')}<span>Скачать</span></a></div>
    ${r.legacy?'<div class="info">Архивный формат. Для этой версии интерактивные функции отключены.</div>':''}
    <iframe title="Отчёт QA" sandbox="allow-scripts allow-downloads allow-popups allow-modals" allow="clipboard-write" referrerpolicy="no-referrer" src="/file/${r.id}/view"></iframe></div>`
}

function showUpload(){
  modal('Загрузить отчёт',`<label for="file" class="drop">${icon('upload')}<h3>Перетащите HTML сюда</h3>
  <span class="text-btn">или выберите файл</span></label><input type="file" id="file" accept=".html,text/html">
  <span class="muted">Один отчёт из генератора QA до 64 МиБ. Например, 100001-Report-v1.html.</span>${msg}`);
  const drop=$('.drop',dlg);
  drop.ondragover=e=>{e.preventDefault();drop.classList.add('hover')};
  drop.ondragleave=()=>drop.classList.remove('hover');
  drop.ondrop=e=>{e.preventDefault();preview(e.dataTransfer.files[0]).catch(error)};
  $('#file').onchange=e=>preview(e.target.files[0]).catch(error)
}
async function preview(file){
  if(!file)return;
  if(file.size>64*1048576)throw Error('Файл больше 64 МиБ.');
  modal('Проверка файла',`<p>${esc(file.name)} · ${size(file.size)}</p>${msg}`);
  const holder=$('.inside',dlg);
  const r=await api('preview',file,{'X-Report-Name':encodeURIComponent(file.name),'Content-Type':'application/octet-stream'});
  if(!dlg.open||!holder.isConnected){if(r.action!=='duplicate')await api('cancel',{token:r.token});return}
  staged=r;
  const notes={new:'Первая публикация этой задачи в каталоге.',duplicate:'Этот файл уже есть в каталоге. Дубликат не будет создан.',revision:'Изменился файл той же версии. Предыдущая редакция останется в истории.',retest:'Этот файл создаст новую версию после ретеста.'};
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
    ${editable||pending?`<button class="text-btn" data-act="${pending?'revoke':'edit'}" data-uid="${p.id}">${pending?'Отозвать':'Изменить'}</button>`:''}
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
function person(p){
  modal(p?'Изменить пользователя':'Пригласить коллегу',`<form id="person" class="stack">
  ${p?`<b>${esc(p.name)} · @${esc(p.login)}</b><input type="hidden" name="id" value="${p.id}">`:
  '<label class="form">Имя<input name="name" maxlength="60" required></label><label class="form">Логин<input name="login" autocomplete="off" maxlength="40" required></label>'}
  ${roleSelect(p?p.role:'viewer')}<p class="muted">Наблюдатель читает отчёты. Тестировщик может публиковать проверки. Администратор управляет доступом и правит любые отчёты.</p>
  ${p?pwd('Новый пароль, если требуется','password',false):'<p class="info">Одноразовая ссылка действует 24 часа. Получатель задаст пароль самостоятельно.'+(session.external?'':' Сейчас ссылка работает только на этом ПК.')+'</p>'}
  ${p?`<label class="row"><input type="checkbox" name="active" ${p.active?'checked':''}>Доступ разрешён</label>`:''}
  ${msg}<div class="actions">${button('close','Отмена')}<button class="btn primary">${p?'Сохранить':'Создать ссылку'}</button></div></form>`)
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
const checksCount=n=>amount(n,'проверка','проверки','проверок');
const arrow=`<span class="disclosure">${icon('down')}</span>`;
function caseRow(c,i){
  return `<details class="case">
    <summary><span class="case-index">${i+1}</span><span>${esc(c.title)}</span>${arrow}</summary>
    <div class="case-body">
      <p class="muted">${esc([c.id,c.kind].filter(Boolean).join(' · '))}</p>
      ${c.pre?`<h3>Предусловия</h3><p>${esc(c.pre)}</p>`:''}
      <h3>Действия</h3><p>${esc(c.actions)}</p>
      <h3>Ожидаемый результат</h3><p>${esc(c.expected)}</p>
    </div>
  </details>`
}
function taskGroup(items){
  const c=items[0];
  return `<details class="reg-task">
    <summary>${arrow}<span class="task-heading"><span class="task-id">№${esc(c.task)}</span> ${esc(c.taskTitle)}</span>
      <span class="reg-total">${checksCount(items.length)}</span>
      <a class="report-link" href="/reports/${encodeURIComponent(c.task)}" target="_blank" rel="noopener" aria-label="Отчёт по задаче №${esc(c.task)}">Отчёт ${icon('out')}</a>
    </summary>
    <div class="case-list">${items.map(caseRow).join('')}</div>
  </details>`
}
function regression(){
  const byRelease=new Map();
  for(const c of cases){
    const release=String(c.release??'').trim(), task=String(c.task);
    if(!byRelease.has(release))byRelease.set(release,{release,tasks:new Map(),total:0});
    const group=byRelease.get(release);
    if(!group.tasks.has(task))group.tasks.set(task,[]);
    group.tasks.get(task).push(c);
    group.total++
  }
  const groups=[...byRelease.values()].sort((a,b)=>b.release.localeCompare(a.release,'ru',{numeric:true}));
  const options=Object.fromEntries(groups.map(({release},i)=>[String(i),release||'Без релиза']));
  const filter=groups.length?select('reg-release','Все релизы',options,'release'):'';
  const sections=groups.map(({release,tasks,total},i)=>`
    <details class="panel reg-release" ${i===0?'open':''}>
      <summary>
        <span class="reg-icon">${icon('release')}</span>
        <span class="reg-heading">${release?'Релиз '+esc(release):'Без релиза'}</span>
        <span class="reg-total">${amount(tasks.size,'задача','задачи','задач')} · ${checksCount(total)}</span>
        ${arrow}
      </summary>
      ${[...tasks.values()].map(taskGroup).join('')}
    </details>`).join('');
  shell('test',`<div class="regression">${title('Регресс','',filter)}
    <div class="reg-groups">${sections||'<div class="panel empty">Пока нет проверок для регресса</div>'}</div>
  </div>`);
  const picker=$('#reg-release');
  if(!picker)return;
  picker.onchange=()=>{
    picker.parentElement.classList.toggle('on',!!picker.value);
    $('span',picker.parentElement).textContent=picker.selectedOptions[0].text;
    document.querySelectorAll('.reg-release').forEach((el,i)=>{
      el.hidden=picker.value!==''&&picker.value!==String(i);
      if(picker.value===String(i))el.open=true
    })
  }
}
function openMenu(b,r){
  const menu=document.createElement('div');menu.className='menu';
  active=r;
  menu.innerHTML=r?`<a href="/reports/${r.task}">${icon('reports')}Открыть отчёт</a>${button('history','История версий','history','')}
  ${button('copy','Скопировать ссылку','link','')}<a href="/file/${r.id}/download">${icon('download')}Скачать HTML</a>
  ${pf(r.task)?`<a href="${pf(r.task)}" target="_blank" rel="noopener noreferrer">${icon('out')}Открыть Planfix</a>`:''}`:
  `<a href="/#settings">${icon('settings')}Настройки</a>${button('password',session.setup?'Задать пароль':'Сменить пароль','user','')}${!session.setup?button('logout','Выйти','logout',''):''}`;
  document.body.append(menu);
  if(!r)b.setAttribute('aria-expanded','true');
  const rect=b.getBoundingClientRect();
  menu.style.right=Math.max(10,innerWidth-rect.right)+'px';
  menu.style.top=Math.max(6,Math.min(innerHeight-menu.offsetHeight-8,rect.bottom+4))+'px'
}
async function act(b){
  const type=b.dataset.act, r=byTask(b.dataset.task)||active;
  if(type.startsWith('qa-'))return boardAction(b);
  if(type==='close')dlg.close();
  if(type==='profile')openMenu(b);
  if(type==='menu')openMenu(b,r);
  if(type==='history')historyPanel(r);
  if(type==='upload')showUpload();
  if(type==='sort'){
    order=sortKey===b.dataset.key?-order:1;sortKey=b.dataset.key;drawReports()
  }
  if(type==='reset')catalog();
  if(type==='copy'||type==='copy-site'){
    const site=type==='copy-site';
    const url=sharedLink(site?'/':b.dataset.url||'/reports/'+r.task);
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
    ${msg}<button class="btn primary">Сохранить пароль</button></form>`);
  if(type==='invite')person();
  if(type==='revoke'){await api('invitations',{revoke:Number(b.dataset.uid)});await route();toast('Приглашение отозвано')}
  if(type==='invite-copy'){
    const field=$('#invite-link');field.select();
    try{await navigator.clipboard.writeText(field.value);b.textContent='Скопировано'}catch{b.textContent='Нажмите Ctrl+C'}
  }
  if(type==='edit')person(people.find(p=>p.id===Number(b.dataset.uid)))
}
document.addEventListener('click',e=>{
  const b=e.target.closest('[data-act]');
  const menu=$('.menu'), again=menu&&b&&(b.dataset.act==='profile'&&!active||b.dataset.task===active?.task&&b.dataset.act==='menu');
  dismissMenu();
  if(b&&!again)act(b).catch(error);
  if(!e.target.closest('button,a,select,input')){
    const row=e.target.closest('[data-open]');
    if(row)location.href='/reports/'+row.dataset.open
  }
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
      if(!values.id){
        const created=await api('invitations',values);
        await route();
        modal('Приглашение создано',`<p>Скопируйте ссылку для ${esc(values.name)}. Она показывается один раз и действует сутки.</p>
          <input readonly aria-label="Ссылка" id="invite-link" value="${esc(created.url)}">
          ${!session.external?'<div class="info">Локальная ссылка работает только на этом ПК.</div>':''}
          ${button('invite-copy','Скопировать ссылку','link','btn primary')}`);return
      }
      if(values.id){values.id=Number(values.id);values.active=values.active==='on'}
      await api('users',values)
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
      if(location.hash==='#settings'){
        people=me.role==='admin'?await api('users'):[];
        invites=me.role==='admin'?await api('invitations'):[];
        document.title='Настройки · Yourgood QA';settings();watchRefresh(session.sync);return
      }
      if(location.hash==='#regression'){
        cases=await api('cases');document.title='Регресс · Yourgood QA';regression();return
      }
      if(location.hash.startsWith('#releases')||location.hash.startsWith('#bugs')||location.hash.startsWith('#pfbugs')||
         (!location.hash && (session.releases?.length||session.connected))){
        await releasePage(nav);return
      }
      reports=await api('reports');document.title='Отчёты · Yourgood QA';catalog()
    }else{
      reports=await api('reports');viewer()
    }
  }catch(e){
    if(nav===navigation&&!$('#login'))app.innerHTML=`<div class="empty"><h2>Не удалось открыть страницу</h2><p>${esc(e.message)}</p><a href="/">На главную</a></div>`
  }
}
window.addEventListener('hashchange',route);
window.addEventListener('pageshow',e=>{if(e.persisted)route()});
route();
