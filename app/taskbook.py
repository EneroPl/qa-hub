"""Personal subscriptions. All transitions are derived from committed Planfix snapshots."""
import json
import re
import time

from . import planfix
from .storage import Problem


def normalized(value):
    return ' '.join(value.casefold().replace('ё','е').split())


def closed(status):
    # Completed work leaves the personal queue even if Planfix can still send a retest.
    return not planfix.scheduled(status) or normalized(status) in {
        'выполнена','выполнен','выполнено','выполненная','выполненный','done'}


TEST_NAME=re.compile(r'^\[?\s*(?:тест(?:ирование|ы)?|ретест|qa|test(?:ing)?|retest)(?=\W|$)',re.I)
RETEST={'в ретест','на ретест','ретест','на ретесте','в ретесте','на повторное тестирование'}
DONE={'выполнена','выполненная','выполненна','выполнен','выполненный','выполнено'}


def work_nodes(tag,item):
    """Recognize only direct QA work, never an arbitrary second child or a nested bug."""
    minor=tag.split('.')[1] if '.' in tag else ''
    prefix=re.compile(r'^'+re.escape(minor)+r'(?=\s|:|$)') if minor.isdecimal() else None
    tests,development=[],[]
    for node in planfix.task_checks(item) or []:
        name=node['name'].strip()
        if planfix.BUG.match(name):
            continue
        if TEST_NAME.match(name) or (prefix and prefix.match(name)):
            tests.append(node)
        elif 'status' in node:
            development.append(node)
    return tests,development


def lane(development):
    """One row per subscribed task, even with separate front-end and back-end work."""
    if not development:
        return 'Очередь'
    pending={normalized(n['status']) for n in development
             if not n['done'] and normalized(n['status']) not in DONE}
    if not pending:
        return 'Выполненная'
    if pending & {'в работе','in progress','в разработке','на доработке'}:
        return 'В работе'
    if pending & {'на паузе','пауза','отложена','приостановлена','paused'}:
        return 'На паузе'
    if pending <= {'на ревью','на проверке','review','in review'}:
        return 'На ревью'
    return 'Очередь'


def signals(tag,item,tested):
    """One transition per QA subtask. A queue or a bug fix alone is not a handoff."""
    tests,development=work_nodes(tag,item)
    active={}
    for n in tests:
        stage=normalized(n.get('status',''))
        if stage in RETEST:
            active['retest',n['id']]=f"Тестовая подзадача №{n['id']} · {n['status']}"
        if n['done'] or stage in RETEST or stage in {'в работе','на ревью','тестирование'}:
            tested=True
    if (item.get('treeLoaded') and not tests and not tested
            and (normalized(item['status']) in DONE or lane(development)=='Выполненная')):
        active['first',None]='Разработка выполнена, тестовой подзадачи ещё нет'
    return tested,active


WORK={'в работе','in progress'}
TESTING={'тестирование','на тестировании','тестирую'}


def testing_lane(item,tests,development,open_bugs,tested,started=None):
    """One QA column per parent. Only a direct test can signal a retest."""
    if not item.get('treeLoaded') or planfix.task_checks(item) is None:
        return 'Ожидание','Нужно обновить подзадачи'
    pending=[t for t in tests if not t['done']]
    states={normalized(t.get('status','')) for t in pending}
    if states & RETEST:
        return 'На ретест',''
    if states & TESTING:
        return 'Тестирую',''
    working=[t for t in pending if normalized(t.get('status','')) in WORK]
    if working:
        # Generic "in progress" can be the initial state of an auto-assigned test.
        # A later transition or evidence under this test distinguishes actual work.
        if started is None or any(str(t['id']) in started or any(
                child['done'] or planfix.BUG.match(child['name'])
                for child in planfix.walk(t.get('children',[]))) for t in working):
            return 'Тестирую',''
        return 'На тест','Тест назначен, начало проверки ещё не подтверждено'
    dev=lane(development)
    ready=dev=='Выполненная' or (not development and normalized(item['status']) in DONE)
    if not tests:
        if not tested and (ready or normalized(item['status']) in DONE):
            return 'На тест','Нужна тестовая подзадача'
        if tested:
            return 'Ожидание','Тестовая подзадача больше не видна'
    if states & {'на тест','передано на тест','готово к тестированию'}:
        return 'На тест',''
    if tests and not pending:
        if open_bugs:
            return 'Ожидание','Тест закрыт, остались открытые баги'
        if any(not n['done'] for n in planfix.walk(tests)):
            return 'Ожидание','Остались незакрытые пункты теста'
        return 'Проверено',''
    if states & {'очередь','в очереди','queue'} and ready:
        return 'На тест',''
    if states - {'очередь','в очереди','queue'}:
        return 'Ожидание','Тест · '+', '.join(dict.fromkeys(n.get('status') or 'Без статуса' for n in pending))
    return 'Ожидание',('Нет теста и разработки' if not development else
                       {'На ревью':'Идёт ревью разработки','В работе':'Идёт разработка',
                        'На паузе':'Разработка на паузе'}.get(dev,'Разработка в очереди'))


