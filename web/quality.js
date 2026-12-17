'use strict';
let snapshotTimer;
function watchSnapshot(nav,rid,seq,errorText,qaSeq=0){
  clearTimeout(snapshotTimer);
  if(!me)return;
  async function poll(){
    if(nav!==navigation||!me)return;
    try{
      if(!document.hidden){
        const status=await api('quality/'+rid+'/state');
        if(nav!==navigation||!me)return;
        if(status.seq!==seq||status.error!==errorText||(status.qaSeq||0)!==qaSeq){
          if(dlg.open){
            // Keep edited Markdown, run selections and other drafts intact until the user closes the dialog.
            if(dlg.classList.contains('md-dialog')&&!$('[data-snapshot-changed]',dlg)){
              const note=document.createElement('div');
              note.className='md-alert';note.dataset.snapshotChanged='';
              note.setAttribute('role','status');
              note.textContent='Данные релиза обновились. Скопируйте свои правки перед закрытием. Страница обновится после закрытия окна.';
              $('.dhead',dlg).after(note)
            }
            dlg.addEventListener('close',poll,{once:true});
            return
          }
          if(!document.hidden&&!$('.menu,.panning,input:focus,select:focus,.sync-progress:not([hidden])')){
            const left=$('.lanes')?.scrollLeft||0,y=window.scrollY;
            const offsets=new Map([...document.querySelectorAll('.lane')].map(l=>[l.dataset.lane,$('.lane-body',l).scrollTop]));
            await route();
            if(navigation!==nav+1)return;
            if($('.lanes'))$('.lanes').scrollLeft=left;
            for(const lane of document.querySelectorAll('.lane'))$('.lane-body',lane).scrollTop=offsets.get(lane.dataset.lane)||0;
            window.scrollTo(0,y);
            return
          }
        }
      }
    }catch{ /* Preserve the last useful view until connectivity returns. */ }
    if(nav===navigation&&me)snapshotTimer=setTimeout(poll,30000)
  }
  snapshotTimer=setTimeout(poll,30000)
}

function scheduleLabel(r){
  if(!session.connected||r.automatic===undefined)return '';
  const minutes=session.releaseIntervalMinutes;
  if(minutes===null)return `<span class="schedule" title="Автообновление из Planfix отключено.">${icon('pause')}Только вручную</span>`;
  const tip=r.automatic?`Статусы и баги каждые ${minutes||15} минут. Полная сверка раз в час.`:'Обновите релиз вручную на доске. Если он снова активен в Planfix, автообновление возобновится.';
  return `<span class="schedule" title="${tip}">${icon(r.automatic?'sync':'pause')}${r.automatic?'Каждые '+(minutes||15)+' мин':'Только вручную'}</span>`
}

const activityNames={release:'Статус релиза',added:'Задача добавлена',removed:'Задача исключена',
  status:'Статус задачи',ready:'Задача готова',returned:'На доработку',progress:'Чек-лист изменён',
  found:'Новый баг',fixed:'Баг закрыт',reopened:'Баг открыт повторно',bugStatus:'Баг изменён',
  restored:'Баг снова в составе',bugRemoved:'Баг убран из задачи',renamed:'Название задачи'};
const qualityTime=stamp=>new Date(stamp*1000).toLocaleString('ru-RU',{
  day:'numeric',month:'short',hour:'2-digit',minute:'2-digit',timeZone:'Europe/Moscow'
});
const percentReady=point=>!point.total||point.ready==null?null:
  Math.min(point.ready===point.total?100:99.9,Math.round(1000*point.ready/point.total)/10);
const pctText=n=>n===null?'—':n.toLocaleString('ru')+'%';

function activityRows(events,rid){
  return events.map(e=>{
    const bad=['returned','reopened','found'].includes(e.kind),good=['ready','fixed'].includes(e.kind);
    const url=e.available?'#releases/'+rid+'/'+e.task+(e.issue&&e.kind!=='bugRemoved'?'?issue='+encodeURIComponent(e.issue):''):'';
    const text=`<span class="q-event-name">${e.task?'№'+esc(e.task)+' · ':''}${esc(e.title||e.name||'Релиз')}</span>`;
    const extra=[e.before,e.after].filter(Boolean).map(esc).join(' → ');
    return `<article class="q-event">
      <time>${qualityTime(e.created)}</time>
      <span class="q-kind ${bad?'negative':good?'positive':''}">${icon(bad?'fix':good?'ok':e.issue?'bug':'dot')}${esc(activityNames[e.kind]||e.kind)}</span>
      <div>${url?`<a href="${url}">${text} ${icon('next')}</a>`:text}
      ${e.title&&e.name?`<p>${esc(e.name)}</p>`:''}${extra?`<p>${extra}</p>`:''}</div></article>`
  }).join('')
}

