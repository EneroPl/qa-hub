"""Read-only, server-side membership snapshots. Never store or forward the raw response."""
import http.client
import json
import logging
import os
import re
import socket
import ssl
import threading
import time
from contextlib import contextmanager
from html.parser import HTMLParser

from . import storage
from .storage import database, Problem

FIELD = 153044
BUG = re.compile(r'^(?:\[\s*)?(?:bug|баг|дефект)(?:\b|_)',re.I)
# Planfix appends the rollout time to the title. Keep it out of the release
# identity and require a complete title match, including any suffix.
RELEASE_TITLE = re.compile(
    r'(?:релиз|release)?\s*v?\s*([0-9]{1,6}(?:\.[0-9]{1,6}){1,3}(?:[-+][\w.-]{1,32})?)'
    r'(?:(?:\s*,\s*|\s+)на\s+проде\s+с\s+\d{1,2}[./-]\d{1,2}[./-]\d{4}'
    r'(?:\s+(?:в\s+)?\d{1,2}:\d{2}(?::\d{2})?)?)?', re.I)


class Description(HTMLParser):
    """Extract the text of a Planfix bug. Do not embed its markup or attachments."""
    def __init__(self):
        super().__init__()
        self.parts = []
        self.hidden = False

    def handle_starttag(self, tag, attrs):
        if tag in ('script','style'):
            self.hidden = True
        if tag in ('p','br','div','li','tr'):
            self.parts.append('\n')

    def handle_endtag(self, tag):
        if tag in ('script','style'):
            self.hidden = False

    def handle_data(self, data):
        if not self.hidden:
            self.parts.append(data)


def description(value):
    if not isinstance(value,str):
        return ''
    parser = Description()
    parser.feed(value)
    parser.close()
    text = '\n'.join(' '.join(line.split()) for line in ''.join(parser.parts).splitlines() if line.strip())
    return text if len(text)<=16000 else text[:16000]+'… [полный текст в Planfix]'
PAGE_SIZE = 100
FINISHED = {'выполнена', 'выполненная', 'завершена', 'завершенная', 'done', 'completed'}
_job = {}
_last_manual = {}
_book_queue = {}
_book_results = {}
_lock = threading.Lock()
_last = 0.0
_batch = threading.local()
INTERVAL = 15 * 60
FULL_INTERVAL = 3600
log = logging.getLogger('ygqa')


def scheduled(status):
    # "Выполненная" and "Тестирование" can still be followed by a retest.
    return ' '.join(status.casefold().replace('ё','е').split()) not in {
        'архив','в архиве','архивная','архивный','archive','archived',
        'завершен','завершена','завершенное','завершено','завершенная','завершенный',
        'завершены','completed','finished'}


def enabled():
    return bool(os.getenv('QA_PLANFIX_TOKEN') and re.fullmatch(
        r'https://[A-Za-z0-9-]+\.planfix\.(ru|com)/?', os.getenv('QA_PLANFIX_ORIGIN', '')))


def auto_enabled():
    # Polling and startup imports are opt-in. Manual reads only need credentials.
    return os.getenv('QA_PLANFIX_AUTO') == '1' and enabled()


def automatic_for(status):
    return auto_enabled() and scheduled(status)


def release_id(value):
    if not re.fullmatch('[1-9][0-9]{0,9}', str(value)):
        raise Problem('Укажите номер карточки релиза в Planfix.')
    return int(value)


def parse(data, rid):
    t = data['task']
    if data.get('result') != 'success' or t['id'] != rid:
        raise ValueError()
    match = RELEASE_TITLE.fullmatch(t['name'].strip()) if isinstance(t.get('name'),str) else None
    if not match:
        raise Problem(f'В названии карточки №{rid} не удалось распознать версию релиза. Ожидается «Релиз v 3.34.0» или такой же заголовок с датой выхода на прод.',422)
    field = next((f for f in t.get('customFieldData') or [] if f['field']['id'] == FIELD), None)
    if not field or field['field'].get('type') != 17 or not isinstance(field.get('value'), list):
        raise Problem(f'Для релиза №{rid} Planfix не вернул список задач в поле {FIELD}. Проверьте доступ к полю.',422)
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


def modified(task):
    stamp=task.get('dateOfLastUpdate')
    return stamp.get('datetime') if isinstance(stamp,dict) and isinstance(stamp.get('datetime'),str) else None


