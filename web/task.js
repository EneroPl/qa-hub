'use strict';
function testRows(checks){
  return checks.map(c=>`<div class="check-line"><strong>${esc(c.name)}</strong><div class="outcomes">${c.results.map(r=>
    `<span class="test-cell ${Object.hasOwn(cellNames,r.status)?r.status:''}">${esc(r.platform)} · ${esc(Object.hasOwn(cellNames,r.status)?cellNames[r.status]:r.status||'Нет результата')}</span>`).join('')}</div></div>`).join('')
}
function planfixRows(rows, focus){
  return rows.map(c=>{
    const status=c.status||(c.done?'Выполнено':'Не выполнено');
    const label=`<div class="pf-item ${c.done?'checked':''}" ${c.key&&c.key===focus?'id="focus-check"':''}>
      ${icon(c.done?'ok':c.bug?'bug':'dot')}
      <span>${c.status?pfButton(c.id,'№'+c.id):''}${esc(c.name)}
        ${c.bug&&c.status&&editable()?mediaButton(String(c.id)):''}
        ${c.reports?.length?`<span class="evidence-links">${c.reports.map(ref=>`<a href="${link(ref)}">${icon('reports')}Отчёт QA v${ref.version}${ref.rev>1?' · ред. '+ref.rev:''}</a>`).join('')}</span>`:''}
      </span><small>${esc(status)}</small>
    </div>`;
    if(!c.children?.length)return label;
    return `<div class="pf-branch">${label}<details open>
      <summary>${arrow} Подпункты ${c.nested?`· выполнено ${c.nestedDone} из ${c.nested}`:`· ${c.children.length}`}</summary>
      <div>${planfixRows(c.children,focus)}</div></details></div>`
  }).join('')
}

function taskPage(t){
  const r=t.report;
  const fromBook=editable()&&new URLSearchParams(location.hash.split('?')[1]).get('from')==='taskbook';
  const requested=new URLSearchParams(location.hash.split('?')[1]).get('issue');
  const selected=t.issues.find(i=>i.key===requested);
  const review=(i,remove)=>editable()?`<button type="button" class="text-btn issue-review" data-act="qa-review"
    data-key="${esc(i.key)}" data-action="${remove?'dismiss':'restore'}">${remove?'Удалить баг':'Восстановить'}</button>`:'';
  const removed=editable()&&t.removedIssues?.length?`<details class="removed-issues"><summary>Удалённые · ${t.removedIssues.length}</summary>
    ${t.removedIssues.map(i=>`<div class="between wrapline"><span>${esc(i.code)} · ${esc(i.title)}</span>${review(i,false)}</div>`).join('')}</details>`:'';
  const bugRows=t.issues.map(i=>`<details class="issue-row" ${i===selected?'open id="focus-issue"':''}>
    <summary>${icon('bug')}<span><small>${esc([i.code,i.priority,i.severity].filter(Boolean).join(' · '))}</small><strong>${esc(i.title)}</strong></span>${arrow}</summary>
    ${issueBody(i,review(i,true))}</details>`).join('');
  shell(fromBook?'taskbook':'board',`${fromBook?'<div class="book-focus"><aside class="book-side" hidden></aside>':''}<article class="task-detail">
    ${fromBook?`<a class="go-back" href="#taskbook">${icon('back')} К дашборду</a>`:
      `<a class="go-back" href="${boardUrl(board.id)}">${icon('back')} ${planfixMode?'Баги Planfix':showingBugs?'Баги QA':'Задачи'} · ${esc(board.tag)}</a>`}
    <div class="between wrapline detail-head"><h1>${esc(t.name)}</h1>${pfButton(t.id,'№'+t.id+' в Planfix')}</div>
    <div class="sync-progress" role="status" hidden></div>
    ${syncNote(board)}
    ${board.error?`<p class="error">${esc(board.error)} Данные задачи от ${when(t.updated)}.</p>`:''}
    <div class="detail-grid">
      <div class="stack">
        ${fromBook?bookBugGroups(t):''}
        <section class="box stack pf-checks">
          <div class="between wrapline"><h2>Чек-лист Planfix</h2>${resultLabel(t)}</div>
          ${fromBook?'':'<div class="kit-brief" hidden></div>'}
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
        ${r?`<section class="box"><h2>Баги QA без связи с Planfix · ${t.issues.length}</h2>${r.linked?`<p class="muted">Связано с Planfix · ${r.linked}. Ссылки на отчёты находятся в чек-листе выше.</p>`:''}${bugRows||(!r.linked?'<p class="muted">В этой версии багов по задаче нет.</p>':'')}${removed}</section>
        <section class="box"><h2>Проверки из отчёта · ${t.checks.length}</h2>${testRows(t.checks)}</section>`:''}
      </div>
      <aside class="box stack"><h2>Задача №${t.id}</h2>
        <dl><dt>Статус Planfix</dt><dd>${esc(t.status)}</dd><dt>Обновлено</dt><dd>${when(t.updated)}</dd>
        <dt>Релиз</dt><dd><a href="#releases/${board.id}">${esc(board.tag)}</a></dd>${r?`<dt>Ветка</dt><dd>${esc(r.branch||'—')}</dd><dt>Сборка</dt><dd>${esc(r.frontend?.slice(0,12)||'—')}</dd>`:''}</dl>
        ${editable()?`<div id="subscription">${subscriptionControl(board)}</div>`:''}
        ${editable()&&session.connected?`<button class="btn" data-act="qa-sync" data-task="${t.id}">${icon('sync')}Обновить задачу</button>`:''}
        ${button('qa-copy','Ссылка на задачу','link')}
      </aside>
    </div></article>${fromBook?'</div>':''}`);
  if(fromBook)showBookSidebar(board.id,t.id);
  const kitRoot=$('.task-detail .kit-brief');
  const release=board;
  setupKitCopy(kitRoot,release.tag,t,async (bugs,selection,context,device,plain)=>{
    if(!plain&&release.requestStamp&&editable()){
      const check=await api('board/'+release.id+'/'+t.id+'/test-request',{
        stamp:release.requestStamp,bugs:selection.map(b=>b.id),context,device
      });
      if(!kitRoot.isConnected||board!==release)return false;
      if(check.changed===false)return true;
      await route();
      toast('Данные задачи изменились. Проверьте новый список перед копированием.');
      return false
    }
    const latest=await api('board/'+release.id+'/'+t.id);
    if(!kitRoot.isConnected||board!==release)return false;
    const current=latest.tasks.find(item=>item.id===t.id);
    if(!current||latest.id!==release.id||latest.tag!==release.tag||current.name!==t.name||
       JSON.stringify(qaKitBugs(current))!==JSON.stringify(bugs)){
      await route();
      toast('Данные задачи изменились. Проверьте новый список перед копированием.');
      return false
    }
    return true
  },()=>api('board/'+release.id+'/'+t.id+'/test-context',undefined,{'X-QA':'1'}),release.id);
  const focus=$('#focus-check')||$('#focus-issue');
  if(focus)focus.scrollIntoView({block:'center'});else window.scrollTo(0,0)
}