function qualitySummary(data,rid){
  const c=data.counts, points=data.days, last=points.at(-1), current=percentReady(last);
  const stat=(symbol,title,value,caption,kind)=>`<section class="box q-metric">
    <div>${icon(symbol)}${title}</div><b>${value}</b>
    ${kind&&value?`<a href="#changes/${rid}?kind=${kind}">${caption} ${icon('next')}</a>`:`<span>${caption}</span>`}</section>`;
  const rows=points.map((d,idx)=>{
    const pct=percentReady(d), prev=idx?percentReady(points[idx-1]):null;
    const delta=prev===null||pct===null?null:Math.round((pct-prev)*10)/10;
    const change=delta===null?'—':(delta>0?'+':'')+delta.toLocaleString('ru')+' п. п.';
    return `<div class="q-day"><time datetime="${d.day}">${date(d.day)}</time>
      <progress value="${pct||0}" max="100" aria-label="Готовность ${date(d.day)}"></progress>
      <strong>${pctText(pct)}</strong><span>${d.ready??'—'} из ${d.total}</span>
      <small class="${delta>0?'positive':delta<0?'negative':''}">${change}</small></div>`
  }).reverse().join('');
  return `<div class="q-metrics">
    ${stat('board','Задач в релизе',data.tasks,`За всё время ${data.ever??data.tasks} · исключено ${c.removed||0}`)}
    ${stat('bug','Обнаружено багов',data.planfix+data.qa,`Planfix ${data.planfix} · только QA ${data.qa}`)}
    ${stat('fix','Возвраты на доработку',c.returned||0,c.returned?'Посмотреть возвраты':'После готовности задачи','returned')}
    ${stat('history','Баги открыты повторно',c.reopened||0,c.reopened?'Посмотреть события':'После закрытия в Planfix','reopened')}
  </div>
  <section class="box q-trend"><div class="between wrapline">
    <div><h2>Готовность по дням</h2><p class="muted">Последняя успешная сверка за день, МСК</p></div>
    <div class="q-current"><strong>${pctText(current)}</strong>Готово ${last.ready??'—'} из ${last.total}</div></div>
    <div class="q-days">${rows}</div>
    <p class="muted">${points.length===1?'Это первая точка. Изменение появится после сверки в другой день.':'Изменение в процентных пунктах рассчитано относительно предыдущего дня с данными.'}</p>
  </section>
  <section class="box q-note"><h2>Как считаем</h2>
    <p>Баги Planfix при первой сверке — <b>${data.baseline}</b>, новые за время наблюдения — <b>${data.planfix-data.baseline}</b>. Связанные с ними находки QA считаются один раз.</p>
    <p>Возврат фиксируем, когда у готовой задачи снова есть открытый пункт. Повторное открытие бага считаем по тому же пункту Planfix. Изменения между двумя сверками могут остаться незамеченными.</p>
  </section>`
}

async function qualityPage(nav,[,tab,raw,params]){
  const rid=Number(raw),release=session.releases.find(r=>r.id===rid);
  if(!release)throw Error('Релиз не найден.');
  const activity=tab==='changes', query=new URLSearchParams(params);
  const period=query.get('period')||'all',kind=query.get('kind')||'all';
  const path=cursor=>'quality/'+rid+(cursor?'/'+cursor:'')+'?'+new URLSearchParams({period,kind});
  const data=await api(path());
  if(nav!==navigation)return;
  board=release;
  const heading=activity?'Что изменилось':'Статистика';
  document.title=heading+' · '+release.tag+' · Yourgood QA';
  const options=(choices,v)=>Object.entries(choices).map(([value,name])=>`<option value="${value}" ${value===v?'selected':''}>${name}</option>`).join('');
  const filters=`<div class="q-filters">
    <select id="q-period" aria-label="Период">${options({all:'Всё время',last:'Последняя сверка',day:'За 24 часа',week:'За 7 дней'},period)}</select>
    <select id="q-kind" aria-label="Тип события">${options({all:'Все события',...activityNames},kind)}</select></div>`;
  const feed=`<section class="box q-feed">
    <div class="between wrapline"><h2>События Planfix</h2>${filters}</div>
    <div class="q-events">${activityRows(data.events,rid)}</div>
    ${data.events.length?'':`<div class="empty">${icon('history')}<h3>Изменений нет</h3><p class="muted">${period!=='all'||kind!=='all'?'Попробуйте другой период или тип события.':'События появятся, когда новые данные будут отличаться от предыдущей сверки.'}</p></div>`}
    <button class="btn" id="q-more" ${data.more?'':'hidden'}>Показать ещё</button></section>`;
  shell('board',`<section class="quality-view stack">
    <div class="between wrapline"><a class="go-back" href="#releases/${rid}">${icon('back')}К доске релиза</a>
      <label class="tag-picker">${icon('release')}${esc(release.tag)} ${icon('down')}<select aria-label="Выбрать релиз" id="release-picker">${releaseOptions(rid)}</select></label></div>
    <div class="between wrapline"><h1>${heading}</h1>
      <div class="segmented"><a href="#changes/${rid}" ${activity?'aria-current="page"':''}>${icon('history')}Изменения</a>
      <a href="#quality/${rid}" ${activity?'':'aria-current="page"'}>${icon('chart')}Статистика</a></div></div>
    <div class="q-caption muted">История с ${qualityTime(data.since)} · ${data.lastAuto===data.observed?'Автосверка':'Последняя сверка'} ${qualityTime(data.observed)} МСК</div>
    ${release.error?`<p class="error">${esc(release.error)} Показан последний успешный снимок.</p>`:''}
    ${activity?feed:qualitySummary(data,rid)}</section>`);
  $('#release-picker').onchange=e=>location.hash=tab+'/'+e.target.value;
  watchSnapshot(nav,rid,data.seq,release.error||'',data.qaSeq);
  if(!activity)return;
  $('#q-period').onchange=$('#q-kind').onchange=()=>{
    location.hash='changes/'+rid+'?'+new URLSearchParams({kind:$('#q-kind').value,period:$('#q-period').value})
  };
  let cursor=data.events.at(-1)?.id;
  $('#q-more').onclick=async e=>{
    const b=e.currentTarget;b.disabled=true;
    clearTimeout(snapshotTimer);
    try{
      const more=await api(path(cursor));
      if(nav!==navigation)return;
      $('.q-events').insertAdjacentHTML('beforeend',activityRows(more.events,rid));
      cursor=more.events.at(-1)?.id;
      b.hidden=!more.more
    }catch(err){error(err)}finally{b.disabled=false}
  }
}