class LocalTransport(http.client.HTTPSConnection):
    """An optional local byte stream. Authenticate the original Planfix host before sending headers."""
    def connect(self):
        stream = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        try:
            stream.settimeout(self.timeout)
            stream.connect('/run/ygqa-planfix.sock')
            self.sock = ssl.create_default_context().wrap_socket(stream,server_hostname=self.host)
        except OSError:
            stream.close()
            raise


def connection(host, *, direct_fallback=True):
    if os.getenv('QA_PLANFIX_LOCAL_LINK') == '1' and hasattr(socket,'AF_UNIX'):
        link = LocalTransport(host, timeout=12)
        try:
            link.connect()
            return link
        except ssl.SSLCertVerificationError:
            raise
        except OSError:
            link.close()
            if not direct_fallback:
                raise
    return http.client.HTTPSConnection(host, timeout=10)


@contextmanager
def connection_batch():
    """Share one verified connection only inside a single update."""
    _batch.active = True
    try:
        yield
    finally:
        conn = getattr(_batch,'conn',None)
        _batch.conn = None
        _batch.active = False
        if conn is not None:
            conn.close()


_request_lock = threading.Lock()


def request_slot():
    """Space Planfix calls across both background sync and requested context reads."""
    global _last
    with _request_lock:
        time.sleep(max(0, 1.1 - (time.monotonic() - _last)))
        _last = time.monotonic()


def fetch(rid, *, release=False, offset=None, children=False):
    if isinstance(rid,tuple):
        if not 1<=len(rid)<=PAGE_SIZE or release or children or offset!=0:
            raise Problem('Некорректный пакет задач.')
        rid=tuple(release_id(t) for t in rid)
    else:
        rid = release_id(rid)
    # Only retry interrupted reads. A status, validation or certificate error is definitive.
    for attempt in range(3):
        request_slot()
        if not getattr(_batch,'personal',False):
            with _lock:
                _job['requests']=_job.get('requests',0)+1
        try:
            return read_once(rid,release,offset,children,attempt==2)
        except ssl.SSLCertVerificationError:
            raise Problem('Не удалось подтвердить сертификат Planfix. Данные не обновлены.',502) from None
        except (OSError,http.client.HTTPException) as exc:
            if attempt==2:
                if isinstance(exc,TimeoutError):
                    raise Problem('Истекло время ожидания ответа Planfix. Проверьте соединение с сервера.',504) from None
                raise Problem('Соединение с Planfix прервано. Повторите обновление.',502) from None


