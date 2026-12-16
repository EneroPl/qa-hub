"""Read-only projection of the Planfix snapshot and release-specific test results."""
import json
import mmap
import re
from functools import lru_cache

from .reports import REGISTRY, safe
from .planfix import task_checks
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
    total = len(checklist)
    completed = sum(item['done'] is True for item in checklist)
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


def build(db, rid, only=None):
    r = db.execute('SELECT * FROM releases WHERE id=?',(rid,)).fetchone()
    if not r:
        raise Problem('Релиз не найден.',404)
    members = json.loads(r['items'])
    if only and only not in members:
        raise Problem('Задачи больше нет в этом релизе.',404)
    other = set()
    for row in db.execute('SELECT items FROM releases WHERE id<>?',(rid,)):
        other.update(json.loads(row['items']))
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
        checks_pf = task_checks(source)
        item = dict(id=task, name=source['name'], status=source['status'], updated=source['updated'],
                    report=report, issues=issues, otherReport=bool(group and not report),
                    **readiness(checks_pf, source.get('reopened')))
        if only:
            item['checks'] = checks
            item['checklist'] = checks_pf
        tasks.append(item)
    return dict(tasks=tasks,synced=r['synced'],error=r['error'],tag=r['tag'],status=r['status'],id=rid)