def card(release,tid,item,since,employee=None,tested=False,started=None):
    tests,development=work_nodes(release['tag'],item)
    mapping=item.get('assignments',{})
    mine=[t for t in tests if employee and (mapping.get(str(t['id'])) or {}).get('id')==employee]
    personal=mine or tests
    statuses=list(dict.fromkeys(n.get('status') or ('Выполнено' if n['done'] else 'Не выполнено') for n in personal))
    bugs=[n for n in planfix.walk(planfix.task_checks(item) or []) if planfix.BUG.match(n['name'])]
    opened=sum(not n['done'] for n in bugs)
    counts={}
    for bug in bugs:
        stage=bug.get('status') or ('Выполнено' if bug['done'] else 'Открыт')
        counts[stage]=counts.get(stage,0)+1
    qa,reason=testing_lane(item,personal,development,opened,tested,started)
    return dict(id=tid,release=release['id'],tag=release['tag'],name=item['name'],since=since,
                status=lane(development),tests=statuses,
                development=[dict(id=n['id'],status=n['status']) for n in development],
                openBugs=opened,bugCounts=counts,qaStatus=qa,qaReason=reason,
                testIds=[n['id'] for n in personal],testDone=sum(t['done'] for t in personal),
                observing=bool(employee and tests and not mine),personal=bool(mine and len(mine)<len(tests)))


def membership(db,uid,data,tid):
    """Decorate only the signed-in user's board, never a shared snapshot or QA Kit response."""
    watched={r[0] for r in db.execute('SELECT task FROM active_subscriptions WHERE uid=? AND rid=?',(uid,data['id']))}
    data['subscriptionClosed']=closed(data['status'])
    if tid:
        data['subscribed']=tid in watched
    else:
        for t in data['tasks']:
            t['subscribed']=t['id'] in watched


def unread(db,uid):
    return db.execute('SELECT count(*) FROM active_chronicle WHERE uid=? AND viewed IS NULL',(uid,)).fetchone()[0]


def subscribe(db,uid,args):
    rid,tid,active=args.get('release'),args.get('task'),args.get('subscribe')
    if (type(rid) is not int or not 0<rid<10**10 or not isinstance(tid,str)
            or not re.fullmatch('[1-9][0-9]{0,9}',tid) or type(active) is not bool):
        raise Problem('Укажите релиз, задачу и действие с подпиской.')
    if not active:
        # Remember deliberate opt-outs even when the tester follows manually today.
        db.execute('''INSERT OR IGNORE INTO unfollowed SELECT uid,rid,task FROM subscriptions
                      WHERE uid=? AND rid=? AND task=?''',(uid,rid,tid))
        db.execute('DELETE FROM subscriptions WHERE uid=? AND rid=? AND task=?',(uid,rid,tid))
    else:
        release=db.execute('SELECT * FROM releases WHERE id=?',(rid,)).fetchone()
        source=json.loads(release['items']).get(tid) if release else None
        if source is None:
            raise Problem('Задачи нет в этом релизе.',404)
        if closed(release['status']):
            raise Problem('Релиз уже завершён или в архиве.',409)
        db.execute('DELETE FROM unfollowed WHERE uid=? AND rid=? AND task=?',(uid,rid,tid))
        db.execute('DELETE FROM auto_follows WHERE uid=? AND rid=? AND task=?',(uid,rid,tid))
        add(db,uid,rid,tid,release['tag'],source)
    return dict(subscribed=active,unread=unread(db,uid))


