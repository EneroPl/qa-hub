'use strict';

async function fetchMarkdown(url,body,etag){
  const response=await fetch(url,body===undefined?{}:{
    method:'POST',headers:{'Content-Type':'text/markdown; charset=utf-8','X-QA':'1','If-Match':etag},body
  });
  if(!response.ok){
    if(response.status===401){me=null;login()}
    const info=await response.json().catch(()=>({}));
    throw Error(info.error||'Не удалось получить документ.')
  }
  if(body!==undefined)return response.json();
  return {text:await response.text(),etag:response.headers.get('etag'),stale:response.headers.get('X-Plan-Stale')==='1'}
}

const marksMD={' ':'Не проверено',x:'Пройдено','!':'Ошибка','?':'Блокировка','-':'Пропуск'};
const itemMD=/^- \[([ x!?-])\] \*\*([A-Za-z0-9_.-]{1,200})\*\* (.+)$/;
// Only render the supported text subset. Never interpolate raw HTML, URLs or image tags.
function renderMarkdown(text,running=false){
  const inline=s=>esc(s).replace(/\*\*([^*\n]+)\*\*/g,'<strong>$1</strong>').replace(/\x60([^\x60\n]+)\x60/g,'<code>$1</code>');
  return text.split('\n').map((line,i)=>{
    const heading=line.match(/^(#{1,4}) (.+)$/);
    if(heading)return `<h${heading[1].length}>${inline(heading[2])}</h${heading[1].length}>`;
    const item=line.match(itemMD);
    if(item){
      const control=running?`<select data-line="${i}" aria-label="Результат ${item[2]}">${Object.entries(marksMD).map(([value,label])=>
        `<option value="${value}" ${value===item[1]?'selected':''}>${label}</option>`).join('')}</select>`:
        `<span class="md-state">${item[1]===' '?'☐':marksMD[item[1]]}</span>`;
      return `<div class="md-case" data-state="${item[1]}"><div><small>${item[2]}</small><strong>${inline(item[3])}</strong></div>${control}</div>`
    }
    if(line.startsWith('> '))return `<blockquote>${inline(line.slice(2))}</blockquote>`;
    if(line.startsWith('- План: '))return `<div class="md-id" title="${esc(line.slice(8))}">План · ${esc(line.slice(8,20))}</div>`;
    const field=line.match(/^( *)(?:- )([^:]{1,32}): (.*)$/);
    if(field)return `<p class="md-field"><b>${esc(field[2])}</b> ${inline(field[3])}</p>`;
    if(line.startsWith('- '))return `<p>• ${inline(line.slice(2))}</p>`;
    return line.trim()?`<p>${inline(line)}</p>`:''
  }).join('')
}

function regressionPanel(data={}){
  const r=data.result;
  const state=!r?'none':r.stale?'old':r.failed||r.blocked?'bad':r.skipped?'partial':'good';
  const label={none:data.saved?'План сохранён':'Нет результатов',old:'План изменился',bad:'Есть проблемы',partial:'Есть пропуски',good:'Без проблем'}[state];
  const details=r?['Пройдено '+r.passed+'/'+r.total,r.failed&&'Ошибок '+r.failed,
    r.blocked&&'Блокировок '+r.blocked,r.skipped&&'Пропусков '+r.skipped].filter(Boolean).join('  ·  '):
    data.outdated?'План требует обновления':data.saved?'Открыть план проверок':'Сформировать план проверок';
  return `<button class="release-run ${state}" data-act="${r?'qa-results':'qa-plan'}" title="${r?'Открыть результаты':'Открыть план'}">
    <span class="run-icon">${icon(state==='good'?'ok':state==='bad'?'bug':'test')}</span>
    <span><span class="run-title">Регресс <b>${label}</b></span><span class="run-description">${details}</span></span>${icon('next')}</button>`
}

async function regressionDialog(release,results){
  const base='/api/releases/'+release.id+'/regression/';
  const role=editable(),data=release.regression||{};
  let kind=results?'results':'plan',editing=false,running=false,changed=false,busy=false;
  let doc,source,generated=false;
  modal('Регресс · '+release.tag,'<p class="md-loading">Загружаем документ…</p>');
  dlg.classList.add('md-dialog');
  const body=$('.inside',dlg);
  const alive=()=>dlg.open&&body.isConnected;
  const discard=()=>!changed||source===doc.text||confirm('Закрыть без сохранения изменений?');
  dlg.oncancel=e=>{if(alive()&&(busy||!discard()))e.preventDefault()};
  dlg.addEventListener('close',()=>{
    if(!body.isConnected||dlg.open)return;
    dlg.oncancel=null;
    dlg.replaceChildren()
  },{once:true});
  $('.dhead button',dlg).onclick=e=>{
    e.stopPropagation();if(!busy&&discard())dlg.close()
  };
  const fetchDoc=async name=>{
    const result=await fetchMarkdown(base+name+'.md');
    if(!alive())return;
    doc=result;
    source=doc.text;
    generated=name==='generated'||(!results&&doc.stale);
    changed=generated;
    editing=running=false;
    kind=results?'results':'plan';
    draw()
  };
  const counts=()=>source.split('\n').map(l=>itemMD.exec(l)?.[1]).filter(Boolean);
  function progress(){
    const items=counts(),left=items.filter(v=>v===' ').length;
    $('.md-count',body).textContent=running?`Заполнено ${items.length-left} из ${items.length}`:`Проверок · ${items.length}`;
    const send=$('[data-md=publish]',body);
    if(send)send.disabled=!!left||!items.length;
    const start=$('[data-md=start]',body);
    if(start)start.disabled=!items.length||doc.stale||changed;
    const save=$('[data-md=save]',body);
    if(save)save.disabled=!changed
  }
  function draw(){
    const canEdit=role&&!results;
    const action=(key,label,symbol,cls='btn')=>`<button type="button" class="${cls}" data-md="${key}">${symbol?icon(symbol):''}${label}</button>`;
    const alert=results?(data.result?.stale?'Результат относится к предыдущему плану. ':'')+
      (data.result?`Прогон №${data.result.rev} · ${when(data.result.created)} · ${data.result.author}`:''):
      doc.stale?'Данные изменились. Показан новый план по текущему составу релиза. '+(role?'Сохраните его перед прогоном.':'План ждёт сохранения тестировщиком.'):
      data.missing?'В снимке есть баги без загруженных описаний. Чтобы получить описания, обновите релиз из Planfix.':
      generated?'Это новый план. Предыдущая версия останется в истории после сохранения.':'';
    $('#dialog-title').textContent=(results?'Результаты регресса':running?'Прогон':'План регресса')+' · '+release.tag;
    body.innerHTML=`<div class="md-tools">
      <div class="md-switch">${action('view','Просмотр','eye',editing?'':'selected')}${canEdit?action('edit','Редактировать','list',editing?'selected':''):''}</div>
      <div class="md-files">${action('copy','Скопировать','link')}${action('download','Скачать .md','download')}</div>
    </div>
    ${alert?`<div class="md-alert">${esc(alert)}
      ${canEdit&&!running&&data.missing&&session.connected?action('descriptions','Загрузить описания','sync','text-btn'):''}</div>`:''}
    ${editing?'<textarea id="md-source" spellcheck="false" aria-label="Исходный Markdown"></textarea>':
        `<article class="md-preview">${renderMarkdown(source,running)}</article>`}
    <div class="error" role="alert"></div>
    <div class="md-foot"><span class="md-count"></span>
      ${canEdit?running?`<label class="btn">${icon('upload')}Загрузить .md<input hidden type="file" id="md-import" accept=".md,text/markdown"></label>
        ${action('back','К плану') }${action('publish','Опубликовать результат','ok','btn primary')}`:
        `${data.saved||changed?action('reset','Пересобрать','sync','text-btn'):''}
        ${action('save','Сохранить план')}${action('start','Начать прогон','play','btn primary')}`:
        action('close','Закрыть')}
    </div>`;
    if(editing){
      const input=$('#md-source');
      input.value=source;
      input.oninput=()=>{source=input.value;changed=generated||source!==doc.text;progress()};
      input.focus()
    }
    progress()
  }
  function fail(e){
    if(alive())$('.error',body).textContent=e.message
  }
  body.onchange=async e=>{
    if(busy)return;
    const el=e.target;
    if(el.matches('select[data-line]')){
      const lines=source.split('\n');
      lines[el.dataset.line]=lines[el.dataset.line].replace(/^- \[.\]/,'- ['+el.value+']');
      source=lines.join('\n');changed=source!==doc.text;
      el.closest('.md-case').dataset.state=el.value;
      progress()
    }
    if(el.id==='md-import'&&el.files.length){
      try{
        const file=el.files[0];
        if(file.size>2097152||!file.name.toLowerCase().endsWith('.md'))throw Error('Нужен документ .md до 2 МиБ.');
        const imported=new TextDecoder('utf-8',{fatal:true}).decode(await file.arrayBuffer());
        if(!alive()||!discard())return;
        source=imported.replace(/\r\n?/g,'\n');changed=true;editing=false;draw()
      }catch(err){fail(err)}
    }
  };
  body.onclick=async e=>{
    const btn=e.target.closest('[data-md]');
    if(!btn||busy)return;
    const act=btn.dataset.md;
    if(act==='close'){dlg.close();return}
    if(act==='view'||act==='edit'){editing=act==='edit';draw();return}
    if(act==='download'){
      const url=URL.createObjectURL(new Blob([source],{type:'text/markdown;charset=utf-8'}));
      const link=document.createElement('a');link.href=url;
      link.download=`regression-${release.tag}-${kind}.md`;link.click();
      setTimeout(()=>URL.revokeObjectURL(url),5000);return
    }
    if(act==='copy'){
      try{await navigator.clipboard.writeText(source);btn.textContent='Скопировано'}
      catch{
        const temp=document.createElement('textarea');temp.value=source;body.append(temp);temp.select();
        if(document.execCommand('copy')){btn.textContent='Скопировано';temp.remove()}
        else fail(Error('Скопируйте выделенный текст вручную.'))
      }
      return
    }
    if(!role||results)return;
    if(act==='start'){kind='results';running=true;editing=false;draw();return}
    if(act==='back'){
      if(discard()){kind='plan';running=editing=changed=false;source=doc.text;draw()}
      return
    }
    busy=true;
    body.inert=true;
    try{
      if(act==='descriptions'&&discard()){
        let state=await api('sync',{release:release.id,descriptions:true});
        const started=state.started;
        while(state.running&&state.started===started){
          btn.textContent=`Загружаем описания · ${state.done} из ${state.total||'…'}`;
          await new Promise(resolve=>setTimeout(resolve,1300));
          if(!alive())return;
          state=await api('sync')
        }
        if(state.error||state.started!==started)throw Error(state.error||'Данные изменились. Откройте план повторно.');
        changed=false;dlg.close();await route();
        if($('.release-summary')&&board.id===release.id)await regressionDialog(board,false);
        return
      }
      if(act==='reset'&&discard())await fetchDoc('generated');
      if(act==='save'||act==='publish'){
        await fetchMarkdown(base+kind+'.md',source,doc.etag);
        if(!alive())return;
        changed=false;dlg.close();await route();
        toast(act==='save'?'План сохранён':'Результаты регресса опубликованы')
      }
    }catch(err){if(act==='descriptions')btn.textContent='Повторить загрузку';fail(err)}
    finally{busy=false;body.inert=false}
  };
  try{await fetchDoc(kind)}
  catch(e){if(alive())body.innerHTML=`<p class="error">${esc(e.message)}</p>`}
}

function issueBody(issue,action=''){
  const field=(label,value,tone='')=>`<section class="issue-field ${tone}"><h4>${label}</h4>
    ${value?`<div>${esc(value)}</div>`:'<span class="muted">Не указано</span>'}</section>`;
  const media=(issue.media||[]).map(m=>{
    const url=esc(m.url),label=esc(m.label);
    return `<figure>${m.mime.startsWith('video/')?
      `<video controls playsinline preload="none" aria-label="${label}" src="${url}"></video>`:
      `<a href="${url}" target="_blank" rel="noopener"><img loading="lazy" src="${url}" alt="${label}"></a>`}
      <figcaption><span>${label}</span><a class="small-btn" aria-label="Скачать · ${label}" href="${url}" download>${icon('download')}</a></figcaption></figure>`
  }).join('');
  return `<div class="issue-body">
    <button class="btn copy-issue" type="button" data-act="planfix-copy">${icon('link')}Скопировать в Planfix</button>
    ${issue.note?'<p class="issue-note">'+esc(issue.note)+'</p>':''}
    ${field('Окружение',issue.environment)}
    ${issue.steps?`<details class="reproduce"><summary>Шаги воспроизведения</summary><div>${esc(issue.steps)}</div></details>`:''}
    <div class="issue-results">${field('Ожидаемый результат',issue.expected,'expected')}
    ${field('Фактический результат',issue.actual||issue.summary,'actual')}</div>
    ${issue.reproduced?field('Воспроизведение',issue.reproduced):''}
    ${issue.retests?field('Ретесты',issue.retests,'retests'):''}
    <section class="issue-assets"><h4>Медиа</h4>${media?'<div>'+media+'</div>':'<span class="muted">Нет вложений</span>'}</section>
    ${action?'<div class="issue-actions">'+action+'</div>':''}</div>`
}

function reportView(chunks){
  return chunks.map(i=>i.markdown!==undefined?renderMarkdown(i.markdown):
    `<details class="issue-row" open><summary>${icon('bug')}<span>
      <small>${esc([i.kind,i.code,i.priority,i.severity,i.criterion&&'Проверка '+i.criterion].filter(Boolean).join(' · '))}</small>
      <strong>${esc(i.title)}</strong></span>${arrow}</summary>${issueBody(i)}</details>`).join('')
}

async function copyIssue(b){
  const row=b.closest('.issue-row'),body=b.closest('.issue-body');
  const title=$('summary strong',row).textContent.replace(/\s*\((?:фронт|бек|бэк)\)/gi,'').trim();
  const plain=[title],html=['<p><b>'+esc(title)+'</b></p>'];
  for(const section of body.querySelectorAll('.issue-field:not(.retests),.reproduce,.issue-assets')){
    const heading=$('h4,summary',section).textContent;
    const assets=[...section.querySelectorAll('figcaption')];
    if(assets.length){
      plain.push(heading+'\n'+assets.map(a=>a.textContent+' — '+$('a',a).href).join('\n'));
      html.push('<p><b>'+esc(heading)+'</b><br>'+assets.map(a=>'<a href="'+esc($('a',a).href)+'">'+esc(a.textContent)+'</a>').join('<br>')+'</p>');
      continue
    }
    let text=$('div',section)?.textContent;
    if(!text)continue;
    if(section.classList.contains('reproduce')&&!/^\d+[.)]/m.test(text)){
      text=text.split('\n').map((s,i)=>(i+1)+'. '+s).join('\n')
    }
    plain.push(heading+'\n'+text);
    html.push('<p><b>'+esc(heading)+'</b><br>'+esc(text).replace(/\n/g,'<br>')+'</p>')
  }
  const text=plain.join('\n\n');
  try{
    if(navigator.clipboard?.write&&window.ClipboardItem){
      await navigator.clipboard.write([new ClipboardItem({
        'text/plain':new Blob([text],{type:'text/plain'}),
        'text/html':new Blob(['<div style="color:#000">'+html.join('')+'</div>'],{type:'text/html'})
      })])
    }else await navigator.clipboard.writeText(text);
    toast('Скопировано для Planfix'+(body.querySelector('figure')?' · медиа по ссылкам QA Hub':''))
  }catch{
    modal('Скопировать в Planfix','<p>Выделенный текст можно скопировать вручную.</p><textarea readonly rows="12" aria-label="Текст бага"></textarea>');
    const field=$('textarea',dlg);field.value=text;field.select()
  }
}
document.addEventListener('toggle',e=>{
  if(e.target.matches?.('details.issue-row:not([open])'))for(const v of e.target.querySelectorAll('video'))v.pause()
},true);
