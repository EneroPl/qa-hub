'use strict';
// Included before ui.js. Render only plain text from Planfix and report registries.
let board, showingBugs=false, planfixMode=false, selection='', query='', grouping='status', boardContext='', refreshTimer;
const when=time=>new Date(time*1000).toLocaleString('ru-RU',{day:'numeric',month:'short',hour:'2-digit',minute:'2-digit'});
const editable=()=>session?.canTest??(me?.role==='admin'||me?.role==='tester');
const boardUrl=(id,bugs=showingBugs,pfBugs=planfixMode)=>'#'+(bugs?(pfBugs?'pfbugs':'bugs'):'releases')+'/'+id;
const pfIssues=t=>t.planfixIssues||[];
const openBugs=bugs=>bugs.filter(b=>!b.done).length;
const pfButton=(id,label)=>pf(id)?`<a class="pf-link" href="${pf(id)}" target="_blank" rel="noreferrer">${esc(label)} ${icon('out')}</a>`:'';
function releaseOptions(current){
  return (session.releases||[]).map(r=>`<option value="${r.id}" ${current===r.id?'selected':''}>${esc(r.tag)}</option>`).join('')
}
function profileFields(){
  return `<form class="stack" id="prefs">
    <label class="form">Имя<input name="name" required maxlength="60" value="${esc(me.name)}"></label>
    <label class="form">Релиз по умолчанию<select name="pinned"><option value="">Последний релиз</option>${releaseOptions(session.preferences?.pinned)}</select></label>
    <label class="pref-switch">Компактные карточки<input type="checkbox" role="switch" name="compact" ${session.preferences?.compact?'checked':''}></label>
    ${editable()?autoFollowField():''}
    ${msg}<div class="account-actions">
      ${session.setup?'':button('logout','Выйти','logout','sign-out')}
      <button class="btn primary">Сохранить</button>
    </div></form>`
}
function missingSources(){
  if(me.role!=='admin'||!session.connected)return '';
  return (session.sources||[]).filter(id=>!session.releases.some(r=>r.id===id)).map(id=>`<div class="between wrapline retry">
    <span>Planfix №${id}</span>
    <button class="btn" data-act="qa-sync" data-release="${id}">${icon('sync')}Получить релиз</button>
    </div>`).join('')
}
function planfixSettings(){
  const failed=session.sync?.error||session.releases?.some(r=>r.error);
  const status=!session.connected?'Не настроен':failed?'Ошибка обновления':'Подключён';
  return `<section class="box stack planfix">
    <div class="between wrapline"><h2>Planfix</h2><span class="pill ${!session.connected?'':failed?'fix':'ok'}">${status}</span></div>
    <p>${!session.connected?'Для подключения администратору нужно указать домен и токен на сервере.':
      session.releaseIntervalMinutes?'Только чтение. Обновление каждые '+session.releaseIntervalMinutes+' минут, полная сверка раз в час.':'Только чтение. Обновление из Planfix запускается вручную.'}</p>
  </section>`
}
async function releasePage(nav){
  const [,mode,requested,task]=location.hash.split('?')[0].match(/^#(releases|bugs|pfbugs)(?:\/(\d+)(?:\/(\d+))?)?$/)||[];
  const releases=session.releases||[];
  const rid=Number(requested)||session.preferences?.pinned||releases[0]?.id;
  document.title='Релизы · Yourgood QA';
  if(!rid||(!releases.length&&session.connected)){
    const sync=session.sync||{};
    shell('board',title('Релизы')+`<div class="box empty">${icon('release')}<h2>${sync.running?'Загружаем данные Planfix':sync.error?'Данные Planfix пока недоступны':'Нет подключённых релизов'}</h2>
      ${sync.error?`<p class="error">${esc(sync.error)}</p>`:''}
      ${missingSources()}
      <p class="muted">${session.connected?(sync.running?'Доска появится после загрузки.':me.role==='admin'?'Можно также добавить релиз по номеру карточки.':'Состав релизов загружает администратор.'):'Подключение Planfix доступно в настройках сервера.'}</p>
      ${session.connected&&me.role==='admin'?button('qa-connect','Подключить релиз','add','btn primary'):'<a href="#settings">Настройки</a>'}</div>`);
    watchRefresh(session.sync);return
  }
  const data=await api('board/'+rid+(task?'/'+task:''));
  if(nav!==navigation)return;
  planfixMode=mode==='pfbugs';showingBugs=planfixMode||mode==='bugs';board=data;
  const view=mode||'releases';
  if(boardContext!==view+rid+':'+me.id){
    if(!boardContext.startsWith(view)||!boardContext.endsWith(':'+me.id))grouping=mode==='bugs'?'severity':'status';
    boardContext=view+rid+':'+me.id;selection='';query=''
  }
  document.title=(task?'№'+task+' · ':'')+board.tag+' · Yourgood QA';
  if(task)taskPage(board.tasks[0]);else drawBoard();
  if(board.monitor)watchSnapshot(nav,board.id,board.monitor.seq,board.error,board.monitor.qaSeq);
  watchRefresh(session.sync)
}
const readinessLabels={untested:'Не тестировалась',pending:'Нет выполненных',partial:'Частично выполнена',reopened:'Возвращена в работу',ready:'Готова',unknown:'Нет данных'};
const taskStages=['Проектирование','Очередь разработки','Разработка','Релиз','Архив'];
const bugStages=['Очередь','В работе','На паузе','На ревью','Выполненная','Завершенная'];
const severities=['Blocker','Critical','Major','Minor','Trivial'];
const unfinished=t=>['pending','partial','reopened'].includes(t.readiness);
function resultLabel(t){
  const value=t.readiness||'unknown';
  return `<span class="readiness ${value}">${icon(value==='ready'?'ok':value==='partial'?'play':'dot')}${readinessLabels[value]}${t.total?' · '+t.completed+'/'+t.total:''}</span>`
}
function progressPanel(){
  const all=board.tasks, total=all.length, done=all.filter(t=>t.readiness==='ready').length;
  const untested=all.filter(t=>t.readiness==='untested').length, pending=all.filter(unfinished).length;
  const unknown=all.some(t=>t.readiness==='unknown');
  const bugs=all.flatMap(pfIssues);
  const percent=total?Math.min(done===total?100:99.9,Math.round(1000*done/total)/10):0;
  const metric=(key,n,label,symbol)=>`<button data-act="qa-filter" data-key="${key}" class="metric m-${key}" aria-pressed="${selection===key}">
    <span>${icon(symbol)}${label}</span><b>${n}</b></button>`;
  return `<section class="summary-qa" aria-label="Готовность релиза">
    <button class="goal" data-act="qa-about" title="Как считается готовность">
      <span class="ring"><svg aria-hidden="true" viewBox="0 0 64 64"><circle cx="32" cy="32" r="28"/><circle cx="32" cy="32" r="28" pathLength="100" stroke-dasharray="${unknown?0:percent} 100"/></svg><b>${total&&!unknown?percent.toLocaleString('ru')+'%':'—'}</b></span>
      <span class="goal-text"><strong>Готовность</strong><span>${unknown?'Нет данных':'Готово '+done+' из '+total}</span></span>
    </button>
    ${metric('ready',done,'Готовы','ok')}${metric('pending',pending,'Не завершены','pause')}
    ${metric('untested',untested,'Без тестов','dot')}${metric('open',unknown?'—':openBugs(bugs),'Открытые баги PF','bug')}
  </section>`
}
function drawBoard(){
  const r=board;
  const count=r.tasks.reduce((n,t)=>n+t.issues.length,0);
  const pfCount=r.tasks.some(t=>t.readiness==='unknown')?'—':r.tasks.flatMap(pfIssues).length;
  const warning=r.error;
  const canSync=editable()&&session.connected;
  shell('board',`<div class="dashboard ${session.preferences?.compact?'dense':''}">
    <header class="release-summary">
      <div class="release-head">
        <div class="release-id"><h1>Релиз</h1>
          <label class="tag-picker">${icon('release')}${esc(r.tag)} ${icon('down')}
            <select aria-label="Выбрать релиз" id="release-picker">${releaseOptions(r.id)}</select></label>
          <span class="pill source-state">${esc(r.status)}</span>
          ${canSync&&me.role==='admin'?button('qa-connect','Подключить релиз','add','small-btn'):''}
        </div>
        <div class="source-line">${pfButton(r.id,'Planfix №'+r.id)}<span>${r.emptyListsAsOf?'Статусы':'Обновлено'} ${when(r.synced)}</span>${scheduleLabel(r)}</div>
        ${editable()?`<div class="sync-actions">${canSync?button('qa-sync','Обновить из Planfix','sync'):''}${button('upload','Загрузить отчёт','upload')}${button('qa-plan','Создать Регресс','test','btn primary')}</div>`:
          r.regression?.saved&&r.regression.result?`<div class="sync-actions">${button('qa-plan','Открыть план','test')}</div>`:''}
      </div>
      <div class="sync-progress" role="status" hidden></div>
      ${syncNote(r)}
      ${warning?`<p class="error">${esc(warning)} Показаны данные от ${when(r.synced)}.</p>`:''}
      <div class="release-panels">${progressPanel()}${regressionPanel(r.regression)}</div>
    </header>
    <div class="board-tools">
      <div class="segmented"><a href="${boardUrl(r.id,false)}" ${!showingBugs?'aria-current="page"':''}>${icon('board')}Задачи <b>${r.tasks.length}</b></a>
      <a href="${boardUrl(r.id,true,true)}" ${planfixMode?'aria-current="page"':''}>Баги Planfix <b>${pfCount}</b></a>
      <a href="${boardUrl(r.id,true,false)}" ${showingBugs&&!planfixMode?'aria-current="page"':''}>Баги QA <b>${count}</b></a></div>
      ${search('Поиск задач и багов')}
      <label class="choose group-by">${icon('filters')}<span></span>${icon('down')}
        <select id="group-by" aria-label="Группировка">
          ${showingBugs?(planfixMode?'<option value="status">Статусы Planfix</option>':'<option value="severity">По серьёзности</option>')+'<option value="parent">По задачам</option>':'<option value="status">Статусы Planfix</option><option value="readiness">Готовность</option><option value="verdict">Вердикты QA</option>'}
        </select>
      </label>
    </div>
    ${showingBugs?`<p class="board-hint">${planfixMode?'Статусы из чек-листов и подзадач Planfix. Связанные отчёты открываются в карточке задачи.':'Здесь остаются находки без совпадения в Planfix. Связанные отчёты доступны у бага в чек-листе задачи.'}</p>`:''}
    <div class="lane-tools">
      <div class="row wrapline"><div class="quality-links">
        <a href="#changes/${r.id}">${icon('history')}Что изменилось</a>
        <a href="#quality/${r.id}">${icon('chart')}Статистика</a>
      </div><div id="filter-tag" role="status"></div></div>
      <div class="lane-actions">
        ${button('qa-fold-empty','Свернуть пустые','fold','text-btn')}
        ${button('qa-unfold','Развернуть все','unfold','text-btn')}
      </div>
    </div>
    <div id="kanban"></div>
    </div>`);
  $('#release-picker').onchange=e=>location.hash=boardUrl(e.target.value);
  $('#query').value=query;
  $('#query').oninput=e=>{query=e.target.value; drawCards()};
  const group=$('#group-by');
  group.value=grouping;
  group.onchange=()=>{grouping=group.value;$('.group-by span').textContent=group.selectedOptions[0].text;drawCards()};
  group.onchange()
}

function taskCards(list){
  const q=query.trim().toLowerCase().replace(/^№|^#|^.*\/task\//,'');
  return list.filter(({item,t})=>
    (!q||[t.id,t.name,t.status,item.code,item.title,item.status,item.severity,item.priority].join(' ').toLowerCase().includes(q))&&
    (!selection||selection===t.readiness||(selection==='pending'&&unfinished(t))||(selection==='open'&&planfixMode&&!item.done)))
}
function category({t,item}){
  if(grouping==='parent')return '№'+t.id+' · '+t.name;
  if(grouping==='severity')return severities.find(s=>s.toLowerCase()===item.severity?.toLowerCase())||item.severity||'Не указана';
  if(grouping==='readiness')return readinessLabels[t.readiness]||'Нет данных';
  if(grouping==='verdict')return t.report?verdicts[t.report.verdict]||'Без вердикта':'Без отчёта';
  return (planfixMode?item.status:t.status)||'Статус не указан'
}
function laneStyle(label,mode=grouping){
  if(mode==='parent')return [0,'review','test'];
  if(mode==='severity'){
    const idx=severities.indexOf(label);
    return [idx<0?9:idx,idx<0?'queue':['danger','danger','pause','work','queue'][idx],'bug']
  }
  if(/доработ|ошибк|блокиров|возвращена/i.test(label))return [2,'danger','fix'];
  if(label===readinessLabels.partial)return [5,'review','eye'];
  if(label===readinessLabels.pending)return [1,'queue','dot'];
  if(/заверш|принять|готов[ао]|выполн|релиз/i.test(label))return [8,'done','ok'];
  if(/пауза|паузе|отложен|ожида/i.test(label))return [4,'pause','pause'];
  if(/проектирован/i.test(label))return [0,'review','list'];
  if(/не тестировалась|не начато|очеред|без отчёта|новая/i.test(label))return [1,'queue','dot'];
  if(/тест|ревью|проверк|без вердикта/i.test(label))return [5,'review','eye'];
  if(/архив/i.test(label))return [9,'queue','archive'];
  return [3,'work','play']
}
function laneLabels(){
  if(grouping==='parent')return board.tasks.map(t=>category({t})).sort((a,b)=>a.localeCompare(b,'ru',{numeric:true}));
  if(grouping==='readiness')return Object.values(readinessLabels);
  if(grouping==='verdict')return ['Без отчёта',verdicts.other,verdicts.fix,verdicts.ok];
  if(grouping==='severity')return [...severities,'Не указана'];
  const known=planfixMode?board.columns?.bugs:board.columns?.tasks;
  return [...(planfixMode?bugStages:taskStages),...(known||[])]
}

// One preference per account, tab and grouping. Task IDs are local to the release.
const laneMemory=new Map();
function laneStorageKey(){
  if($('.taskbook'))return 'qa.lanes.v2.'+me.id+'.taskbook';
  const tab=planfixMode?'pfbugs':showingBugs?'bugs':'tasks';
  return `qa.lanes.v1.${me.id}.${tab}.${grouping}${grouping==='parent'?'.'+board.id:''}`
}
function foldedLanes(){
  const key=laneStorageKey();
  try{
    const values=JSON.parse(localStorage.getItem(key));
    if(Array.isArray(values))return new Set(values)
  }catch{}
  return laneMemory.get(key)||new Set()
}
function setFolded(lane,folded){
  const toggle=$('.lane-toggle',lane);
  const action=folded?'Развернуть':'Свернуть';
  lane.classList.toggle('folded',folded);
  $('.lane-body',lane).hidden=folded;
  toggle.setAttribute('aria-expanded',String(!folded));
  toggle.title=action+' столбец «'+$('.lane-label',lane).textContent+'»'
}
function updateLaneTools(){
  const empty=$('#kanban .lane.vacant:not(.folded)'),folded=$('#kanban .lane.folded');
  $('[data-act=qa-fold-empty]').disabled=!empty;
  $('[data-act=qa-unfold]').disabled=!folded;
  const lanes=$('#kanban .lanes');
  lanes.classList.toggle('pannable',lanes.scrollWidth>lanes.clientWidth)
}
window.addEventListener('resize',()=>{if($('#kanban .lanes'))updateLaneTools()});

function enableLanePan(lanes){
  let drag=null, suppressClick=false;
  lanes.addEventListener('pointerdown',e=>{
    suppressClick=false;
    if(e.pointerType!=='mouse'||e.button!==0||!lanes.classList.contains('pannable'))return;
    // Leave the board and column scrollbars to the browser.
    if(e.clientY>=lanes.getBoundingClientRect().top+lanes.clientHeight)return;
    const body=e.target.closest('.lane-body');
    if(body&&e.clientX>=body.getBoundingClientRect().left+body.clientWidth)return;
    drag={id:e.pointerId,x:e.clientX,y:e.clientY,left:lanes.scrollLeft,active:false};
    e.target.setPointerCapture(e.pointerId)
  });
  lanes.addEventListener('pointermove',e=>{
    if(!drag||e.pointerId!==drag.id)return;
    const dx=e.clientX-drag.x;
    if(!drag.active){
      if(Math.abs(dx)<6||Math.abs(dx)<Math.abs(e.clientY-drag.y))return;
      drag.active=true;
      lanes.classList.add('panning')
    }
    lanes.scrollLeft=drag.left-dx;
    e.preventDefault()
  });
  function end(e){
    if(!drag||e.pointerId!==drag.id)return;
    suppressClick=drag.active;
    drag=null;
    lanes.classList.remove('panning')
  }
  lanes.addEventListener('pointerup',end);
  lanes.addEventListener('pointercancel',end);
  lanes.addEventListener('lostpointercapture',end);
  lanes.addEventListener('click',e=>{
    if(suppressClick&&e.detail){
      suppressClick=false;
      e.preventDefault();
      e.stopPropagation()
    }
  },true)
}
function changeLanes(action,button){
  const selected=button.closest('.lane'),key=laneStorageKey(),values=foldedLanes();
  for(const lane of document.querySelectorAll('#kanban .lane')){
    if(action==='qa-toggle'&&lane!==selected)continue;
    if(action==='qa-fold-empty'&&!lane.classList.contains('vacant'))continue;
    const fold=action==='qa-fold-empty'||(action==='qa-toggle'&&!lane.classList.contains('folded'));
    setFolded(lane,fold);
    if(fold)values.add(lane.dataset.lane);else values.delete(lane.dataset.lane)
  }
  if(action==='qa-unfold')values.clear();
  laneMemory.set(key,values);
  try{localStorage.setItem(key,JSON.stringify([...values]))}catch{}
  updateLaneTools();
  if(selected)button.scrollIntoView({block:'nearest',inline:'nearest'})
}
function drawCards(){
  const list=board.tasks.flatMap(t=>showingBugs?(planfixMode?pfIssues(t):t.issues).map(item=>({item,t})): [{item:t,t}]);
  const items=taskCards(list);
  const filters={ready:'Готовы',pending:'Не завершены',untested:'Без тестов',open:'Открытые баги Planfix'};
  $('#filter-tag').innerHTML=selection||query?`<div class="row filtered">${selection?esc(filters[selection])+' · ':''}Найдено ${items.length} ${button('qa-reset','Сбросить','close','text-btn')}</div>`:'';
  if(!query&&planfixMode&&!items.length){
    const message=board.tasks.some(t=>t.readiness==='unknown')?'Обновите данные Planfix':selection==='open'&&list.length?'Все баги закрыты':'В Planfix нет отмеченных багов';
    $('#filter-tag').innerHTML=`<div class="row filtered">${message} ${selection?button('qa-reset','Сбросить','close','text-btn'):''}</div>`
  }
  for(const b of document.querySelectorAll('.metric'))b.setAttribute('aria-pressed',b.dataset.key===selection);
  const el=$('#kanban');
  const groups=new Map(laneLabels().map(label=>[label,[]]));
  for(const entry of list){
    const label=category(entry);
    if(!groups.has(label))groups.set(label,[])
  }
  for(const entry of items)groups.get(category(entry)).push(entry);
  const sorted=[...groups];
  if(grouping==='status')sorted.sort(([a],[b])=>laneStyle(a)[0]-laneStyle(b)[0]||a.localeCompare(b,'ru',{numeric:true}));
  const empty=query||selection?'Нет совпадений':showingBugs?'Нет багов':'Нет задач';
  const folded=foldedLanes();
  el.innerHTML=`<div class="lanes" role="region" aria-label="Столбцы доски">${sorted.map(([label,group],index)=>{
    const [,tone,symbol]=laneStyle(label);
    if(!showingBugs)group.sort((a,b)=>Number(!!b.t.report)-Number(!!a.t.report));
    const key=grouping==='parent'?label.split(' ')[0]:label;
    return `<section data-lane="${esc(key)}" class="lane ${tone}${group.length?'':' vacant'}">
      <h3><button type="button" class="lane-toggle" data-act="qa-toggle" aria-controls="lane-${index}">
        ${icon(symbol)}<span class="lane-label">${esc(label)}</span><b>${group.length}</b>${icon('collapse')}
      </button></h3>
      <div id="lane-${index}" class="lane-body">${group.length?group.map(card).join(''):`<div class="lane-empty">${empty}</div>`}</div>
      </section>`
  }).join('')}</div>${sorted.length?'':'<p class="muted">В релизе пока нет задач</p>'}`;
  for(const lane of el.querySelectorAll('.lane'))setFolded(lane,folded.has(lane.dataset.lane));
  enableLanePan($('.lanes',el));
  updateLaneTools()
}
function card({t,item}){
  const bug=!!item.key, r=t.report, count=t.issues.length;
  const label=bug?item.title:t.name;
  const tone=bug?(item.done?'green':'red'):t.readiness==='ready'?'green':'';
  const pfTotal=pfIssues(t).length, pfOpen=openBugs(pfIssues(t));
  const dest=boardUrl(board.id)+'/'+t.id+(bug?'?issue='+item.key:'');
  const info=planfixMode?(grouping==='status'?'':item.status):
    [item.priority,grouping==='severity'?'':item.severity].filter(Boolean).join(' · ');
  return `<article class="ticket ${tone}" data-task="${t.id}" data-issue="${item.key||''}">
    <a draggable="false" href="${dest}"><div class="ticket-no">${icon(bug?'bug':'test')}${esc(bug?item.code:'№'+t.id)}
      ${r&&!bug?`<span class="ticket-ver">${icon('reports')}v${r.version}</span>`:''}${item.reports?.length?`<span class="ticket-ver">${icon('reports')}QA · ${item.reports.length}</span>`:''}${icon('next')}</div>
      <strong>${esc(label)}</strong>
      ${bug?`<div class="ticket-foot">${info?`<span class="severity ${item.done?'resolved':''}">${esc(info)}</span>`:''}${grouping==='parent'?'':'№'+t.id}</div>`:
      `<div class="ticket-foot">${resultLabel(t)}${grouping!=='status'?`<span>${esc(t.status)}</span>`:''}</div>`}
      ${!bug&&(pfTotal||count||t.nested)?`<div class="bug-breakdown">
        ${pfTotal?`<span class="${pfOpen?'pf-open':'resolved'}">${icon('bug')}Planfix · открыто ${pfOpen} из ${pfTotal}</span>`:''}
        ${t.nested?`<span>Подпункты · ${t.nestedDone}/${t.nested}</span>`:''}
        ${count?`<span>В отчёте QA · ${count}</span>`:''}</div>`:''}
    </a>
    ${!bug&&!board.subscriptionClosed?ticketBell(t):''}
  </article>`
}
function syncNote(r){
  return r.emptyListsAsOf?`<p class="board-hint">Быстрое обновление · пустые чек-листы сверены ${when(r.emptyListsAsOf)}. Перед выпуском обновите релиз полностью.</p>`:''
}
function watchRefresh(job,navigate=false){
  clearTimeout(refreshTimer);
  if(!job?.running||job.automatic)return;
  const nav=navigation;
  let status=$('.sync-progress');
  if(!status){
    status=document.createElement('div');status.className='sync-progress';status.setAttribute('role','status');
    $('main').prepend(status)
  }
  document.querySelectorAll('[data-act=qa-sync],[data-act=qa-connect]').forEach(b=>b.disabled=true);
  status.hidden=false;
  status.innerHTML=`<div class="row wrapline"><span class="turn">${icon('sync')}</span>${job.task?'Обновляем задачу №'+job.task:'Обновляем релиз '+esc(job.tag||'№'+job.release)}${job.total&&!job.task?' · '+job.done+' из '+job.total:''}${job.requests?' · Запросов '+job.requests:''}</div>${job.total?`<progress max="${job.total}" value="${job.done}"></progress>`:''}`;
  refreshTimer=setTimeout(async()=>{
    try{
      const state=await api('sync?started='+job.started);
      if(nav!==navigation||!me)return;
      if(state.started!==job.started){
        await route();
        toast('Не удалось подтвердить результат обновления. Проверьте список релизов.');
        return
      }
      if(state.running){watchRefresh(state,navigate);return}
      if(navigate&&!state.error&&location.hash!==boardUrl(state.release,false)){
        location.hash=boardUrl(state.release,false)
      }else if(!dlg.open){await route()}
      else{status.hidden=true;document.querySelectorAll('[data-act=qa-sync],[data-act=qa-connect]').forEach(b=>b.disabled=false)}
      if(navigate&&state.error&&me&&navigation===nav+1&&!dlg.open){
        connectRelease(state.release,state.error);
        return
      }
      toast(state.error||(state.task?'Статус задачи обновлён':'Обновлено из Planfix'+(state.elapsedMs?' за '+Math.ceil(state.elapsedMs/1000)+' с':'')))
    }catch(e){if(me&&nav===navigation){status.textContent='Связь с сервисом прервалась. Обновите страницу.'}}
  },1400)
}
function connectRelease(id='',message=''){
  modal('Подключить релиз',`<form id="release-sync" class="stack">
    <label class="form">Номер или ссылка на релиз Planfix<input name="release" required maxlength="180" placeholder="Номер карточки релиза"></label>
    <p class="muted">Участники QA Hub увидят номера, названия и статусы задач, вложенных подзадач и пунктов чек-листов. Изменения в Planfix не вносятся.</p>
    ${msg}<button class="btn primary">Получить задачи</button></form>`);
  $('#release-sync input',dlg).value=id;
  $('#release-sync .error',dlg).textContent=message
}
async function boardSubmit(form,values){
  const id=values.release.trim().replace((session.planfix||'')+'/task/','').replace(/\/$/,'');
  const job=await api('sync',{release:id});
  dlg.close();
  watchRefresh(job,true)
}
async function boardAction(b){
  switch(b.dataset.act){
    case 'qa-review':{
      const t=board.tasks[0],remove=b.dataset.action==='dismiss';
      const issue=(remove?t.issues:t.removedIssues).find(i=>i.key===b.dataset.key);
      if(!issue)return;
      if(remove&&!confirm('Удалить из багов QA «'+issue.title+'»? Восстановить можно в разделе «Удалённые». Данные Planfix и результаты проверок сохранятся.'))return;
      const y=window.scrollY;
      b.disabled=true;
      try{
        await api('qa-issue',{release:board.id,task:t.id,key:issue.key,action:b.dataset.action});
        if(!b.isConnected)return;
        history.replaceState(null,'',location.hash.split('?')[0]);
        await route();
        window.scrollTo(0,y);
        toast(remove?'Баг удалён из отчёта QA':'Баг восстановлен')
      }finally{b.disabled=false}
      return
    }
    case 'qa-plan':return regressionDialog(board,false);
    case 'qa-results':return regressionDialog(board,true);
    case 'qa-toggle':
    case 'qa-fold-empty':
    case 'qa-unfold':return changeLanes(b.dataset.act,b);
    case 'qa-copy':{
      const base=session.linkBase?session.linkBase+'/':location.origin+'/';
      const url=base+boardUrl(board.id,false)+'/'+board.tasks[0].id;
      try{await navigator.clipboard.writeText(url);toast('Ссылка скопирована')}
      catch{modal('Ссылка на задачу',`<input readonly value="${esc(url)}">`);$('input',dlg).select()}
      return
    }
    case 'qa-reset':query='';selection='';$('#query').value='';return drawCards();
    case 'qa-filter':{
      const key=b.dataset.key;
      query='';$('#query').value='';
      selection=selection===key?'':key;
      if((key==='open'&&!planfixMode)||(key!=='open'&&showingBugs)){
        const target=boardUrl(board.id,key==='open',true);
        boardContext=target.slice(1).replace('/','')+':'+me.id;
        grouping=key==='open'?'status':'readiness';
        location.hash=target
      }else drawCards();
      return
    }
    case 'qa-connect':return connectRelease();
    case 'qa-sync':
      if(!b.dataset.task&&!b.dataset.release){
        return modal('Обновить '+board.tag,`<p>Оба режима запрашивают актуальный состав релиза, статусы и дерево подзадач с багами.</p>
          <div class="stack"><p class="muted">Быстрое обновление пропускает ранее пустые чек-листы, если в задаче нет видимых изменений. Новый пункт в таком списке можно пропустить до полной сверки.</p>
          ${button('qa-fast','Обновить быстро','sync','btn primary')}</div>
          <div class="stack"><p class="muted">Полное обновление заново проверит каждый чек-лист. Используйте перед выпуском.</p>
          ${button('qa-full','Обновить полностью','checks')}</div>${msg}`)
      }
      // Task updates and initial imports always load all checklists.
    case 'qa-fast':
    case 'qa-full':
      b.disabled=true;
      try{
        const job=await api('sync',{release:b.dataset.release||board.id,task:b.dataset.task,fast:b.dataset.act==='qa-fast'});
        if(dlg.open)dlg.close();
        watchRefresh(job,!!b.dataset.release)
      }catch(e){b.disabled=false;error(e)}
      return;
    case 'qa-about':return modal('Готовность релиза',`<p>Процент показывает долю готовых задач релиза. Для каждой задачи проверяем все уровни подзадач и чек-листов Planfix, включая вложенные баги.</p>
      <p>Для готовности достаточно одного пункта, если он единственный. Все подзадачи должны быть в статусе «Выполненная» или «Завершенная», все обычные пункты должны быть отмечены. Без пунктов задача считается непротестированной.</p>
      <p>Когда у готовой задачи появляется открытый пункт, после обновления она возвращается в работу. Статус родительской задачи и отчёты QA на процент не влияют.</p>
      <p>В Planfix считаем багами пункты, чьи названия начинаются с Bug, «Баг» или «Дефект». Остальные пункты тоже влияют на готовность. При совпадении с багом Planfix отчёт прикрепляется к нему, а дубль исчезает из «Багов QA».</p>`)
  }
}


const cellNames={pass:'Пройдено',fail:'Ошибка',partial:'Частично',na:'Не применимо',unknown:'Нет результата',note:'Замечание',blocked:'Блокировка',skip:'Пропуск'};
