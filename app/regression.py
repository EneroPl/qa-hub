"""Versioned release plans and explicit, separately published test runs."""
import hashlib
import json
import re
import time

from . import mdreports as md
from .storage import Problem, location
from .reports import safe

ROW=re.compile(r'- \[([ x!?\-])\] \*\*([A-Za-z0-9_.-]{1,200})\*\* (.+)')
MARKER=re.compile(r'^- План: ([a-f0-9]{64})$',re.M)
STATES={'x':'passed','!':'failed','?':'blocked','-':'skipped'}


def digest(value):
    return hashlib.sha256(value.encode()).hexdigest()


def source(board):
    # Keep timestamps and user preferences out of the fingerprint.
    items=sorted((t['id'],t['name'],t['treeLoaded'],t['planfixIssues'],(t['report'] or {}).get('id'))
                 for t in board['tasks'])
    return digest(json.dumps([board['tag'],items],sort_keys=True))


def latest(db,rid,kind,include_text=False):
    fields='d.*' if include_text else 'd.rev,d.source,d.plan,d.summary,d.created'
    return db.execute(f'''SELECT {fields},u.name AS author FROM regression_docs d JOIN users u ON u.id=d.uid
                         WHERE rid=? AND kind=? ORDER BY rev DESC LIMIT 1''',(rid,kind)).fetchone()


def summary(db,board):
    rid=board['id']
    result=latest(db,rid,'results')
    plan=latest(db,rid,'plan')
    data=dict(saved=bool(plan),missing=sum(b['description'] is None for t in board['tasks'] for b in t['planfixIssues']))
    if result or plan:
        fingerprint=source(board)
        data['outdated']=bool(plan and plan['source']!=fingerprint)
        if result:
            data['result']=dict(**json.loads(result['summary']),author=result['author'],created=result['created'],
                                rev=result['rev'],stale=result['source']!=fingerprint or
                                bool(plan and result['plan']!=plan['plan']))
    return data


def stamp(text):
    return digest(MARKER.sub('- План: '+'0'*64,text).rstrip())


def generate(db,board):
    rid=board['id']
    lines=[f"# Регресс {board['tag']}",'',f"- Релиз: {rid}",'- План: '+'0'*64,'',
           '> Для каждой проверки поставьте [x] — пройдена, [!] — ошибка, [?] — заблокирована или [-] — пропущена.',
           '> При необходимости добавьте комментарий под проверкой. Не меняйте идентификаторы.']
    if any(not t['treeLoaded'] for t in board['tasks']):
        lines.extend(['','> Есть задачи без полного дерева Planfix. Обновите релиз перед прогоном.'])
    for task in sorted(board['tasks'],key=lambda t:int(t['id'])):
        tid=task['id']
        report=task['report']
        if not task['planfixIssues'] and not report:
            continue
        lines.extend(['',f"## №{tid} · {safe(task['name'],500)}"])
        for i,bug in enumerate(task['planfixIssues'],1):
            key=f"{tid}-{bug['key']}-{i}"
            lines.extend(['',f"- [ ] **{key}** {safe(bug['title'],550)}",
                          f"  - Planfix: {bug['code']} · {safe(bug['status'])}"])
            value=bug['description']
            note='Описание ещё не загружено. Обновите релиз из Planfix.' if value is None else 'Описание отсутствует в Planfix.'
            lines.append('  - Описание: '+(value or note).replace('\n','\n    '))
        if not report:
            continue
        sha=db.execute('SELECT sha FROM reports WHERE id=?',(report['id'],)).fetchone()[0]
        data=md.registry(location(sha))
        lines.extend(['',f"### Отчёт QA · v{report['version']} · {report.get('day','')}"])
        for i,c in enumerate(data['checks'],1):
            key=f"{tid}-qa-{report['id']}-{i}"
            lines.extend(['',f"- [ ] **{key}** {safe(c.get('name') or c['id'],500)}"])
            for label,field in [('Роль','role'),('Условия','precondition'),('Шаги','actions'),('Ожидание','expected')]:
                if c.get(field):
                    lines.append(f"  - {label}: "+str(c[field]).strip().replace('\r','').replace('\n','\n    '))
            platforms=', '.join(f"{safe(p)}={safe(v.get('status'))}" for p,v in md.cells(c))
            if platforms:
                lines.append('  - В предыдущей проверке: '+platforms)
        if data['issues']:
            lines.extend(['','### Замечания из отчёта QA'])
        for issue in data['issues']:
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
    md.require(text.split('\n').count(f'- Релиз: {rid}')==1 and len(MARKER.findall(text))==1,
               'Проверьте номер релиза и строку «План».')
    entries={}
    for line in text.split('\n'):
        if line.startswith('- ['):
            m=ROW.fullmatch(line)
            md.require(m and m[2] not in entries and m[3].strip(),'Некорректный или повторный пункт. Формат — «- [ ] **ID** Название».')
            entries[m[2]]=(m[1],m[3])
    return entries


def access(db,board,kind,raw=None,user=None,match=None):
    rid=board['id']
    saved=latest(db,rid,'plan',True)
    run=latest(db,rid,'results',True)
    plan=saved['body'] if saved else generate(db,board)
    stamp_id=MARKER.search(plan)[1]
    fingerprint=source(board)
    stale=bool(saved and saved['source']!=fingerprint)
    original=run['body'] if kind=='results' and run else plan
    etag='"'+digest(original+str(saved['rev'] if saved else 0)+str(run['rev'] if run else 0)+fingerprint)+'"'
    if raw is None:
        if kind=='results' and not run:
            raise Problem('Результат ещё не опубликован.',404)
        value=generate(db,board) if kind=='generated' and saved else original
        return value,etag,stale
    if kind=='generated':
        raise Problem('Автоматический план доступен только для чтения.',405)
    if not match or match!=etag:
        raise Problem('Документ или исходные данные изменились. Скопируйте свои изменения и откройте актуальную версию.',409)
    text=md.decode(raw)
    entries=rows(text,rid)
    flags=[value[0] for value in entries.values()]
    base=rows(plan,rid)
    summary_data={}
    if kind=='plan':
        required=rows(generate(db,board),rid)
        md.require(required.keys()<=entries.keys(),'В плане должны остаться все проверки текущего релиза.')
        md.require(all(v==' ' for v in flags),'В плане допустимы только пустые отметки. Для статусов опубликуйте результат.')
        stamp_id=stamp(text)
        text=MARKER.sub('- План: '+stamp_id,text,count=1)
        rev=saved['rev']+1 if saved else 1
    else:
        if stale or MARKER.search(text)[1]!=stamp_id:
            raise Problem('План изменился. Сформируйте актуальный план и проверьте результаты.',409)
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
