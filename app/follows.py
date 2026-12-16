"""Personal Planfix links and automatic subscriptions on committed release snapshots."""
import json
import logging
import sqlite3
import threading
import time

from . import planfix, taskbook
from .storage import Problem, database

log=logging.getLogger('ygqa')


def profile(db,uid):
    row=db.execute('SELECT employee,enabled FROM planfix_accounts WHERE uid=?',(uid,)).fetchone()
    return dict(employee=row['employee'] if row else None, enabled=bool(row and row['enabled']))


def people(db):
    """Admin picker. Include only assignees on recognized, direct test tasks."""
    candidates={}
    for release in db.execute('SELECT tag,items FROM releases ORDER BY synced'):
        for item in json.loads(release['items']).values():
            owners,_=assignments(release['tag'],item)
            for employee,name in owners.items():
                if name or employee not in candidates:
                    candidates[employee]=name
    return [dict(id=key,name=name) for key,name in sorted(candidates.items(),key=lambda p:p[1].casefold())]


def unlink(db,uid):
    db.execute('''DELETE FROM subscriptions WHERE uid=? AND (rid,task) IN
                  (SELECT rid,task FROM auto_follows WHERE uid=?)''',(uid,uid))
    db.execute('DELETE FROM planfix_accounts WHERE uid=?',(uid,))


def link(db,args):
    uid,employee=args.get('id'),args.get('employee')
    if type(uid) is not int or not 0<uid<2**63 or 'employee' not in args:
        raise Problem('Выберите пользователя и сотрудника Planfix.')
    if employee is not None and (not isinstance(employee,str) or not planfix.EMPLOYEE.fullmatch(employee)):
        raise Problem('Нужен ID сотрудника Planfix вида user:123.')
    user=db.execute('SELECT active,role FROM users WHERE id=?',(uid,)).fetchone()
    if not user or not user['active'] or user['role'] not in ('admin','tester'):
        raise Problem('Привязать можно активного тестировщика или администратора.',409)
    current=profile(db,uid)['employee']
    if current!=args.get('previous'):
        raise Problem('Привязка уже изменилась. Обновите страницу.',409)
    if current!=employee:
        unlink(db,uid)
        if employee:
            try:
                db.execute('INSERT INTO planfix_accounts(uid,employee) VALUES(?,?)',(uid,employee))
            except sqlite3.IntegrityError:
                raise Problem('Этот сотрудник Planfix уже связан с другим профилем.',409) from None
    return profile(db,uid)


def preference(db,uid,args):
    enabled=args['autoSubscribe']
    if type(enabled) is not bool:
        raise Problem('Укажите, включать ли автоподписку.')
    current=profile(db,uid)
    if not current['employee'] or current['employee']!=args.get('employee'):
        raise Problem('Проверьте привязку к Planfix и обновите профиль.',409)
    if current['enabled']!=enabled:
        db.execute('UPDATE planfix_accounts SET enabled=? WHERE uid=?',(enabled,uid))
        reconcile(db,uid=uid)


def assignments(tag,item):
    # A missing field in an old or incomplete snapshot isn't a confirmed reassignment.
    owners={}
    complete=bool(item.get('treeLoaded')) and planfix.task_checks(item) is not None
    mapping=item.get('assignments',{})
    tests,_=taskbook.work_nodes(tag,item)
    for node in tests:
        if 'status' not in node:
            continue
        key=str(node['id'])
        if key not in mapping:
            complete=False
        elif mapping[key]:
            owner=mapping[key]
            owners[owner['id']]=owner['name']
    return owners,complete


def reconcile(db,*,uid=None,release=None,items=None):
    """Called under the writer lock. Never replace a pre-existing manual subscription."""
    profiles=dict(db.execute("""SELECT employee,uid FROM planfix_accounts JOIN users ON users.id=uid
                                WHERE enabled=1 AND active=1 AND role IN ('admin','tester')
                                AND (? IS NULL OR uid=?)""",(uid,uid)))
    rid=release['id'] if release else None
    existing={tuple(r) for r in db.execute('''SELECT uid,rid,task FROM auto_follows
                            WHERE (? IS NULL OR uid=?) AND (? IS NULL OR rid=?)''',(uid,uid,rid,rid))}
    if not profiles and not existing:
        return
    muted={tuple(r) for r in db.execute('SELECT uid,rid,task FROM unfollowed')}
    enabled=set(profiles.values())
    releases=[release] if release else db.execute('SELECT * FROM releases')
    keep=set()
    for r in releases:
        if taskbook.closed(r['status']):
            continue
        members=items if items is not None else json.loads(r['items'])
        for tid,source in members.items():
            owners,complete=assignments(r['tag'],source)
            if not complete:
                keep.update(k for k in existing if k[0] in enabled and k[1:]==(r['id'],tid))
            for employee in owners.keys() & profiles.keys():
                key=(profiles[employee],r['id'],tid)
                if key in muted:
                    continue
                keep.add(key)
                if key not in existing and taskbook.add(db,*key,r['tag'],source,automatic=True):
                    db.execute('INSERT INTO auto_follows VALUES(?,?,?)',key)
    db.executemany('DELETE FROM subscriptions WHERE uid=? AND rid=? AND task=?',existing-keep)


def tick():
    """One local scan per minute even while deployment slots overlap. No network I/O."""
    with database() as db:
        db.execute('BEGIN IMMEDIATE')
        now=int(time.time())
        if db.execute('''INSERT INTO taskbook_schedule VALUES(1,?)
                         ON CONFLICT(singleton) DO UPDATE SET checked=excluded.checked
                         WHERE checked/60 < excluded.checked/60''',(now,)).rowcount:
            reconcile(db)
            from . import media, kitmaterials
            media.cleanup(db)
            kitmaterials.cleanup(db)


def start():
    def loop():
        while True:
            try:
                tick()
            except Exception:
                log.exception('Could not reconcile Planfix subscriptions')
            time.sleep(60-time.time()%60)
    threading.Thread(target=loop,name='taskbook-minute',daemon=True).start()
