"""Versioned release plans and explicit, separately published test runs."""
import hashlib
import json
import re
import time
from collections import namedtuple
from functools import lru_cache

from . import mdreports as md, storage
from .planfix import BUG
from .storage import Problem, location
from .reports import safe

ROW=re.compile(r'- \[([ x!?\-])\] \*\*([A-Za-z0-9_.-]{1,200})\*\* (.+)')
MARKER=re.compile(r'^- План: ([a-f0-9]{64})$',re.M)
STATES={'x':'passed','!':'failed','?':'blocked','-':'skipped'}
SIDE=re.compile(r'^(?:\[\s*)?(?:попутн(?:о|ая|ый|ое|ые)|техническое замечание|incidental)\b',re.I)
AUTO_ID=re.compile(r'^[0-9]+-(?:qa|pf)-')
Evidence=namedtuple('Evidence','task report bugs checks notes filtered')


def digest(value):
    return hashlib.sha256(value.encode()).hexdigest()


# Regression is a narrower projection than the general report browser. An untagged
# historical file needs an explicit task binding, never just a unique task number.
def _release_map(board):
    path=storage.DATA/'release-map.json'
    if not path.is_file():
        return {}
    groups=json.loads(path.read_text('utf-8-sig'))
    group=groups.get(board['tag'],{})
    url=group.get('planfix','')
    if url and url.rstrip('/').split('/')[-1]!=str(board['id']):
        return {}
    return {str(t):{'','-','—',*map(str,group.get('aliases',[]))} for t in group.get('tasks',[])}


def _label(value):
    return re.sub(r'^(?:релиз\s*)?v?\s*','',str(value or '').strip(),flags=re.I).casefold()


def _report(history,tid,tag,bindings):
    fallback=None
    for item in history:
        if item.get('legacy') or str(item['task'])!=tid:
            continue
        label=_label(item.get('release'))
        if label==_label(tag):
            return item
        if fallback is None and label in bindings.get(tid,()):
            fallback=item
    return fallback


def _title(text):
    return BUG.sub('',' '.join(str(text or '').split())).lstrip(']: \t—-').casefold()


def _belongs(item,tid,tag):
    return str(item.get('task',tid))==tid and (not item.get('release') or _label(item['release'])==_label(tag))


def _outside(item):
    return (item.get('incidental') or item.get('technical') or
            any(SIDE.match(safe(item.get(k))) for k in ('kind','precondition','name','title')))


@lru_cache(maxsize=32)
def _qa_inputs(tid,tag,path,hidden=()):
    data=md.registry(path) if path else {'issues':[],'checks':[]}
    primary,extra=[],[]
    for number,issue in enumerate(data['issues'],1):
        if number in hidden:
            continue
        (extra if _outside(issue) or not _belongs(issue,tid,tag) else primary).append(issue)
    # A side observation on a regular criterion does not cancel another, direct bug.
    other_refs={str(i['criterion']) for i in extra if i.get('criterion')}
    other_refs.difference_update(str(i['criterion']) for i in primary if i.get('criterion'))
    other_names={_title(i['title']) for i in extra if i.get('title') and _belongs(i,tid,tag)}
    other_names.difference_update(_title(i.get('title')) for i in primary)
    checks=[(n,c) for n,c in enumerate(data['checks'],1)
            if _belongs(c,tid,tag) and not _outside(c) and str(c['id']) not in other_refs]
    kept={str(c['id']) for _,c in checks}
    notes=[i for i in primary if not i.get('criterion') or str(i['criterion']) in kept]
    filtered=len(checks)!=len(data['checks']) or len(notes)!=len(data['issues'])
    return checks,notes,other_names,filtered


def _task_inputs(task,tag,report,path):
    hidden=tuple((report or {}).get('dismissed',[]))
    checks,notes,other_names,filtered=_qa_inputs(task['id'],tag,path,hidden)
    # Match only a complete title inside this task, never a fragment in a description.
    bugs=[]
    for n,bug in enumerate(task['planfixIssues'],1):
        title=_title(bug['title'])
        if title not in other_names and not SIDE.match(title):
            bugs.append((n,bug))
    return Evidence(task,report,bugs,checks,notes,filtered or len(bugs)!=len(task['planfixIssues']))


def _inputs(db,board,records=None):
    bindings=_release_map(board)
    if records is None:
        records={g['task']:g for g in storage.catalog(db)}
    for task in sorted(board['tasks'],key=lambda t:int(t['id'])):
        tid=task['id']
        history=records.get(tid,{}).get('history',[])
        report=_report(history,tid,board['tag'],bindings)
        path=None
        if report:
            row=db.execute('SELECT sha FROM reports WHERE id=? AND task=?',(report['id'],tid)).fetchone()
            path=location(row[0]) if row else None
            if not path or not path.is_file():
                report=path=None
        yield _task_inputs(task,board['tag'],report,path)


