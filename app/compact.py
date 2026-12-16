"""Small QA Kit responses. Expand only requested evidence, never infer a test outcome."""
import json
import re
from datetime import datetime, timezone

from . import mdreports as md, regression, storage
from .mdreports import require
from .storage import Problem

MARKS={'pass':'x','fail':'!','blocked':'?','skip':'-'}
OUTCOMES=('Исправлен','Повторяется','Частично исправлен','Повторно открыт','Не проверен','Заблокирован')


def line(value):
    require(isinstance(value,str) and value.strip(),'Не указано обязательное текстовое поле.')
    return ' '.join(value.split())


def selected_report(db,rid,task):
    release=db.execute('SELECT tag,items FROM releases WHERE id=?',(rid,)).fetchone()
    if not release or task not in json.loads(release['items']):
        raise Problem('Задачи нет в этом релизе.',404)
    tag=release['tag']
    reports=storage.catalog(db,task)
    bindings=regression._release_map(dict(id=rid,tag=tag))
    ref=regression._report(reports[0]['history'],task,tag,bindings) if reports else None
    if not ref:
        raise Problem('Отчёта для этого релиза нет.',404)
    row=db.execute('SELECT * FROM reports WHERE id=?',(ref['id'],)).fetchone()
    path=storage.location(row['sha'])
    if not path.is_file():
        raise Problem('Отчёт не найден.',404)
    return ref,path,tag


def brief(ref,path,tag,bug):
    data=md.registry(path)
    hidden=set(ref.get('dismissed',[]))
    bugs=[b for n,b in enumerate(data['issues'],1) if n not in hidden and
          not regression._outside(b) and regression._belongs(b,ref['task'],tag)]
    result=dict(task=ref['task'],release=tag,version=ref['version'],rev=ref['rev'],
                format=ref.get('format','html'),verdict=ref.get('verdict'),title=ref['title'])
    if bug is None:
        result['bugs']=[dict(id=b['id'],title=b.get('title'),criterion=b.get('criterion')) for b in bugs]
        result['checks']=len(data['checks'])
        return result
    issue=next((b for b in bugs if str(b['id'])==bug),None)
    if not issue:
        raise Problem('Такого активного бага QA нет.',404)
    result['bug']={k:issue[k] for k in ('id','title','summary','criterion','severity','priority','platforms') if k in issue}
    criterion=next((c for c in data['checks'] if c['id']==issue.get('criterion')
                    and regression._belongs(c,ref['task'],tag)),None)
    if criterion:
        result['check']={k:criterion[k] for k in ('id','name','role','precondition','actions','expected') if k in criterion}
        result['check']['cells']={p:v.get('status') for p,v in md.cells(criterion)}
    return result


def observations(ref,path,tag,entries):
    if ref.get('format')!='md':
        raise Problem('Архивная версия доступна только для чтения.',409)
    text=md.render(path,ref)
    data=md.parse(text)
    require(data['task']==ref['task'] and data['release']==tag,'Отчёт другой задачи или релиза.')
    bugs={b['id']:b for n,b in enumerate(data['issues'],1)
          if n not in ref.get('dismissed',()) and not regression._outside(b)}
    checks={c['id']:c for c in data['checks']}
    changes={}
    seen=set()
    require(isinstance(entries,list) and entries,'Добавьте наблюдения по багам.')
    for entry in entries:
        require(isinstance(entry,dict),'Ожидается объект наблюдения.')
        key,platform=line(entry.get('bug')),line(entry.get('platform'))
        require(key in bugs and (key,platform) not in seen,'Посторонний или повторный баг и платформа.')
        seen.add((key,platform))
        bug=bugs[key]
        devices=bug['platforms'] or checks.get(bug.get('criterion'),{}).get('cells') or md.PLATFORMS
        require(platform in devices and entry.get('status') in OUTCOMES,'Проверьте платформу и статус ретеста.')
        timestamp=line(entry.get('time',datetime.now(timezone.utc).isoformat(timespec='seconds')))
        try:
            datetime.fromisoformat(timestamp.replace('Z','+00:00'))
        except ValueError:
            raise Problem('Проверьте время ретеста.',422) from None
        note=' · '.join([timestamp,platform,line(entry.get('build')),entry['status'],line(entry.get('note'))])
        changes.setdefault(key,[]).append('  Ретест · '+note)
    lines=text.split('\n')
    for i in reversed(range(len(lines))):
        section=md.PART.fullmatch(lines[i])
        if section and section[2] in changes:
            pos=next(j for j in range(i+1,len(lines)) if lines[j].startswith('- Описание: '))+1
            while pos<len(lines) and (lines[pos].startswith('  ') or not lines[pos].strip()):
                pos+=1
            while not lines[pos-1].strip():
                pos-=1
            lines[pos:pos]=changes.pop(section[2])
    require(not changes,'Не найдена секция бага.')
    return '\n'.join(lines).encode()


def plan_items(text,board,item):
    expected=regression.rows(text,board['id'])
    members={t['id'] for t in board['tasks']}
    current=None
    items=[]
    detail=[]
    capture=False
    for line_text in text.split('\n'):
        section=re.match(r'^## №(\d+)\b',line_text)
        if section:
            current=section[1]
            require(current in members,'Задача вне релиза.')
        row=regression.ROW.fullmatch(line_text)
        if row:
            key=row[2]
            tid=key.partition('-')[0] if regression.AUTO_ID.match(key) else current
            require(tid is None or tid in members,'Проверка вне релиза.')
            capture=key==item
            if not item or capture:
                items.append(dict(id=key,task=tid,name=row[3]))
        elif capture:
            if line_text.startswith('  '):
                detail.append(line_text[2:])
            elif line_text.strip():
                capture=False
    if item:
        if item not in expected:
            raise Problem('Пункт плана не найден.',404)
        items[0]['detail']='\n'.join(detail)
    return items


def result_text(text,rid,entries):
    expected=regression.rows(text,rid)
    require(isinstance(entries,list) and entries,'Нужны результаты по каждому пункту.')
    marks={}
    for entry in entries:
        require(isinstance(entry,dict),'Ожидается объект результата.')
        key,status=line(entry.get('id')),line(entry.get('status'))
        require(key in expected and key not in marks and status in MARKS,'Проверьте ID, повторы и статус.')
        marks[key]=(MARKS[status],line(entry.get('note')))
    require(marks.keys()==expected.keys(),'Не все пункты проверены.')
    lines=[]
    for value in text.split('\n'):
        row=regression.ROW.fullmatch(value)
        if row:
            flag,note=marks[row[2]]
            value=f'- [{flag}] **{row[2]}** {row[3]}\n  > {note}'
        lines.append(value)
    return '\n'.join(lines).encode()
