"""Read-only projection of the Planfix snapshot and release-specific test results."""
import json
import mmap
import re
from functools import lru_cache

from .reports import REGISTRY, safe
from .planfix import task_checks, walk
from .storage import catalog, location, Problem


def releases(db):
    rows = [dict(row) for row in db.execute('SELECT id,tag,status,synced,error FROM releases')]
    return sorted(rows, key=lambda r: tuple(map(int, re.findall(r'[0-9]+',r['tag'])[:3])), reverse=True)


def preferences(db, uid):
    row = db.execute('SELECT pinned,compact FROM preferences WHERE uid=?',(uid,)).fetchone()
    return dict(row) if row else dict(pinned=None,compact=0)


def profile(db, uid, values):
    name, pinned = values.get('name'), values.get('pinned')
    if not isinstance(name,str) or not 1 <= len(name.strip()) <= 60:
        raise Problem('Укажите имя длиной до 60 символов.')
    if pinned is not None and (type(pinned) is not int or
            not db.execute('SELECT 1 FROM releases WHERE id=?',(pinned,)).fetchone()):
        raise Problem('Релиз не найден.')
    db.execute('UPDATE users SET name=? WHERE id=?',(name.strip(),uid))
    db.execute('INSERT OR REPLACE INTO preferences VALUES(?,?,?)',(uid,pinned,values.get('compact') is True))
    return {'ok':True}


@lru_cache(maxsize=48)
def details(path):
    # Use only bounded text from the validated registry. Report HTML is never injected.
    with path.open('rb') as f, mmap.mmap(f.fileno(),0,access=mmap.ACCESS_READ) as buf:
        start = buf.find(REGISTRY)
        if start < 0:
            return [], []
        start += len(REGISTRY)
        end = buf.find(b'</script>',start,start+8*1024*1024)
        if end < 0:
            return [], []
        data = json.loads(buf[start:end])
    issues, checks = [], []
    for index, i in enumerate(data['issues']):
        if not i.get('incidental') and not i.get('technical'):
            issues.append(dict(key=str(index+1), code=safe(i['id'],80),
                               title=safe(i.get('title')) or safe(i['id'],80),
                               summary=safe(i.get('summary'),650), priority=safe(i.get('priority'),30),
                               severity=safe(i.get('severity'),40)))
    platforms = data.get('platforms')
    for item in data['checks']:
        cells = item.get('cells')
        results = []
        if isinstance(cells,dict):
            for platform, cell in cells.items():
                if isinstance(cell,dict):
                    results.append(dict(platform=safe(platforms.get(platform) if isinstance(platforms,dict)
                                                      else platform,60) or safe(platform,60),
                                        status=safe(cell.get('status'),20)))
        checks.append(dict(name=safe(item.get('name')) or safe(item['id']),results=results))
    return issues, checks


def report_for(group, tag, unique):
    if group:
        for item in group['history']:
            if item.get('legacy'):
                continue
            label = re.sub(r'\s+','',item.get('release','').lower()).removeprefix('релиз').removeprefix('v')
            if label == tag[1:].lower() or (unique and label in ('','—','-',tag.split('.')[1])):
                return item
    return None


def readiness(checklist, reopened=False):
    if checklist is None:
        return dict(readiness='unknown',completed=0,total=0)
    rows = list(walk(checklist))
    total = len(rows)
    completed = sum(item['done'] is True for item in rows)
    if not total:
        state = 'untested'
    elif completed == total:
        state = 'ready'
    elif reopened:
        state = 'reopened'
    elif completed:
        state = 'partial'
    else:
        state = 'pending'
    return dict(readiness=state,completed=completed,total=total)


BUG = re.compile(r'^(?:\[\s*)?(?:bug|баг|дефект)(?:\b|_)',re.I)


def issue_status(node):
    return node.get('status') or ('Выполнено' if node['done'] else 'Открыт')


def collect_statuses(items, task_statuses, bug_statuses):
    """Share only the column names across releases, never their cards or counts."""
    for source in items.values():
        task_statuses.add(source['status'])
        for node in walk(task_checks(source) or []):
            if BUG.match(node['name']):
                bug_statuses.add(issue_status(node))


def planfix_summary(source, detail=False):
    roots = task_checks(source)
    complete = bool(source.get('treeLoaded')) and roots is not None
    result = readiness(roots if complete else None, source.get('reopened'))
    roots = roots or []
    bugs = []
    nested = 0
    nested_done = 0
    for node in walk(roots):
        key=('pf-task-' if 'status' in node else 'pf-item-')+str(node['id'])
        bug=bool(BUG.match(node['name']))
        if bug:
            bugs.append(dict(key=key,title=node['name'],done=node['done'],
                             code='№'+str(node['id']) if 'status' in node else 'Пункт',
                             status=issue_status(node)))
        if detail:
            node['key']=key
            node['bug']=bug
    for root in roots:
        children=list(walk(root.get('children',[])))
        closed=sum(i['done'] for i in children)
        nested+=len(children)
        nested_done+=closed
        if detail:
            root.update(nested=len(children),nestedDone=closed)
    result.update(treeLoaded=complete,planfixIssues=bugs,nested=nested,nestedDone=nested_done)
    if detail:
        result['checklist']=roots
    return result


def build(db, rid, only=None):
    r = db.execute('SELECT * FROM releases WHERE id=?',(rid,)).fetchone()
    if not r:
        raise Problem('Релиз не найден.',404)
    members = json.loads(r['items'])
    if only and only not in members:
        raise Problem('Задачи больше нет в этом релизе.',404)
    other = set()
    task_statuses, bug_statuses = set(), set()
    if not only:
        collect_statuses(members, task_statuses, bug_statuses)
    for row in db.execute('SELECT items FROM releases WHERE id<>?',(rid,)):
        siblings = json.loads(row['items'])
        other.update(siblings)
        if not only:
            collect_statuses(siblings, task_statuses, bug_statuses)
    records = {g['task']:g for g in catalog(db,only)}
    tasks = []
    for task, source in members.items():
        if only and only!=task:
            continue
        group = records.get(task)
        report = report_for(group,r['tag'],task not in other)
        issues, checks = [], []
        if report:
            sha = db.execute('SELECT sha FROM reports WHERE id=?',(report['id'],)).fetchone()[0]
            path = location(sha)
            if path.is_file():
                bugs, checks = details(path)
                issues = [{**bug,'key':str(report['id'])+'-'+bug['key']} for bug in bugs]
            else:
                report = None
        item = dict(id=task, name=source['name'], status=source['status'], updated=source['updated'],
                    report=report, issues=issues, otherReport=bool(group and not report),
                    **planfix_summary(source, bool(only)))
        if only:
            item['checks'] = checks
        tasks.append(item)
    result = dict(tasks=tasks,synced=r['synced'],error=r['error'],tag=r['tag'],status=r['status'],id=rid)
    if not only:
        result['columns'] = dict(tasks=sorted(task_statuses),bugs=sorted(bug_statuses))
    return result