def scope(db,board):
    """Expose just the membership and document references used for this plan."""
    tasks=[]
    for item in _inputs(db,board):
        task=item.task
        report=item.report
        ref=None
        if report:
            ref=dict(id=report['id'],task=task['id'],release=board['tag'],
                     version=report['version'],rev=report['rev'],format=report.get('format','html'))
        tasks.append(dict(id=task['id'],report=ref,otherReport=not ref and bool(task['report'] or task['otherReport'])))
    status=board['regression']
    state=dict(saved=status['saved'],outdated=status.get('outdated',False))
    if 'result' in status:
        state['result']=dict(stale=status['result']['stale'],rev=status['result']['rev'])
    return dict(id=board['id'],tag=board['tag'],tasks=tasks,regression=state)


def source(board,inputs):
    # Preserve the fingerprint of clean saved plans, invalidate ones with excluded evidence.
    items=[]
    for item in inputs:
        t=item.task
        report_id=item.report['id'] if item.report else None
        bugs=[b for _,b in item.bugs]
        if item.filtered:
            report_id=('direct',report_id)
            if item.report and item.report.get('dismissed'):
                report_id=(*report_id,item.report['dismissed'])
            bugs=item.bugs
        items.append((t['id'],t['name'],t['treeLoaded'],bugs,report_id))
    return digest(json.dumps([board['tag'],sorted(items)],sort_keys=True))


def latest(db,rid,kind,include_text=False):
    fields='d.*' if include_text else 'd.rev,d.source,d.plan,d.summary,d.created'
    return db.execute(f'''SELECT {fields},u.name AS author FROM regression_docs d JOIN users u ON u.id=d.uid
                         WHERE rid=? AND kind=? ORDER BY rev DESC LIMIT 1''',(rid,kind)).fetchone()


def summary(db,board,records=None):
    inputs=list(_inputs(db,board,records))
    rid=board['id']
    result=latest(db,rid,'results')
    plan=latest(db,rid,'plan')
    data=dict(saved=bool(plan),missing=sum(b['description'] is None for item in inputs for _,b in item.bugs))
    if result or plan:
        fingerprint=source(board,inputs)
        data['outdated']=bool(plan and plan['source']!=fingerprint)
        if result:
            data['result']=dict(**json.loads(result['summary']),author=result['author'],created=result['created'],
                                rev=result['rev'],stale=result['source']!=fingerprint or
                                bool(plan and result['plan']!=plan['plan']))
    return data


def stamp(text):
    return digest(MARKER.sub('- План: '+'0'*64,text).rstrip())


def generate(db,board,inputs=None):
    if inputs is None:
        inputs=_inputs(db,board)
    rid=board['id']
    lines=[f"# Регресс {board['tag']}",'',f"- Релиз: {rid}",'- План: '+'0'*64,'',
           '> Для каждой проверки поставьте [x] — пройдена, [!] — ошибка, [?] — заблокирована или [-] — пропущена.',
           '> При необходимости добавьте комментарий под проверкой. Не меняйте идентификаторы.']
    if any(not t['treeLoaded'] for t in board['tasks']):
        lines.extend(['','> Есть задачи без полного дерева Planfix. Обновите релиз перед прогоном.'])
    for task,report,bugs,checks,notes,_ in inputs:
        tid=task['id']
        if not bugs and not checks and not notes:
            continue
        lines.extend(['',f"## №{tid} · {safe(task['name'],500)}"])
        for i,bug in bugs:
            key=f"{tid}-{bug['key']}-{i}"
            lines.extend(['',f"- [ ] **{key}** {safe(bug['title'],550)}",
                          f"  - Planfix: {bug['code']} · {safe(bug['status'])}"])
            value=bug['description']
            note='Описание ещё не загружено. Обновите релиз из Planfix.' if value is None else 'Описание отсутствует в Planfix.'
            lines.append('  - Описание: '+(value or note).replace('\n','\n    '))
        if not checks and not notes:
            continue
        lines.extend(['',f"### Отчёт QA · v{report['version']} · {report.get('day','')}"])
        for i,c in checks:
            key=f"{tid}-qa-{report['id']}-{i}"
            lines.extend(['',f"- [ ] **{key}** {safe(c.get('name') or c['id'],500)}"])
            for label,field in [('Роль','role'),('Условия','precondition'),('Шаги','actions'),('Ожидание','expected')]:
                if c.get(field):
                    lines.append(f"  - {label}: "+str(c[field]).strip().replace('\r','').replace('\n','\n    '))
            platforms=', '.join(f"{safe(p)}={safe(v.get('status'))}" for p,v in md.cells(c))
            if platforms:
                lines.append('  - В предыдущей проверке: '+platforms)
        if notes:
            lines.extend(['','### Замечания из отчёта QA'])
        for issue in notes:
            ref=issue.get('criterion')
            lines.append(f"- {safe(issue['id'])}"+(f" · {safe(ref)}" if ref else '')+
                         f" · {safe(issue.get('title'),500)} — {safe(issue.get('summary'),8000)}")
    if not any(ROW.fullmatch(s) for s in lines):
        lines.extend(['','Нет багов Planfix или проверок из отчётов QA для этого релиза.'])
    text='\n'.join(lines)+'\n'
    if len(text.encode())>md.LIMIT:
        raise Problem('План превышает 2 МиБ. Данные не обрезаны.',413)
    return MARKER.sub('- План: '+stamp(text),text,count=1)


