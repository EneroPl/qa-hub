"""Read-only, server-side membership snapshots. Never store or forward the raw response."""
import http.client
import json
import os
import re
import threading
import time

from .storage import database, Problem

FIELD = 153044
PAGE_SIZE = 100
FINISHED = {'выполнена', 'выполненная', 'завершена', 'завершенная', 'done', 'completed'}
_job = {}
_lock = threading.Lock()
_last = 0.0


def enabled():
    return bool(os.getenv('QA_PLANFIX_TOKEN') and re.fullmatch(
        r'https://[A-Za-z0-9-]+\.planfix\.(ru|com)/?', os.getenv('QA_PLANFIX_ORIGIN', '')))


def release_id(value):
    if not re.fullmatch('[1-9][0-9]{0,9}', str(value)):
        raise Problem('Укажите номер карточки релиза в Planfix.')
    return int(value)


def parse(data, rid):
    t = data['task']
    if data.get('result') != 'success' or t['id'] != rid:
        raise ValueError()
    match = re.fullmatch(r'\s*(?:релиз|release)?\s*v?\s*(\d{1,6}(?:\.\d{1,6}){1,3}(?:[-+][\w.-]{1,32})?)\s*',
                         t['name'], flags=re.I)
    field = next((f for f in t.get('customFieldData', []) if f['field']['id'] == FIELD), None)
    if not match or not field or field['field'].get('type') != 17 or not isinstance(field.get('value'), list):
        raise Problem('Проверьте номер релиза и доступ к списку задач в поле 153044.', 422)
    tasks = {}
    for item in field['value']:
        task = str(release_id(item['id']))
        if not isinstance(item['name'], str) or not item['name'].strip():
            raise ValueError()
        tasks[task] = ' '.join(item['name'].split())[:500]
    return 'v'+match[1], status_name(t), tasks


def status_name(t):
    name = (t.get('status') or {}).get('name')
    if not isinstance(name,str) or not name.strip():
        raise ValueError()
    return name.strip()[:120]


def fetch(rid, *, release=False, offset=None, children=False):
    global _last
    rid = release_id(rid)
    time.sleep(max(0, 1.1 - (time.monotonic() - _last)))
    _last = time.monotonic()
    fields = f'id,name,status,{FIELD}' if release else 'id,name,status'
    if not enabled():
        raise Problem('Подключение Planfix не настроено на сервере.', 503)
    host = os.environ['QA_PLANFIX_ORIGIN'].rstrip('/').split('//')[1]
    conn = http.client.HTTPSConnection(host, timeout=10)
    try:
        headers = {'Accept': 'application/json', 'Authorization': 'Bearer '+os.environ['QA_PLANFIX_TOKEN']}
        if offset is None:
            conn.request('GET', f'/rest/task/{rid}?fields={fields}',headers=headers)
        else:
            # Both POST endpoints are list operations. Never accept an arbitrary path or filter.
            headers['Content-Type'] = 'application/json'
            params = dict(offset=offset, pageSize=PAGE_SIZE)
            if children:
                path = '/rest/task/list'
                params.update(fields='id,name,status,parent',
                              filters=[dict(type=73, operator='equal', value=rid)])
            else:
                path = f'/rest/task/{rid}/checklist/list'
                params.update(fields='id,name,parent,isDone')
            conn.request('POST', path, body=json.dumps(params), headers=headers)
        response = conn.getresponse()
        if response.status in (401, 403, 405):
            raise Problem('Planfix отклонил доступ. Проверьте токен и права чтения задач.', 502)
        if response.status != 200:
            raise Problem(f'Planfix ответил HTTP {response.status}. Попробуйте позже.', 502)
        data = json.loads(response.read(2*1024*1024))
        if offset is not None:
            key = 'tasks' if children else 'items'
            if data.get('result')!='success' or not isinstance(data.get(key),list):
                raise ValueError()
            return data[key]
        if release:
            return parse(data, rid)
        t = data['task']
        if data.get('result')!='success' or t['id']!=rid or not isinstance(t['name'],str) or not t['name'].strip():
            raise ValueError()
        return dict(name=' '.join(t['name'].split())[:500],status=status_name(t),updated=int(time.time()))
    except TimeoutError:
        raise Problem('Истекло время ожидания ответа Planfix. Проверьте соединение с сервера.', 504) from None
    except (OSError, http.client.HTTPException, RecursionError, TypeError, AttributeError, KeyError, ValueError):
        raise Problem('Не удалось прочитать список задач из Planfix.', 502) from None
    finally:
        conn.close()