def read_once(rid,release,offset,children,last_attempt):
    fields = f'id,name,status,{FIELD}' if release else 'id,name,status'
    if children and offset is None:
        fields='id,name,status,description'
    if not enabled():
        raise Problem('Подключение Planfix не настроено на сервере.', 503)
    host = os.environ['QA_PLANFIX_ORIGIN'].rstrip('/').split('//')[1]
    conn = getattr(_batch,'conn',None)
    _batch.conn = None
    try:
        if conn and (conn.host!=host or time.monotonic()-_batch.started>35):
            conn.close()
            conn = None
        if conn is None:
            _batch.started = time.monotonic()
            conn = connection(host,direct_fallback=last_attempt)
        headers = {'Accept': 'application/json', 'Authorization': 'Bearer '+os.environ['QA_PLANFIX_TOKEN']}
        if offset is None:
            conn.request('GET', f'/rest/task/{rid}?fields={fields}',headers=headers)
        else:
            # Both POST endpoints are list operations. Never accept an arbitrary path or filter.
            headers['Content-Type'] = 'application/json'
            params = dict(offset=offset, pageSize=PAGE_SIZE)
            if isinstance(rid,tuple):
                path='/rest/task/list'
                params.update(fields='id,name,status,dateOfLastUpdate',filters=[dict(type=57,operator='equal',value=list(rid))])
            elif children:
                path = '/rest/task/list'
                params.update(fields='id,name,status,parent,description,dateOfLastUpdate,assignees',
                              filters=[dict(type=307, operator='equal', value=rid)])
            else:
                path = f'/rest/task/{rid}/checklist/list'
                params.update(fields='id,name,parent,isDone')
            conn.request('POST', path, body=json.dumps(params), headers=headers)
        response = conn.getresponse()
        remaining=response.getheader('X-RateLimit-Remaining')
        if isinstance(remaining,str) and remaining.isdecimal() and len(remaining)<10:
            if getattr(_batch,'automatic',False) and int(remaining)<=250:
                raise Problem('Автообновление приостановлено. Остаток квоты Planfix зарезервирован для ручной сверки.',429)
        if response.status in (401, 403, 405):
            raise Problem('Planfix отклонил доступ. Проверьте токен и права чтения задач.', 502)
        if response.status == 429:
            raise Problem('Достигнут лимит запросов Planfix. Повторите обновление позже.', 429)
        if response.status != 200:
            raise Problem(f'Planfix ответил HTTP {response.status}. Попробуйте позже.', 502)
        payload = response.read(2*1024*1024+1)
        if len(payload)>2*1024*1024:
            raise Problem('Превышен размер ответа Planfix.',502)
        if isinstance(response.length,int) and response.length > 0:
            raise http.client.IncompleteRead(payload)
        data = json.loads(payload)
        if getattr(_batch,'active',False) and conn.sock is not None and not response.will_close:
            _batch.conn = conn
            conn = None
        if offset is not None:
            key = 'tasks' if children or isinstance(rid,tuple) else 'items'
            if data.get('result')!='success' or not isinstance(data.get(key),list):
                raise ValueError()
            return data[key]
        if release:
            return parse(data, rid)
        t = data['task']
        if data.get('result')!='success' or t['id']!=rid or not isinstance(t['name'],str) or not t['name'].strip():
            raise ValueError()
        result=dict(name=' '.join(t['name'].split())[:500],status=status_name(t),updated=int(time.time()))
        if children:
            result['description']=description(t.get('description'))
        return result
    except ssl.SSLCertVerificationError:
        raise
    except (RecursionError, TypeError, AttributeError, KeyError, ValueError):
        raise Problem('Не удалось прочитать список задач из Planfix.', 502) from None
    finally:
        if conn is not None:
            conn.close()


def assemble(rows, root):
    """Build a forest only if every returned record belongs to the requested tree."""
    index = {row['id']:row for row in rows}
    roots = []
    for row in rows:
        parent = row.pop('parent')
        if parent == root:
            roots.append(row)
        elif parent in index:
            index[parent].setdefault('children',[]).append(row)
        else:
            raise Problem('Planfix не вернул родительский пункт. Снимок не обновлён.',502)
    if sum(1 for _ in walk(roots)) != len(rows):
        raise Problem('Planfix вернул некорректное дерево задач.',502)
    return roots


def walk(roots):
    stack = [(row,0) for row in reversed(roots)]
    while stack:
        row, depth = stack.pop()
        if depth > 48:
            raise Problem('Слишком много уровней вложенности в Planfix.',502)
        yield row
        stack.extend((child, depth+1) for child in reversed(row.get('children',[])))


EMPLOYEE=re.compile(r'user:[1-9][0-9]{0,14}')


def assignee(group):
    """Return a single personal assignment, never a group, contact or the assigner."""
    people=group.get('users')
    if not isinstance(people,list) or len(people)!=1 or any(v for k,v in group.items() if k!='users'):
        return None
    person=people[0]
    who=person.get('id') if isinstance(person,dict) else person
    if not isinstance(who,str) or not EMPLOYEE.fullmatch(who):
        return None
    name=person.get('name') if isinstance(person,dict) else None
    return dict(id=who,name=' '.join(name.split())[:100] if isinstance(name,str) else '')


def checklist(tid, *, children=False):
    """Filter 307 returns the task tree. Ordinary checklist items have their own ID space."""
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
            if parent is not None and type(parent) is not int:
                raise Problem('Некорректная связь пунктов Planfix.',502)
            row = dict(id=item['id'], name=' '.join(item['name'].split())[:550],parent=parent or None)
            if BUG.match(row['name']) and (not children or 'description' in item):
                row['description'] = description(item.get('description'))
                if children:
                    # Keep only a boolean, never signed URLs or inline file contents.
                    from .taskcontext import has_inline_media
                    row['inlineMedia'] = has_inline_media(item.get('description'))
            if children:
                if not parent or item['id'] <= 0 or item['id'] == tid:
                    raise Problem('Planfix не подтвердил связь подзадачи с задачей.',502)
                try:
                    status = status_name(item)
                except (ValueError, AttributeError):
                    raise Problem('Planfix не вернул статус подзадачи.',502) from None
                row.update(status=status, done=status.casefold().replace('ё','е') in FINISHED)
                if parent==tid and isinstance(item.get('assignees'),dict):
                    row['owner']=assignee(item['assignees'])
                if modified(item):
                    row['modified']=modified(item)
            else:
                if type(item.get('isDone')) is not bool:
                    raise Problem('Planfix не вернул отметку выполнения пункта.',502)
                row.update(done=item['isDone'])
            rows.append(row)
        if len(page)<PAGE_SIZE:
            return assemble(rows,tid if children else None)
    raise Problem('Не удалось получить чек-лист целиком.',502)


