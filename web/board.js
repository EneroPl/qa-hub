'use strict';
// Included before ui.js. Render only plain text from Planfix and report registries.
let board, showingBugs=false, planfixMode=false, selection='', query='', grouping='status', boardContext='', refreshTimer;
const when=time=>new Date(time*1000).toLocaleString('ru-RU',{day:'numeric',month:'short',hour:'2-digit',minute:'2-digit'});
const editable=()=>me.role!=='viewer';
const boardUrl=(id,bugs=showingBugs,pfBugs=planfixMode)=>'#'+(bugs?(pfBugs?'pfbugs':'bugs'):'releases')+'/'+id;
const pfIssues=t=>t.planfixIssues||[];
const openBugs=bugs=>bugs.filter(b=>!b.done).length;
const pfButton=(id,label)=>pf(id)?`<a class="pf-link" href="${pf(id)}" target="_blank" rel="noreferrer">${esc(label)} ${icon('out')}</a>`:'';
function releaseOptions(current){
  return (session.releases||[]).map(r=>`<option value="${r.id}" ${current===r.id?'selected':''}>${esc(r.tag)}</option>`).join('')
}
function profileFields(){
  return `<form class="stack" id="prefs">
    <label class="form">Отображаемое имя<input name="name" required maxlength="60" value="${esc(me.name)}"></label>
    <label class="form">Релиз при входе<select name="pinned"><option value="">Последний релиз</option>${releaseOptions(session.preferences?.pinned)}</select></label>
    <label class="row"><input type="checkbox" name="compact" ${session.preferences?.compact?'checked':''}>Компактные карточки</label>
    ${msg}<button class="btn">Сохранить профиль</button></form>`
}
function missingSources(){
  if(me.role!=='admin'||!session.connected)return '';
  return (session.sources||[]).filter(id=>!session.releases.some(r=>r.id===id)).map(id=>`<div class="between wrapline retry">
    <span>Planfix №${id}</span>
    <button class="btn" data-act="qa-sync" data-release="${id}">${icon('sync')}Получить релиз</button>
    </div>`).join('')
}
function planfixSettings(){
  const items=session.releases||[], admin=me.role==='admin'&&session.connected;
  const failed=items.some(i=>i.error)||session.sync?.error;
  return `<section class="box stack planfix">
    <div class="between wrapline"><h2>Planfix</h2><span class="pill ${!session.connected?'':failed?'fix':'ok'}">${!session.connected?'Не настроен':failed?'Ошибка обновления':items.length?'Подключён':'Настроен'}</span></div>
    <p>${session.connected?'Только чтение. Состав и статусы обновляются вручную на доске. Все участники видят задачи подключённых релизов.':'Для синхронизации администратор сервера должен настроить домен и токен Planfix. Сохранённые данные доступны на доске.'}</p>
    ${items.map(r=>`<div><div class="between wrapline"><a href="#releases/${r.id}">${esc(r.tag)} · №${r.id}</a><span class="muted">${when(r.synced)}</span></div>${r.error?`<p class="error">${esc(r.error)}</p>`:''}</div>`).join('')}
    ${missingSources()}
    ${admin?button('qa-connect','Подключить релиз','add'):''}
    ${session.planfix?pfButton(items[0]?.id,'Открыть последний релиз в Planfix'):''}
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
      ${session.connected&&me.role==='admin'?button('qa-connect','Подключить релиз','add','btn primary'):'<a href="#reports">К отчётам</a>'}</div>`);
    watchRefresh(session.sync);return
  }
  const data=await api('board/'+rid+(task?'/'+task:''));
  if(nav!==navigation)return;
  planfixMode=mode==='pfbugs';showingBugs=planfixMode||mode==='bugs';board=data;
  if(boardContext!==(mode||'releases')+rid+':'+me.id){
    boardContext=(mode||'releases')+rid+':'+me.id;selection='';query='';grouping=mode==='bugs'?'severity':'status'
  }
  document.title=(task?'№'+task+' · ':'')+board.tag+' · Yourgood QA';
  if(task)taskPage(board.tasks[0]);else drawBoard();
  watchRefresh(session.sync)
}
const readinessLabels={untested:'Не тестировалась',pending:'Нет выполненных',partial:'Частично выполнена',reopened:'Возвращена в работу',ready:'Готова',unknown:'Нет данных'};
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
      <span class="ring"><svg aria-hidden="true" viewBox="0 0 80 80"><circle cx="40" cy="40" r="34"/><circle cx="40" cy="40" r="34" pathLength="100" stroke-dasharray="${unknown?0:percent} 100"/></svg><b>${total&&!unknown?percent.toLocaleString('ru')+'%':'—'}</b></span>
      <span><strong>Готовность релиза</strong><span>${unknown?'Обновите данные из Planfix':done+' из '+total+' готовы'}</span></span>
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
    <div class="between wrapline release-head"><div>
      <div class="row"><h1>Релиз</h1><label class="tag-picker">${icon('release')}${esc(r.tag)} ${icon('down')}
        <select aria-label="Выбрать релиз" id="release-picker">${releaseOptions(r.id)}</select></label><span class="pill source-state">${esc(r.status)}</span>
        ${canSync&&me.role==='admin'?button('qa-connect','Подключить релиз','add','small-btn'):''}</div>
      <div class="source-line">${pfButton(r.id,'Planfix №'+r.id)}<span>Обновлено ${when(r.synced)}</span>
      </div>
    </div>
    <div class="row sync-actions">${canSync?button('qa-sync','Обновить из Planfix','sync'):''}${editable()?button('upload','Загрузить отчёт','upload','btn primary'):''}</div></div>
    <div class="sync-progress" role="status" hidden></div>
    ${warning?`<p class="error">${esc(warning)} Показаны данные от ${when(r.synced)}.</p>`:''}
    ${progressPanel()}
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
    ${showingBugs?`<p class="board-hint">${planfixMode?'Статусы из чек-листов и подзадач Planfix. Открытые пункты влияют на готовность.':'Находки из отчётов QA. Некоторые могут совпадать с багами Planfix. На готовность влияют только данные Planfix.'}</p>`:''}
    <div id="filter-tag"></div><div id="kanban"></div>
    </div>`);
  $('#release-picker').onchange=e=>location.hash=boardUrl(e.target.value);
  $('#query').value=query;
  $('#query').oninput=e=>{query=e.target.value; drawCards()};
  const group=$('#group-by');
  group.value=grouping;
  group.onchange=()=>{grouping=group.value;$('.group-by span').textContent=group.selectedOptions[0].text;drawCards()};
  group.onchange()
}

function taskCards(){
  const list=board.tasks.flatMap(t=>showingBugs?(planfixMode?pfIssues(t):t.issues).map(item=>({item,t})): [{item:t,t}]);
  const q=query.trim().toLowerCase().replace(/^№|^#|^.*\/task\//,'');
  return list.filter(({item,t})=>
    (!q||[t.id,t.name,t.status,item.code,item.title,item.status,item.severity,item.priority].join(' ').toLowerCase().includes(q))&&
    (!selection||selection===t.readiness||(selection==='pending'&&unfinished(t))||(selection==='open'&&planfixMode&&!item.done)))
}
function category({t,item}){
  if(grouping==='parent')return '№'+t.id+' · '+t.name;
  if(grouping==='severity')return item.severity||'Не указана';
  if(grouping==='readiness')return readinessLabels[t.readiness]||'Нет данных';
  if(grouping==='verdict')return t.report?verdicts[t.report.verdict]||'Без вердикта':'Без отчёта';
  return (planfixMode?item.status:t.status)||'Статус не указан'
}
function laneStyle(label){
  if(grouping==='parent')return [0,'review','test'];
  if(grouping==='severity'){
    const idx=['blocker','critical','major','minor','trivial'].indexOf(label.toLowerCase());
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
function drawCards(){
  const items=taskCards();
  const filters={ready:'Готовы',pending:'Не завершены',untested:'Без тестов',open:'Открытые баги Planfix'};
  $('#filter-tag').innerHTML=selection||query?`<div class="row filtered">${selection?esc(filters[selection])+' · ':''}Найдено ${items.length} ${button('qa-reset','Сбросить','close','text-btn')}</div>`:'';
  for(const b of document.querySelectorAll('.metric'))b.setAttribute('aria-pressed',b.dataset.key===selection);
  const el=$('#kanban');
  if(!items.length){
    const empty=planfixMode?(board.tasks.some(t=>t.readiness==='unknown')?'Обновите данные Planfix':selection==='open'?'Все баги закрыты':'В Planfix нет отмеченных багов'):showingBugs?'В отчётах нет багов по задачам':'В релизе пока нет задач';
    el.innerHTML=`<div class="empty panel">${icon(showingBugs?'bug':'search')}<h3>${query||(selection&&selection!=='open')?'Нет совпадений':empty}</h3>${showingBugs?`<a href="${boardUrl(board.id,false)}">Вернуться к задачам</a>`:''}</div>`;
    return
  }
  const groups=new Map();
  for(const entry of items){
    const label=category(entry);
    if(!groups.has(label))groups.set(label,[]);
    groups.get(label).push(entry)
  }
  const sorted=[...groups].sort(([a],[b])=>laneStyle(a)[0]-laneStyle(b)[0]||a.localeCompare(b,'ru',{numeric:true}));
  el.innerHTML=`<div class="lanes cols-${Math.min(sorted.length,5)}">${sorted.map(([label,group])=>{
    const [,tone,symbol]=laneStyle(label);
    if(!showingBugs)group.sort((a,b)=>Number(!!b.t.report)-Number(!!a.t.report));
    return `<section class="lane ${tone}"><h3>${icon(symbol)}<span>${esc(label)}</span><b>${group.length}</b></h3>
      <div class="lane-body">${group.map(card).join('')}</div></section>`
  }).join('')}</div>`
}
function card({t,item}){
  const bug=!!item.key, r=t.report, count=t.issues.length;
  const label=bug?item.title:t.name;
  const tone=bug?(item.done?'green':'red'):t.readiness==='ready'?'green':'';
  const pfTotal=pfIssues(t).length, pfOpen=openBugs(pfIssues(t));
  const dest=boardUrl(board.id)+'/'+t.id+(bug?'?issue='+item.key:'');
  return `<article class="ticket ${tone}" data-task="${t.id}" data-issue="${item.key||''}">
    <a draggable="false" href="${dest}"><div class="ticket-no">${icon(bug?'bug':'test')}${esc(bug?item.code:'№'+t.id)}
      ${r&&!bug?`<span class="ticket-ver">${icon('reports')}v${r.version}</span>`:''}${icon('next')}</div>
      <strong>${esc(label)}</strong>
      <div class="ticket-foot">${bug?`<span class="severity ${item.done?'resolved':''}">${esc(item.status||[item.priority,item.severity].filter(Boolean).join(' · ')||'Баг')}</span> №${t.id}`:resultLabel(t)}
      ${grouping!=='status'&&!planfixMode?`<span>${esc(t.status)}</span>`:''}</div>
      ${!bug&&(pfTotal||count||t.nested)?`<div class="bug-breakdown">
        ${pfTotal?`<span class="${pfOpen?'pf-open':'resolved'}">${icon('bug')}Planfix · открыто ${pfOpen} из ${pfTotal}</span>`:''}
        ${t.nested?`<span>Подпункты · ${t.nestedDone}/${t.nested}</span>`:''}
        ${count?`<span>В отчёте QA · ${count}</span>`:''}</div>`:''}
    </a>
  </article>`
}
function watchRefresh(job,navigate=false){
  clearTimeout(refreshTimer);
  if(!job?.running)return;
  const nav=navigation;
  let status=$('.sync-progress');
  if(!status){
    status=document.createElement('div');status.className='sync-progress';status.setAttribute('role','status');
    $('main').prepend(status)
  }
  document.querySelectorAll('[data-act=qa-sync],[data-act=qa-connect]').forEach(b=>b.disabled=true);
  status.hidden=false;
  status.innerHTML=`<div class="row"><span class="turn">${icon('sync')}</span>${job.task?'Обновляем задачу №'+job.task:'Обновляем релиз '+esc(job.tag||'№'+job.release)}${job.total&&!job.task?' · '+job.done+' из '+job.total:''}</div>${job.total?`<progress max="${job.total}" value="${job.done}"></progress>`:''}`;
  refreshTimer=setTimeout(async()=>{
    try{
      const state=await api('sync');
      if(nav!==navigation||!me)return;
      if(state.running){watchRefresh(state,navigate&&state.started===job.started);return}
      if(navigate&&!state.error&&state.started===job.started&&location.hash!==boardUrl(state.release,false)){
        location.hash=boardUrl(state.release,false)
      }else if(!dlg.open){await route()}
      else{status.hidden=true;document.querySelectorAll('[data-act=qa-sync],[data-act=qa-connect]').forEach(b=>b.disabled=false)}
      toast(state.error||(!state.started?'Обновление прервано':state.task?'Статус задачи обновлён':'Обновлено из Planfix'))
    }catch(e){if(me&&nav===navigation){status.textContent='Связь с сервисом прервалась. Обновите страницу.'}}
  },1400)
}
async function boardSubmit(form,values){
  const id=values.release.trim().replace((session.planfix||'')+'/task/','').replace(/\/$/,'');
  const job=await api('sync',{release:id});
  dlg.close();
  watchRefresh(job,true)
}
async function boardAction(b){
  switch(b.dataset.act){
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
    case 'qa-connect':return modal('Подключить релиз',`<form id="release-sync" class="stack">
      <label class="form">Номер или ссылка на релиз Planfix<input name="release" required maxlength="180" placeholder="Номер карточки релиза"></label>
      <p class="muted">Участники QA Hub увидят номера, названия и статусы задач, вложенных подзадач и пунктов чек-листов. Изменения в Planfix не вносятся.</p>
      ${msg}<button class="btn primary">Получить задачи</button></form>`);
    case 'qa-sync':
      b.disabled=true;
      try{
        const job=await api('sync',{release:b.dataset.release||board.id,task:b.dataset.task});
        watchRefresh(job,!!b.dataset.release)
      }catch(e){b.disabled=false;toast(e.message)}
      return;
    case 'qa-about':return modal('Готовность релиза',`<p>Процент показывает долю готовых задач релиза. Для каждой задачи проверяем все уровни подзадач и чек-листов Planfix, включая вложенные баги.</p>
      <p>Для готовности достаточно одного пункта, если он единственный. Все подзадачи должны быть в статусе «Выполненная» или «Завершенная», все обычные пункты должны быть отмечены. Без пунктов задача считается непротестированной.</p>
      <p>Когда у готовой задачи появляется открытый пункт, после обновления она возвращается в работу. Статус родительской задачи и отчёты QA на процент не влияют.</p>
      <p>В Planfix считаем багами пункты, чьи названия начинаются с Bug, «Баг» или «Дефект». Остальные пункты тоже влияют на готовность. Вкладка «Баги QA» показывает находки из отчётов отдельно, без суммирования с Planfix.</p>`)
  }
}


const cellNames={pass:'Пройдено',fail:'Ошибка',partial:'Частично',na:'Не применимо',unknown:'Нет результата',note:'Замечание',blocked:'Блокировка',skip:'Пропуск'};
function testRows(checks){
  return checks.map(c=>`<div class="check-line"><strong>${esc(c.name)}</strong><div class="outcomes">${c.results.map(r=>
    `<span class="test-cell ${Object.hasOwn(cellNames,r.status)?r.status:''}">${esc(r.platform)} · ${esc(Object.hasOwn(cellNames,r.status)?cellNames[r.status]:r.status||'Нет результата')}</span>`).join('')}</div></div>`).join('')
}
function planfixRows(rows, focus){
  return rows.map(c=>{
    const status=c.status||(c.done?'Выполнено':'Не выполнено');
    const label=`<div class="pf-item ${c.done?'checked':''}" ${c.key&&c.key===focus?'id="focus-check"':''}>
      ${icon(c.done?'ok':c.bug?'bug':'dot')}
      <span>${c.status?pfButton(c.id,'№'+c.id):''}${esc(c.name)}</span><small>${esc(status)}</small>
    </div>`;
    if(!c.children?.length)return label;
    return `<div class="pf-branch">${label}<details open>
      <summary>${arrow} Подпункты ${c.nested?`· выполнено ${c.nestedDone} из ${c.nested}`:`· ${c.children.length}`}</summary>
      <div>${planfixRows(c.children,focus)}</div></details></div>`
  }).join('')
}
function taskPage(t){
  const r=t.report;
  const requested=new URLSearchParams(location.hash.split('?')[1]).get('issue');
  const selected=t.issues.find(i=>i.key===requested);
  const bugRows=t.issues.map(i=>`<details class="issue-row" ${i===selected?'open id="focus-issue"':''}>
    <summary>${icon('bug')}<span><small>${esc([i.code,i.priority,i.severity].filter(Boolean).join(' · '))}</small><strong>${esc(i.title)}</strong></span>${arrow}</summary>
    <div class="stack"><p>${esc(i.summary||'Подробности в отчёте')}</p></div></details>`).join('');
  shell('board',`<article class="task-detail">
    <a class="go-back" href="${boardUrl(board.id)}">${icon('back')} ${planfixMode?'Баги Planfix':showingBugs?'Баги QA':'Задачи'} · ${esc(board.tag)}</a>
    <div class="between wrapline detail-head"><h1>${esc(t.name)}</h1>${pfButton(t.id,'№'+t.id+' в Planfix')}</div>
    <div class="sync-progress" role="status" hidden></div>
    ${board.error?`<p class="error">${esc(board.error)} Данные задачи от ${when(t.updated)}.</p>`:''}
    <div class="detail-grid">
      <div class="stack">
        <section class="box stack pf-checks">
          <div class="between wrapline"><h2>Чек-лист Planfix</h2>${resultLabel(t)}</div>
          ${t.readiness==='unknown'?'<p class="muted">Обновите задачу для загрузки вложенных пунктов.</p>':t.checklist?.length?`<progress value="${t.completed}" max="${t.total}" aria-label="Выполнение чек-листа"></progress>
            <div class="pf-tally">
              <span>Основных пунктов <b>${t.checklist.length}</b></span>
              <span>Выполнено подпунктов <b>${t.nestedDone||0} из ${t.nested||0}</b></span>
              <span class="${openBugs(pfIssues(t))?'pf-open':''}">Открыто багов Planfix <b>${openBugs(pfIssues(t))} из ${pfIssues(t).length}</b></span>
            </div>
            ${t.readiness==='reopened'?'<p class="return-note">Ранее все пункты были закрыты. После обновления появились незавершённые пункты.</p>':''}
            <div>${planfixRows(t.checklist,requested)}</div>`:
            '<p class="muted">В задаче нет подзадач и пунктов чек-листа. Задача не готова к релизу.</p>'}
        </section>
        <section class="box stack test-result">
          <div class="between wrapline"><h2>Отчёт QA</h2>${r?badge(r):'<span class="pill">Без отчёта</span>'}</div>
          ${r?`<p class="muted">Вердикт отчёта не влияет на готовность в Planfix.</p><p>${esc(r.decision||'Итоговый вердикт не указан')}</p>
            <div class="test-numbers"><span><b>${r.checks??'—'}</b>Критерии</span><span><b>${r.bugs??'—'}</b>Баги</span><span><b>${r.side??'—'}</b>Попутные</span><span><b>${r.technical??'—'}</b>Технические</span></div>
            <div class="between wrapline"><span class="muted">v${r.version} · ${date(r.day)} · ${esc(r.author)}</span>
            <a class="btn primary" href="${link(r)}">${icon('reports')}Открыть отчёт</a></div>`:
            `<p>${t.otherReport?'По задаче есть другие версии. Для этого релиза отчёт не определён.':'Отчёт по этой задаче ещё не опубликован.'}</p>
            <div class="row wrapline">${editable()?button('upload','Загрузить отчёт','upload','btn primary'):''}${t.otherReport?`<a href="/reports/${t.id}">Другой отчёт</a>`:''}</div>`}
        </section>
        ${r?`<section class="box"><h2>Баги из отчёта QA · ${t.issues.length}</h2>${bugRows||'<p class="muted">В этой версии багов по задаче нет.</p>'}</section>
        <section class="box"><h2>Проверки из отчёта · ${t.checks.length}</h2>${testRows(t.checks)}</section>`:''}
      </div>
      <aside class="box stack"><h2>Задача №${t.id}</h2>
        <dl><dt>Статус Planfix</dt><dd>${esc(t.status)}</dd><dt>Обновлено</dt><dd>${when(t.updated)}</dd>
        <dt>Релиз</dt><dd>${esc(board.tag)}</dd>${r?`<dt>Ветка</dt><dd>${esc(r.branch||'—')}</dd><dt>Сборка</dt><dd>${esc(r.frontend?.slice(0,12)||'—')}</dd>`:''}</dl>
        ${editable()&&session.connected?`<button class="btn" data-act="qa-sync" data-task="${t.id}">${icon('sync')}Обновить задачу</button>`:''}
        ${button('qa-copy','Ссылка на задачу','link')}
      </aside>
    </div></article>`);
  const focus=$('#focus-check')||$('#focus-issue');
  if(focus)focus.scrollIntoView({block:'center'});else window.scrollTo(0,0)
}
