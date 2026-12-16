"""Resume the requesting tester's last explicit selection against the current snapshot."""
import hashlib
import json
import re
from urllib.parse import parse_qs

from . import board, taskcontext
from .storage import Problem

ROUTE = re.compile(r'/api/kit/tasks/([1-9][0-9]{0,9})/retest(/context)?')
REGISTER = re.compile(r'/api/board/([1-9][0-9]{0,9})/([1-9][0-9]{0,9})/test-request')


def eligible(task):
    # Tasks, checklist items and local QA findings can have the same numeric ID.
    bugs={}
    for bug in task['planfixIssues']:
        match=re.fullmatch('pf-(task|item)-([1-9][0-9]*)',bug['key'])
        if not match:
            continue
        key=match[2] if match[1]=='task' else bug['key']
        status=' '.join((bug.get('status') or '').split())
        bugs.setdefault(key,dict(id=key,title=bug['title'],status=status,done=bool(bug.get('done')),
                                 description=bug.get('description') or ''))
    for issue in task.get('issues',[]):
        bugs['qa-'+issue['key']]=issue
    return bugs


def stamp(view):
    task=view['tasks'][0]
    raw=json.dumps([view['id'],view['tag'],task['id'],task['name'],eligible(task)],sort_keys=True)
    return hashlib.sha256(raw.encode()).hexdigest()


def register(db,uid,rid,tid,args):
    ids=args.get('bugs')
    device=args.get('device','all')
    if device not in ('all','pc','android','ios'):
        raise Problem('Неизвестный тип устройства.',422)
    if (not isinstance(ids,list) or not ids or not all(isinstance(key,str) for key in ids)
            or len(set(ids))!=len(ids) or type(args.get('context')) is not bool):
        raise Problem('Выберите баги для тестирования.',422)
    view=board.build(db,rid,tid)
    if args.get('stamp')!=stamp(view):
        return dict(changed=True)
    if not set(ids)<=eligible(view['tasks'][0]).keys():
        raise Problem('Баг недоступен для проверки.',409)
    db.execute('''INSERT INTO kit_requests(uid,rid,task,tag,bugs,context,device) VALUES(?,?,?,?,?,?,?)
                  ON CONFLICT(uid,rid,task) DO UPDATE SET tag=excluded.tag, bugs=excluded.bugs,
                  context=excluded.context,device=excluded.device''',
               (uid,rid,tid,view['tag'],json.dumps(ids),args['context'],device))
    return dict(changed=False)


def resume(request,db,uid,tid,context):
    if request.post:
        raise Problem('Ретест доступен только для чтения.',405)
    args=parse_qs(request.env.get('QUERY_STRING',''),keep_blank_values=True)
    if args and (set(args)!={'tag'} or len(args['tag'])!=1 or not args['tag'][0]):
        raise Problem('Укажите один тег релиза.')
    tag=args['tag'][0] if args else None
    db.execute('BEGIN')
    rows=[row for row in db.execute('''SELECT q.*,r.items FROM kit_requests q JOIN releases r
             ON r.id=q.rid AND q.tag=r.tag WHERE q.uid=? AND q.task=? AND (? IS NULL OR q.tag=?)''',
             (uid,tid,tag,tag)) if tid in json.loads(row['items'])]
    if not rows:
        raise Problem('Нет задания для этого аккаунта и задачи.',404)
    if len(rows)>1:
        raise Problem('Задача встречается в нескольких релизах. Уточните тег.',409)
    row=rows[0]
    view=board.build(db,row['rid'],tid)
    task=view['tasks'][0]
    if view['error'] or not task['treeLoaded']:
        raise Problem('Последняя сверка не завершена. Обновите данные задачи в QA Hub.',409)
    current=eligible(task)
    bugs=[]
    for key in json.loads(row['bugs']):
        bug=current.get(key)
        if key.isdecimal() and bug and not bug['done'] and bug['status'].lower()=='в ретест':
            bugs.append(dict(id=key,status='В ретест',title=bug['title'],description=bug['description']))
    result=dict(task=tid,rid=row['rid'],tag=row['tag'],title=task['name'],synced=view['synced'],
                bugs=bugs,contextAvailable=bool(bugs and row['context']),report=None,device=row['device'])
    if task.get('report'):
        result['report']={k:task['report'].get(k) for k in ('version','rev','verdict')}
    if not context:
        return request.respond(result)
    if not result['contextAvailable']:
        raise Problem('Контекст для этого ретеста недоступен.',404)
    # End the read snapshot before doing I/O and before the cache takes its own writer lock.
    db.commit()
    fresh=taskcontext.load(db,row['rid'],tid,uid)
    return request.respond(dict(task=tid,rid=row['rid'],tag=row['tag'],context=fresh))