def task_headers(tasks):
    """Batch only IDs from field 153044. Missing or invalid members use a direct read."""
    keys=list(tasks)
    headers={}
    for start in range(0,len(keys),PAGE_SIZE):
        chunk=keys[start:start+PAGE_SIZE]
        if len(chunk)<2:
            continue
        rows=fetch(tuple(map(int,chunk)),offset=0)
        for row in rows:
            if not isinstance(row,dict) or type(row.get('id')) is not int:
                continue
            key=str(row['id'])
            if key not in chunk or key in headers:
                raise Problem('Planfix вернул повтор или задачу вне запрошенного пакета.',502)
            if isinstance(row.get('name'),str) and row['name'].strip():
                try:
                    headers[key]=dict(name=' '.join(row['name'].split())[:500],status=status_name(row))
                    if modified(row):
                        headers[key]['modified']=modified(row)
                except (ValueError,AttributeError):
                    continue
    return headers


def task_details(tid,header=None,previous=None):
    item = header or fetch(tid,release=False)
    item['subtasks'] = checklist(tid,children=True)
    # Keep identities out of the checklist returned by the board and document APIs.
    item['assignments']={str(c['id']):c.pop('owner') for c in item['subtasks'] if 'owner' in c}
    # Fast mode reuses only confirmed empty ordinary lists of known, unchanged nodes.
    # The subtask tree, bug descriptions and all nonempty lists are always reloaded.
    reuse=previous and previous.get('treeLoaded') and task_checks(previous) is not None
    known={c['id']:c for c in walk(previous['subtasks']) if 'status' in c} if reuse else {}
    def ordinary(key,old,new,existing):
        if (old and not existing and old['name']==new['name'] and old['status']==new['status']
                and old.get('modified')==new.get('modified')):
            item['emptyListsAsOf']=previous.get('emptyListsAsOf',previous['updated'])
            with _lock:
                _job['reused']=_job.get('reused',0)+1
            return []
        return checklist(key)
    item['checklist']=ordinary(tid,previous if reuse else None,item,previous['checklist'] if reuse else None)
    # Resolve and validate the whole task tree before requesting any child checklist.
    # Don't follow checklist item IDs as task IDs.
    for child in list(walk(item['subtasks'])):
        old=known.get(child['id'])
        existing=old and any('status' not in c for c in old.get('children',[]))
        extra=ordinary(child['id'],old,child,existing)
        if extra:
            child.setdefault('children',[]).extend(extra)
    item['treeLoaded'] = True
    item['updated'] = int(time.time())
    return item


def task_checks(source):
    if source.get('subtasks') is None or source.get('checklist') is None:
        return None
    return source['subtasks'] + source['checklist']


def track_return(previous, current):
    before = task_checks(previous)
    after = task_checks(current)
    if after and any(not c['done'] for c in walk(after)):
        if previous.get('reopened') or (before and previous.get('treeLoaded') and all(c['done'] for c in walk(before))):
            current['reopened'] = True
    return current


def progress(started=None):
    with _lock:
        # The scheduler can claim the slot before the browser's next poll.
        if started and started==str(_last_manual.get('started')) and started!=str(_job.get('started')):
            return _last_manual.copy()
        return _job.copy()


def _update(**values):
    if getattr(_batch,'personal',False):
        return
    with _lock:
        _job.update(values)


@contextmanager
def publish_snapshot():
    # observe() reconciles subscriptions and the chronicle inside this same transaction.
    from . import live
    with database() as db:
        yield db
    live.release_committed()