def checklist(tid, *, children=False):
    """Read one level only. Planfix displays direct subtasks alongside ordinary items."""
    tid = release_id(tid)
    rows = []
    seen = set()
    while len(seen)<5000:
        page = fetch(tid,offset=len(seen),children=children)
        for item in page:
            if (not isinstance(item,dict) or type(item.get('id')) is not int or item['id'] in seen
                    or not isinstance(item.get('name'),str) or not item['name'].strip()):
                raise Problem('Planfix вернул неполные данные чек-листа.',502)
            seen.add(item['id'])
            parent = item.get('parent')
            if isinstance(parent,dict):
                parent = parent.get('id')
            row = dict(id=item['id'], name=' '.join(item['name'].split())[:550])
            if children:
                if parent != tid or item['id'] <= 0 or item['id'] == tid:
                    raise Problem('Planfix не подтвердил связь подзадачи с задачей.',502)
                try:
                    status = status_name(item)
                except (ValueError, AttributeError):
                    raise Problem('Planfix не вернул статус подзадачи.',502) from None
                row.update(status=status, done=status.casefold().replace('ё','е') in FINISHED)
            else:
                if parent:
                    continue
                if type(item.get('isDone')) is not bool:
                    raise Problem('Planfix не вернул отметку выполнения пункта.',502)
                row.update(done=item['isDone'])
            rows.append(row)
        if len(page)<PAGE_SIZE:
            return rows
    raise Problem('Не удалось получить чек-лист целиком.',502)


def task_details(tid):
    item = fetch(tid,release=False)
    item['subtasks'] = checklist(tid,children=True)
    item['checklist'] = checklist(tid)
    item['updated'] = int(time.time())
    return item


def task_checks(source):
    # Snapshots made before subtask support cannot prove either readiness or absence of tests.
    if source.get('subtasks') is None or source.get('checklist') is None:
        return None
    return source['subtasks'] + source['checklist']


def track_return(previous, current):
    before = task_checks(previous)
    after = task_checks(current)
    if after and any(not c['done'] for c in after):
        if previous.get('reopened') or (before and all(c['done'] for c in before)):
            current['reopened'] = True
    return current

def progress():
    with _lock:
        return _job.copy()


def _update(**values):
    with _lock:
        _job.update(values)


def snapshot(rid, task=None):
    if task:
        with database() as db:
            row = db.execute('SELECT items FROM releases WHERE id=?',(rid,)).fetchone()
        items = json.loads(row['items']) if row else {}
        if task not in items:
            raise Problem('Задачи нет в этом релизе.',404)
        items[task] = track_return(items[task], task_details(task))
        with database() as db:
            db.execute('UPDATE releases SET items=? WHERE id=? AND items=?',
                       (json.dumps(items,ensure_ascii=False),rid,row['items']))
            if not db.execute('SELECT changes()').fetchone()[0]:
                raise Problem('Состав релиза изменился. Обновите страницу.',409)
        _update(done=1,total=1)
        return

    tag, status, tasks = fetch(rid, release=True)
    items = {}
    _update(total=len(tasks),tag=tag)
    for key in tasks:
        items[key] = task_details(key)
        _update(done=len(items))
    # Publish all fields in a single transaction. Never lose a working snapshot on failure.
    with database() as db:
        row = db.execute('SELECT items FROM releases WHERE id=?',(rid,)).fetchone()
        if row:
            previous = json.loads(row['items'])
            for key, current in items.items():
                track_return(previous.get(key,{}), current)
        db.execute("""INSERT INTO releases(id,tag,status,items,synced) VALUES(?,?,?,?,?)
            ON CONFLICT(id) DO UPDATE SET tag=excluded.tag,status=excluded.status,
            items=excluded.items,synced=excluded.synced,error=''""",
            (rid, tag, status, json.dumps(items,ensure_ascii=False), int(time.time())))


def _run(ids, task):
    try:
        for rid in ids:
            _update(release=rid,done=0,total=1 if task else 0,tag='',error='')
            try:
                snapshot(rid,task)
            except Exception as exc:
                error = str(exc) if isinstance(exc,Problem) else 'Обновление прервано. Повторите запрос.'
                _update(error=error)
                if not task:
                    with database() as db:
                        db.execute('UPDATE releases SET error=? WHERE id=?',(error,rid))
    finally:
        _update(running=False)


def _begin(ids, task=None):
    if not enabled():
        raise Problem('Токен Planfix не настроен на сервере.',503)
    with _lock:
        if _job.get('running'):
            raise Problem('Дождитесь завершения текущего обновления.',429)
        _job.update(running=True,release=ids[0],task=task,done=0,total=0,
                    tag='',error='',started=time.time_ns()//1000000)
        threading.Thread(target=_run,args=(ids,task),name='planfix-read',daemon=True).start()
        return _job.copy()


def request_sync(db, user, args):
    rid = release_id(args.get('release'))
    task = str(release_id(args['task'])) if 'task' in args else None
    row = db.execute('SELECT items FROM releases WHERE id=?',(rid,)).fetchone()
    if user['role']=='viewer' or (not row and user['role']!='admin'):
        raise Problem('Недостаточно прав для обновления.',403)
    if task and (not row or task not in json.loads(row['items'])):
        raise Problem('Задачи нет в этом релизе.',404)
    return _begin([rid],task)


def configured():
    return list(dict.fromkeys(release_id(i.strip()) for i in
                              os.getenv('QA_PLANFIX_RELEASES','').split(',') if i.strip()))


def start():
    """Import explicitly configured releases once. Subsequent refreshes require a button press."""
    if not enabled():
        return
    with database() as db:
        known = {row['id'] for row in db.execute('SELECT id FROM releases')}
    missing = [i for i in configured() if i not in known]
    if missing:
        _begin(missing)
