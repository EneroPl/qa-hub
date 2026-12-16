'use strict';

function saveBlob(blob,name){
  const a=document.createElement('a');
  a.download=name;a.href=URL.createObjectURL(blob);
  document.body.append(a);a.click();a.remove();
  setTimeout(()=>URL.revokeObjectURL(a.href),30000)
}

function mediaFilename(prefix,index,mime){
  const ext=mime==='image/jpeg'?'jpg':mime.split('/')[1];
  return prefix+'-'+String(index+1).padStart(2,'0')+'.'+ext
}

function mediaList(files=[]){
  const seen=new Set();
  return files.filter(f=>{
    const key=f.sha256||f.url.split('/').pop().split('.')[0];
    if(seen.has(key))return false;
    seen.add(key);
    return true
  })
}

async function downloadArchive(button,prefix,files,notify){
  button.disabled=true;
  notify('Собираем архив…');
  try{
    const response=await fetch('/api/media/archive',{method:'POST',headers:{'Content-Type':'application/json','X-QA':'1'},
      body:JSON.stringify({prefix,files:files.map(f=>f.url)})});
    if(!response.ok)throw Error((await response.json()).error);
    if(response.headers.get('content-type')!=='application/zip')throw Error('Сервис не вернул архив.');
    const blob=await response.blob();
    if(!button.isConnected)return;
    saveBlob(blob,prefix+'.zip');
    notify('Архив готов. Файлов — '+files.length+'.')
  }catch(e){notify(e.message||'Не удалось скачать ZIP. Попробуйте ещё раз.')}
  finally{button.disabled=false}
}

function mediaButton(id,count=0){
  return '<button type="button" class="open-media" hidden data-media="'+esc(id)+'" title="Показать медиа">'+icon('paperclip')+
    '<span>Медиа'+(count?' · '+count:'')+'</span></button>'
}

function mediaGallery(title,prefix,initial,load){
  const modal=document.createElement('dialog');
  modal.className='media-dialog';
  modal.setAttribute('aria-label','Медиа · '+title);
  modal.innerHTML='<div class="kit-top"><div><h2>Медиа</h2><p class="kit-note">'+esc(title)+'</p></div>'+
    '<button type="button" class="kit-close" aria-label="Закрыть медиа">'+icon('close')+'</button></div>'+
    '<div class="media-body"><div class="media-info" role="status"></div><div class="media-grid"></div></div>'+
    '<div class="kit-bottom"><span class="kit-note" role="status"></span><button type="button" class="media-archive" disabled>'+
    icon('download')+'Скачать ZIP</button></div>';
  document.body.append(modal);
  const grid=$('.media-grid',modal),info=$('.media-info',modal),zip=$('.kit-bottom button',modal);
  const notify=text=>$('.kit-bottom .kit-note',modal).textContent=text;
  const close=()=>modal.close();
  $('.kit-close',modal).onclick=close;
  window.addEventListener('hashchange',close);
  modal.onclose=()=>{window.removeEventListener('hashchange',close);modal.remove()};
  modal.showModal();

  function display(files,warnings=[],pending=false){
    const partial=warnings.length>0;
    info.textContent=pending?'Загружаем медиа…':warnings.join(' ');
    info.classList.toggle('kit-warning',partial);
    if(partial&&load){
      const retry=document.createElement('button');
      retry.type='button';retry.className='media-repeat';retry.textContent='Повторить';retry.onclick=refresh;
      info.append(' ',retry)
    }
    zip.disabled=pending||!files.length;
    zip.innerHTML=icon('download')+(partial?'ZIP доступных':'Скачать ZIP')+(files.length?' · '+files.length:'');
    zip.onclick=()=>downloadArchive(zip,prefix,files,notify);
    notify(files.some(f=>f.mime.startsWith('image/'))?'Нажмите на снимок, чтобы увеличить.':'');
    grid.innerHTML=files.map((file,i)=>{
      const image=file.mime.startsWith('image/'),name=mediaFilename(prefix,i,file.mime);
      const url=esc(file.url),label=esc(file.label);
      return '<figure>'+(image?'<a href="'+url+'" target="_blank" rel="noopener"><img loading="lazy" src="'+url+'" alt="'+label+'"></a>':
        '<video controls playsinline preload="metadata" src="'+url+'" aria-label="'+label+'"></video>')+
        '<figcaption><strong>'+label+'</strong><small>'+name+'</small><div>'+
        (image?'<button type="button">'+icon('copy')+'Копировать</button>':'')+
        '<a href="'+url+'" download="'+name+'">'+icon('download')+'Скачать</a></div></figcaption></figure>'
    }).join('');
    for(const button of grid.querySelectorAll('button'))button.onclick=()=>copyScreenshot(button,notify);
    for(const el of grid.querySelectorAll('video,img'))el.onerror=()=>notify('Файл не открылся. Обновите вложения или скачайте оригинал.')
  }
  async function refresh(){
    display(initial,[],true);
    try{
      const result=await load();
      if(!modal.open)return;
      if(!result.files.length&&!result.warnings.length){close();toast('Вложения больше недоступны.');return}
      display(result.files,result.warnings)
    }catch(e){if(modal.open)display(initial,[e.message||'Не удалось загрузить медиа.'])}
  }
  if(load)refresh();else display(initial)
}