@connection_batch()
def snapshot(rid, task=None, fast=False, *, automatic=False, release_data=None):
    from .quality import observe
    if task:
        with database() as db:
            row = db.execute('SELECT * FROM releases WHERE id=?',(rid,)).fetchone()
        items = json.loads(row['items']) if row else {}
        if task not in items:
            raise Problem('Задачи нет в этом релизе.',404)
        items[task] = track_return(items[task], task_details(task))
        with publish_snapshot() as db:
            db.execute('UPDATE releases SET items=? WHERE id=? AND items=?',
                       (json.dumps(items,ensure_ascii=False),rid,row['items']))
            if not db.execute('SELECT changes()').fetchone()[0]:
                raise Problem('Состав релиза изменился. Обновите страницу.',409)
            observe(db,rid,row)
        _update(done=1,total=1)
        return

    tag, status, tasks = release_data or fetch(rid, release=True)
    if not scheduled(status):
        fast=False
    items = {}
    with database() as db:
        row=db.execute('SELECT * FROM releases WHERE id=?',(rid,)).fetchone()
    previous=json.loads(row['items']) if row and row['tag']==tag else {}
    _update(total=len(tasks),tag=tag,fast=fast)
    headers=task_headers(tasks)
    _update(batched=len(headers))
    for key in tasks:
        items[key] = task_details(key,headers.get(key),previous.get(key) if fast else None)
        _update(done=len(items))
    # Publish all fields in a single transaction. Never lose a working snapshot on failure.
    with publish_snapshot() as db:
        db.execute('BEGIN IMMEDIATE')
        latest=db.execute('SELECT * FROM releases WHERE id=?',(rid,)).fetchone()
        if (latest is None)!=(row is None) or (row and latest['items']!=row['items']):
            raise Problem('Данные релиза уже обновились. Повторите запрос.',409)
        if row and row['tag']==tag:
            for key, current in items.items():
                track_return(previous.get(key,{}), current)
        db.execute("""INSERT INTO releases(id,tag,status,items,synced) VALUES(?,?,?,?,?)
            ON CONFLICT(id) DO UPDATE SET tag=excluded.tag,status=excluded.status,
            items=excluded.items,synced=excluded.synced,error=''""",
            (rid, tag, status, json.dumps(items,ensure_ascii=False), int(time.time())))
        observe(db,rid,row,full=not fast,automatic=automatic)


@connection_batch()
def load_descriptions(rid):
    """Fill missing text on older snapshots without changing membership or readiness."""
    with database() as db:
        original=db.execute('SELECT items FROM releases WHERE id=?',(rid,)).fetchone()[0]
    items=json.loads(original)
    missing=[node for t in items.values() for node in walk(task_checks(t) or [])
             if BUG.match(node['name']) and 'description' not in node]
    _update(total=len(missing))
    for n,node in enumerate(missing,1):
        node['description']=''
        if 'status' in node:
            bug=fetch(node['id'],children=True)
            if bug['name']!=node['name'][:500]:
                raise Problem('Название бага изменилось. Обновите релиз из Planfix.',409)
            node['description']=bug['description']
        _update(done=n)
    with database() as db:
        if not db.execute('UPDATE releases SET items=? WHERE id=? AND items=?',
                          (json.dumps(items,ensure_ascii=False),rid,original)).rowcount:
            raise Problem('Данные изменились. Снова откройте план.',409)
        from . import quality
        quality.index_columns(db,rid,items)
        quality.qa_changed(db,rid)