def rows(text,rid):
    md.require(re.findall(r'^- Релиз: (.*)$',text,re.M)==[str(rid)] and len(MARKER.findall(text))==1,
               'Проверьте номер релиза и строку «План».')
    entries={}
    for line in text.split('\n'):
        if line.startswith('- ['):
            m=ROW.fullmatch(line)
            md.require(m and m[2] not in entries and m[3].strip(),'Некорректный или повторный пункт. Формат — «- [ ] **ID** Название».')
            entries[m[2]]=(m[1],m[3])
    return entries


def validate_scope(text,entries,required,board):
    members={t['id'] for t in board['tasks']}
    md.require(required.keys()<=entries.keys(),'В плане должны остаться все проверки текущего релиза.')
    md.require(not any(AUTO_ID.match(k) for k in entries.keys()-required.keys()),
               'Есть проверка вне состава текущего регресса. Пересоберите план.')
    md.require(all(tid in members for tid in re.findall(r'^##\s+№\s*([0-9]+)\b',text,re.M)),
               'В плане есть задача из другого релиза.')


def access(db,board,kind,raw=None,user=None,match=None):
    rid=board['id']
    saved=latest(db,rid,'plan',True)
    run=latest(db,rid,'results',True)
    inputs=list(_inputs(db,board))
    fingerprint=source(board,inputs)
    stale=bool(saved and saved['source']!=fingerprint)
    # Never offer a stale saved plan as the active test list. Keep its revision in storage.
    fresh=generate(db,board,inputs)
    plan=saved['body'] if saved and not stale else fresh
    stamp_id=MARKER.search(plan)[1]
    # Both writes use the validator of GET plan.md. Each accepted run advances it.
    original=run['body'] if raw is None and kind=='results' and run else plan
    revisions=(saved['rev'] if saved else 0,run['rev'] if run else 0)
    etag='"'+digest(original+json.dumps(revisions)+fingerprint)+'"'
    if raw is None:
        if kind=='results' and not run:
            raise Problem('Результат ещё не опубликован.',404)
        value=fresh if kind=='generated' else original
        return value,etag,stale
    if kind=='generated':
        raise Problem('Автоматический план доступен только для чтения.',405)
    if not match or match!=etag:
        raise Problem('Документ или исходные данные изменились. Скопируйте свои изменения и откройте актуальную версию.',409)
    text=md.decode(raw)
    entries=rows(text,rid)
    if kind=='results' and (stale or MARKER.search(text)[1]!=stamp_id):
        raise Problem('План изменился. Сформируйте актуальный план и проверьте результаты.',409)
    flags=[value[0] for value in entries.values()]
    base=rows(plan,rid)
    validate_scope(text,entries,rows(fresh,rid),board)
    summary_data={}
    if kind=='plan':
        md.require(MARKER.search(text)[1] in {stamp_id,MARKER.search(fresh)[1]},'Идентификатор плана не совпадает с релизом.')
        md.require(all(v==' ' for v in flags),'В плане допустимы только пустые отметки. Для статусов опубликуйте результат.')
        stamp_id=stamp(text)
        text=MARKER.sub('- План: '+stamp_id,text,count=1)
        rev=saved['rev']+1 if saved else 1
    else:
        md.require(all(t['treeLoaded'] for t in board['tasks']),'Обновите неполные данные Planfix.')
        md.require(entries and entries.keys()==base.keys(),'Список проверок не совпадает с текущим планом.')
        md.require(all(entries[k][1]==base[k][1] for k in entries),'Название проверки отличается от плана.')
        md.require(' ' not in flags,'Остались проверки без результата.')
        md.require(any(v!='-' for v in flags),'Нельзя опубликовать полностью пропущенный прогон.')
        summary_data={name:flags.count(key) for key,name in STATES.items()}
        summary_data['total']=len(entries)
        rev=run['rev']+1 if run else 1
    db.execute('INSERT INTO regression_docs VALUES(?,?,?,?,?,?,?,?,?)',
               (rid,kind,rev,text,fingerprint,stamp_id,json.dumps(summary_data),user['id'],int(time.time())))
    return dict(rev=rev,summary=summary_data)