def add(db,uid,rid,tid,tag,source,*,automatic=False):
    now=int(time.time())
    if not db.execute('INSERT OR IGNORE INTO subscriptions VALUES(?,?,?,?)',(uid,rid,tid,now)).rowcount:
        return False
    tested=db.execute('SELECT 1 FROM tested_tasks WHERE rid=? AND task=?',(rid,tid)).fetchone()
    _,active_now=signals(tag,source,bool(tested))
    # An assignment is one durable event, even with no browser connected.
    # If it arrives with a handoff, mark that notice instead of counting it twice.
    if automatic and not active_now:
        active_now['added',None]='Вам назначена тестовая подзадача в Planfix.'
    for (kind,_),reason in active_now.items():
        if automatic and kind!='added':
            kind='added_'+kind
            automatic=False
        db.execute('''INSERT INTO chronicle(uid,rid,task,kind,reason,created)
                      VALUES(?,?,?,?,?,?)''',(uid,rid,tid,kind,reason,now))
    return True


def mark(db,uid,args):
    key=args.get('id')
    if type(key) is not int or not 0<key<2**63 or type(args.get('read')) is not bool:
        raise Problem('Выберите уведомление и отметку прочтения.')
    if not db.execute('UPDATE chronicle SET viewed=? WHERE uid=? AND id=? AND rid NOT IN (SELECT rid FROM paused_releases)',
                      (int(time.time()) if args['read'] else None,uid,key)).rowcount:
        raise Problem('Уведомление не найдено.',404)
    return dict(unread=unread(db,uid))


def track_test_starts(db,rid,tid,tag,previous,current):
    if not previous.get('treeLoaded') or not current.get('treeLoaded'):
        return
    before={str(t['id']):t for t in work_nodes(tag,previous)[0]}
    after={str(t['id']):t for t in work_nodes(tag,current)[0]}
    for key in before.keys() | after.keys():
        prior,latest=before.get(key),after.get(key)
        def owner(source):
            return (source.get('assignments',{}).get(key) or {}).get('id')
        if (not prior or not latest or latest['done'] or owner(previous)!=owner(current)
                or normalized(latest.get('status','')) not in WORK):
            if prior and normalized(prior.get('status','')) in WORK:
                db.execute('DELETE FROM test_starts WHERE rid=? AND task=? AND test=?',(rid,tid,key))
            continue
        if normalized(prior.get('status','')) not in WORK and owner(current):
            db.execute('''INSERT OR IGNORE INTO test_starts
                          SELECT a.uid,a.rid,a.task,? FROM auto_follows a
                          JOIN planfix_accounts p ON p.uid=a.uid
                          WHERE a.rid=? AND a.task=? AND p.employee=?''',(key,rid,tid,owner(current)))