def _run(ids, task, descriptions=False,fast=False,automatic=False,lease=None):
    _batch.automatic=automatic
    try:
        if automatic and not auto_enabled():
            return
        for rid in ids:
            _update(release=rid,done=0,total=1 if task else 0,tag='',error='',requests=0,reused=0,batched=0)
            try:
                if automatic:
                    now=int(time.time())
                    with database() as db:
                        db.execute('BEGIN IMMEDIATE')
                        source=db.execute('''SELECT status,auto_started,full_sync FROM releases
                            JOIN monitoring ON rid=id WHERE id=?''',(rid,)).fetchone()
                        if not source or not scheduled(source['status']) or source['auto_started']>now-INTERVAL:
                            continue
                        db.execute('UPDATE monitoring SET auto_started=? WHERE rid=?',(now,rid))
                    fast=bool(source['full_sync'] and now-source['full_sync']<FULL_INTERVAL)
                    snapshot(rid,fast=fast,automatic=True)
                elif descriptions:
                    load_descriptions(rid)
                else:
                    snapshot(rid,task,fast)
            except Exception as exc:
                error = str(exc) if isinstance(exc,Problem) else 'Обновление прервано. Повторите запрос.'
                _update(error=error)
                if not task and not descriptions:
                    with database() as db:
                        db.execute('UPDATE releases SET error=? WHERE id=?',(error,rid))
    finally:
        _batch.automatic=False
        if lease:
            lease.close()
        with _lock:
            now=time.time_ns()//1000000
            _job.update(running=False,elapsedMs=now-_job.get('started',now))
            if not automatic and _job.get('started'):
                _last_manual.clear()
                _last_manual.update(_job)