// A gallery is opened only on demand. The list and the Markdown preview do not fetch bug files.
function taskMedia(release,task,bugs){
  const loaded=new Map(),known=new Map(),pending=new Set();
  const byId=new Map(bugs.map(b=>[b.id,b]));
  const endpoint=id=>'board/'+release+'/'+task.id+'/bug-media/'+id;
  const remote=bug=>editable()&&session.connected&&/^\d+$/.test(bug.id);
  const local=bug=>mediaList(bug.media);
  let running=false,page;
  function paint(button,bug){
    const count=loaded.get(bug.id)?.files.length??local(bug).length;
    button.hidden=!count&&!known.get(bug.id);
    if(!button.hidden)$('span',button).textContent='Медиа'+(count?' · '+count:'')
  }
  function render(bug){
    if(!page.isConnected)return;
    for(const el of document.querySelectorAll('[data-media="'+bug.id+'"]'))paint(el,bug)
  }
  // Look up visible rows one at a time. The page and the dialog share the result.
  async function scan(){
    if(running)return;
    running=true;
    try{
      for(const bug of pending){
        pending.delete(bug);
        if(!page.isConnected)break;
        if(known.has(bug.id)||!document.querySelector('[data-media="'+bug.id+'"]'))continue;
        try{
          const result=await api(endpoint(bug.id)+'?check=1',undefined,{'X-QA':'1'});
          if(String(result.bug)===bug.id&&!loaded.has(bug.id)){
            known.set(bug.id,result.available===true);
            render(bug)
          }
        }catch{ /* A failed check cannot confirm an attachment. Retry on the next visit. */ }
      }
    }finally{running=false}
  }
  function bind(root,update=()=>{}){
    page??=root;
    const observer=new IntersectionObserver(entries=>{
      for(const entry of entries){
        if(!entry.isIntersecting)continue;
        observer.unobserve(entry.target);
        const button=entry.target.querySelector('[data-media]');
        if(button&&byId.has(button.dataset.media))pending.add(byId.get(button.dataset.media))
      }
      scan()
    });
    for(const button of root.querySelectorAll('[data-media]')){
      const bug=byId.get(button.dataset.media);
      if(!bug)continue;
      paint(button,bug);
      if(button.hidden&&remote(bug)&&!known.has(bug.id)){
        observer.observe(button.closest('.kit-choice,.pf-item,details')||button.parentElement)
      }
      button.onclick=()=>{
        const initial=local(bug),cached=loaded.get(bug.id);
        const load=remote(bug)&&(!cached||cached.warnings.length||Date.now()>=cached.until)?async()=>{
          const result=await api(endpoint(bug.id),undefined,{'X-QA':'1'});
          if(String(result.bug)!==bug.id)throw Error('Данные бага изменились. Откройте задачу заново.');
          const group={files:mediaList([...initial,...result.files]),warnings:result.warnings||[],until:Date.now()+15*60*1000};
          loaded.set(bug.id,group);
          known.set(bug.id,group.files.length>0);
          if(root.isConnected){render(bug);update()}
          return group
        }:null;
        mediaGallery(bug.label+' · '+bug.title,'bug-'+bug.id,cached?.files||initial,load)
      }
    }
    return ()=>observer.disconnect()
  }
  return {bind,files:bug=>loaded.get(bug.id)?.files||local(bug)}
}