def observe(db,release,items,old,now):
    """The release, subscriptions and new notifications change in the same transaction."""
    rid,tag=release['id'],release['tag']
    if not planfix.scheduled(release['status']):
        db.execute('DELETE FROM paused_releases WHERE rid=?',(rid,))
        db.execute('DELETE FROM subscriptions WHERE rid=?',(rid,))
        return
    for tid in old.keys()-items.keys():
        db.execute('DELETE FROM subscriptions WHERE rid=? AND task=?',(rid,tid))
    seen={r[0] for r in db.execute('SELECT task FROM tested_tasks WHERE rid=?',(rid,))}
    pause=db.execute('SELECT signals FROM paused_releases WHERE rid=?',(rid,)).fetchone()
    if closed(release['status']):
        # Keep manual choices and their chronicle. Automatic follows are rebuilt from assignments.
        if not pause:
            baseline={tid:list(signals(tag,item,tid in seen)[1]) for tid,item in old.items()}
            db.execute('INSERT INTO paused_releases VALUES(?,?)',(rid,json.dumps(baseline)))
        db.execute('''DELETE FROM subscriptions WHERE rid=? AND (uid,task) IN
                      (SELECT uid,task FROM auto_follows WHERE rid=?)''',(rid,rid))
        return
    if pause:
        baseline=json.loads(pause['signals'])
        db.execute('DELETE FROM paused_releases WHERE rid=?',(rid,))
    for tid,item in items.items():
        tested,before=tid in seen,{}
        if tid in old:
            tested,before=signals(tag,old[tid],tested)
            track_test_starts(db,rid,tid,tag,old[tid],item)
        if pause:
            # A handoff first seen while hidden must surface once on reopening.
            before={tuple(key) for key in baseline.get(tid,())}
        tested,after=signals(tag,item,tested)
        if tested and tid not in seen:
            db.execute('INSERT INTO tested_tasks VALUES(?,?)',(rid,tid))
        for (kind,child),reason in after.items():
            if (kind,child) in before:
                continue
            db.execute('''INSERT INTO chronicle(uid,rid,task,kind,reason,created)
                          SELECT s.uid,s.rid,s.task,?,?,? FROM subscriptions s JOIN users u ON u.id=s.uid
                          WHERE s.rid=? AND s.task=? AND u.active=1 AND u.role IN ('tester','admin')''',
                       (kind,reason,now,rid,tid))
    # Existing followers received transitions above. New followers receive active
    # handoffs exactly once here, even when assignment and retest changed together.
    from . import follows
    follows.reconcile(db,release=release,items=items)


def page(db,uid,query):
    mode=query.get('show',['unread'])[0]
    cursor=query.get('before',[''])[0]
    if mode not in ('unread','all') or (cursor and not re.fullmatch('[1-9][0-9]{0,17}',cursor)):
        raise Problem('Неизвестный фильтр хроники.')
    subscribed={(s['rid'],s['task']):s['created'] for s in db.execute(
        'SELECT * FROM active_subscriptions WHERE uid=?',(uid,))}
    automatic={tuple(row) for row in db.execute('SELECT rid,task FROM auto_follows WHERE uid=?',(uid,))}
    linked=db.execute('SELECT employee FROM planfix_accounts WHERE uid=?',(uid,)).fetchone()
    seen={tuple(r) for r in db.execute('''SELECT t.rid,t.task FROM tested_tasks t JOIN active_subscriptions s
                                          ON s.rid=t.rid AND s.task=t.task WHERE s.uid=?''',(uid,))}
    starts={}
    for rid,task,test in db.execute('SELECT rid,task,test FROM test_starts WHERE uid=?',(uid,)):
        starts.setdefault((rid,task),set()).add(test)
    cards={}
    stale=[]
    for r in db.execute('SELECT * FROM releases WHERE id IN (SELECT rid FROM active_subscriptions WHERE uid=?)',(uid,)):
        if closed(r['status']):
            continue
        if r['error']:
            stale.append(r['tag'])
        for tid,item in json.loads(r['items']).items():
            key=(r['id'],tid)
            if key not in subscribed:
                continue
            cards[key]=card(r,tid,item,subscribed[key],linked[0] if linked else None,key in seen,
                            starts.get(key,set()) if key in automatic else None)
            cards[key]['automatic']=key in automatic
    rows=db.execute('''SELECT * FROM active_chronicle WHERE uid=? AND id<?
                       AND (?='all' OR viewed IS NULL) ORDER BY id DESC LIMIT 51''',
                    (uid,int(cursor) if cursor else 2**63-1,mode)).fetchall()
    events=[dict(id=e['id'],release=e['rid'],task=e['task'],kind=e['kind'].removeprefix('added_'),
                 added=e['kind']=='added' or e['kind'].startswith('added_'),reason=e['reason'],
                 created=e['created'],read=e['viewed'] is not None) for e in rows[:50]
            if (e['rid'],e['task']) in cards]
    return dict(tasks=sorted(cards.values(),key=lambda c:(c['since'],c['id']),reverse=True),
                events=events,more=len(rows)>50,unread=unread(db,uid),stale=stale,
                sync=planfix.book_progress(uid))