def _lease():
    """Both slots can be alive during a rollout. Never hold a SQLite lock during HTTP."""
    if os.name=='posix':
        import fcntl
        lease=(storage.DATA/'planfix.lock').open('a')
        try:
            fcntl.flock(lease,fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            lease.close()
            raise Problem('Уже идёт обновление Planfix.',429) from None
        return lease


def _begin(ids, task=None, descriptions=False,fast=False,automatic=False):
    if not enabled():
        raise Problem('Токен Planfix не настроен на сервере.',503)
    with _lock:
        if _job.get('running') or _book_queue:
            raise Problem('Дождитесь завершения текущего обновления.',429)
        lease=_lease()
        _job.update(running=True,release=ids[0],task=task,done=0,total=0,fast=fast,automatic=automatic,
                    requests=0,reused=0,batched=0,elapsedMs=0,
                    tag='',error='',started=time.time_ns()//1000000)
        try:
            threading.Thread(target=_run,args=(ids,task,descriptions,fast,automatic,lease),
                             name='planfix-read',daemon=True).start()
        except Exception:
            if lease:
                lease.close()
            _job['running']=False
            raise
        return _job.copy()


def _subscriptions(db,uid):
    selected={}
    for rid,tid in db.execute('''SELECT rid,task FROM active_subscriptions JOIN users ON uid=users.id
                                  WHERE uid=? AND active=1 AND role IN ('admin','tester')
                                  ORDER BY rid,task''',(uid,)):
        selected.setdefault(rid,[]).append(tid)
    return selected


def book_progress(uid):
    with _lock:
        return _book_results.get(uid,{}).copy()


def request_book(db,user):
    if user['role']=='viewer':
        raise Problem('Обновлять задачи могут тестировщики и администраторы.',403)
    if not enabled():
        raise Problem('Planfix не настроен на сервере.',503)
    uid=user['id']
    selected=_subscriptions(db,uid)
    if not selected:
        raise Problem('Нет задач для обновления.',409)
    with _lock:
        if uid not in _book_queue:
            # A single FIFO worker waits for any ongoing release refresh. No personal
            # release IDs, per-task errors or counts are placed in the public sync job.
            _book_queue[uid]=selected
            _book_results[uid]=dict(running=True,waiting=True,done=0,total=sum(map(len,selected.values())),
                                    failed=[],removed=0,error='',started=time.time_ns()//1000000)
            if len(_book_queue)==1:
                try:
                    threading.Thread(target=_book_worker,name='planfix-subscriptions',daemon=True).start()
                except Exception:
                    del _book_queue[uid],_book_results[uid]
                    raise
        return _book_results[uid].copy()


@connection_batch()
def _refresh_selection(rid,keys,advance):
    from .quality import observe
    with database() as db:
        row=db.execute('SELECT * FROM releases WHERE id=?',(rid,)).fetchone()
    tag,status,members=fetch(rid,release=True)
    if not row or row['tag']!=tag:
        raise Problem('Изменился тег релиза. Обновите доску релиза целиком.',409)
    items=json.loads(row['items'])
    selected=[k for k in keys if k in members and k in items]
    if not scheduled(status):
        # The scheduler won't revisit a completed release. Take its usual final
        # full snapshot so that it never freezes partially updated data.
        snapshot(rid,release_data=(tag,status,members))
        return [],len(keys)-len(selected)
    headers=task_headers(selected)
    failed=[]
    for index,key in enumerate(keys,1):
        if key not in selected:
            items.pop(key,None)
        else:
            try:
                items[key]=track_return(items[key],task_details(key,headers.get(key)))
            except Problem as exc:
                if exc.status==429:
                    raise
                failed.append(key)
        advance(index)
    # Keep the full release sync timestamp. A task-only refresh never claims the
    # remaining tasks have been checked or clears an earlier release-wide error.
    with publish_snapshot() as db:
        if not db.execute('''UPDATE releases SET items=?,status=?
                             WHERE id=? AND items=? AND tag=? AND status=?''',
                          (json.dumps(items,ensure_ascii=False),status,rid,row['items'],tag,row['status'])).rowcount:
            raise Problem('Состав релиза изменился. Повторите обновление.',409)
        observe(db,rid,row)
    return failed,len(keys)-len(selected)


def _book_worker():
    _batch.personal=True
    while True:
        with _lock:
            if not _book_queue:
                return
            uid=next(iter(_book_queue))
            selected=_book_queue[uid]
            result=_book_results[uid]
        def update(**fields):
            with _lock:
                result.update(fields)
        lease=None
        try:
            while True:
                with _lock:
                    if not _job.get('running'):
                        try:
                            lease=_lease()
                            break
                        except Problem as exc:
                            if exc.status!=429:
                                raise
                time.sleep(1)
            with database() as db:
                current=_subscriptions(db,uid)
            update(waiting=False)
            for rid,requested in selected.items():
                keys=[k for k in requested if k in current.get(rid,())]
                base=result['done']+len(requested)-len(keys)
                if not keys:
                    update(done=base)
                    continue
                try:
                    failed,removed=_refresh_selection(rid,keys,lambda i:update(done=base+i))
                    update(failed=result['failed']+failed,removed=result['removed']+removed)
                except Problem as exc:
                    update(error=str(exc),failed=result['failed']+keys)
                    if exc.status==429:
                        break
                update(done=base+len(keys))
        except Exception:
            log.exception('Could not refresh subscribed tasks')
            update(error='Не удалось завершить обновление. Повторите запрос.')
        finally:
            if lease:
                lease.close()
            with _lock:
                result.update(running=False,waiting=False)
                del _book_queue[uid]
                idle=not _book_queue
        if idle:
            return


def request_sync(db, user, args):
    rid = release_id(args.get('release'))
    task = str(release_id(args['task'])) if 'task' in args else None
    row = db.execute('SELECT items FROM releases WHERE id=?',(rid,)).fetchone()
    if user['role']=='viewer' or (not row and user['role']!='admin'):
        raise Problem('Недостаточно прав для обновления.',403)
    if task and (not row or task not in json.loads(row['items'])):
        raise Problem('Задачи нет в этом релизе.',404)
    if args.get('descriptions') is True:
        if task or not row:
            raise Problem('Для загрузки описаний выберите подключённый релиз.',404)
        return _begin([rid],descriptions=True)
    return _begin([rid],task,fast=bool(row and not task and args.get('fast') is True))


def configured():
    return list(dict.fromkeys(release_id(i.strip()) for i in
                              os.getenv('QA_PLANFIX_RELEASES','').split(',') if i.strip()))


def start():
    """Import explicitly configured releases once."""
    if not auto_enabled():
        return
    with database() as db:
        known = {row['id'] for row in db.execute('SELECT id FROM releases')}
    missing = [i for i in configured() if i not in known]
    if missing:
        _begin(missing)


def tick():
    if not auto_enabled() or progress().get('running'):
        return
    with database() as db:
        rows=db.execute('''SELECT id,status FROM releases JOIN monitoring ON rid=id
                           WHERE auto_started<=? ORDER BY auto_started,id DESC''',
                        (int(time.time())-INTERVAL,)).fetchall()
    for row in rows:
        if scheduled(row['status']):
            return _begin([row['id']],automatic=True)


def start_scheduler():
    if not auto_enabled():
        return
    def loop():
        # Let the initial health check and slot switch finish first.
        time.sleep(12)
        while True:
            try:
                tick()
            except Problem as exc:
                if exc.status!=429:
                    log.warning('Planfix schedule: %s',exc)
            except Exception:
                log.exception('Planfix scheduling failed')
            time.sleep(5)
    threading.Thread(target=loop,name='planfix-schedule',daemon=True).start()
