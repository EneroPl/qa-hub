"""Read-only projection of the Planfix snapshot and release-specific test results."""
import json
import re
from functools import lru_cache

from .mdreports import safe
from . import mdreports, regression, quality
from .planfix import BUG, task_checks, walk, automatic_for
from .storage import catalog, Problem


def releases(db):
    rows = [dict(row,automatic=automatic_for(row['status'])) for row in db.execute('SELECT id,tag,status,synced,error FROM releases')]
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
    data = mdreports.read(path)
    issues, checks = [], []
    for index, i in enumerate(data['issues']):
        if not i.get('incidental') and not i.get('technical'):
            issues.append(dict(key=str(index+1), code=safe(i['id'],80),
                               title=i['title'], detail=mdreports.issue_details(data,i),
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


def review_issue(db,user,args):
    """Dismiss or restore only a real QA issue in the currently selected report."""
    if user['role'] not in ('admin','tester'):
        raise Problem('Удалять баги могут тестировщики и администраторы.',403)
    rid,tid,key=args.get('release'),args.get('task'),args.get('key')
    if (type(rid)!=int or not isinstance(tid,str) or not tid.isdecimal() or
            not isinstance(key,str) or not re.fullmatch(r'[1-9]\d{0,18}-[1-9]\d{0,8}',key)
            or args.get('action') not in ('dismiss','restore')):
        raise Problem('Выберите баг из отчёта QA.',422)
    task=build(db,rid,tid)['tasks'][0]
    remove=args['action']=='dismiss'
    collection=task['issues'] if remove else task.get('removedIssues',[])
    if not any(i['key']==key for i in collection):
        raise Problem('Список багов изменился. Обновите задачу.',409)
    report,index=map(int,key.split('-'))
    if remove:
        db.execute('INSERT INTO dismissed_issues VALUES(?,?,?,unixepoch())',(report,index,user['id']))
    else:
        db.execute('DELETE FROM dismissed_issues WHERE report=? AND item=?',(report,index))
    quality.published(db,tid,task['report']['release'])
    return dict(ok=True)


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
                             status=issue_status(node),description=node.get('description')))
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


def evidence_files(paths,refs):
    # quality.links excludes dismissed findings and superseded revisions.
    media={}
    for ref in refs:
        path=paths.get(ref['id'])
        if path and path.is_file():
            for issue in details(path)[0]:
                if int(issue['key'])==ref['item']:
                    for file in issue['detail'].get('media',[]):
                        media.setdefault(file['url'],file)
    return list(media.values())


def document(db,rid):
    evidence=[]
    data=build(db,rid,evidence=evidence)
    return data,evidence


def build(db, rid, only=None, *, evidence=None):
    r = db.execute('SELECT * FROM releases WHERE id=?',(rid,)).fetchone()
    if not r:
        raise Problem('Релиз не найден.',404)
    members = json.loads(r['items'])
    if only and only not in members:
        raise Problem('Задачи больше нет в этом релизе.',404)
    task_statuses, bug_statuses = set(), set()
    if not only and evidence is None:
        collect_statuses(members, task_statuses, bug_statuses)
        for row in db.execute('SELECT labels FROM release_index WHERE rid<>? AND labels IS NOT NULL',(rid,)):
            shared_tasks,shared_bugs=json.loads(row['labels'])
            task_statuses.update(shared_tasks)
            bug_statuses.update(shared_bugs)
        # Direct imports and older deployment slots may not yet have populated the index.
        for row in db.execute('''SELECT items FROM releases WHERE id<>? AND id NOT IN
                                (SELECT rid FROM release_index WHERE labels IS NOT NULL)''',(rid,)):
            collect_statuses(json.loads(row['items']),task_statuses,bug_statuses)
    paths={}
    records = {g['task']:g for g in catalog(db,only or members.keys(),paths)}
    links=quality.links(db,rid)
    tasks = []
    for task, source in members.items():
        if only and only!=task:
            continue
        group = records.get(task)
        report = regression.report_for(group['history'],task,r['tag']) if group else None
        summary=planfix_summary(source, bool(only))
        linked={}
        for bug in summary['planfixIssues']:
            refs=links.get((task,bug['key']))
            if refs:
                bug['reports']=refs
                if only:
                    bug['media']=evidence_files(paths,refs)
                if report:
                    linked.update({ref['item']:bug['key'] for ref in refs if ref['id']==report['id']})
        if only:
            for node in walk(summary['checklist']):
                refs=links.get((task,node['key']))
                if refs:
                    node['reports']=refs
        issues, checks, removed = [], [], []
        if report:
            path=paths[report['id']]
            if path.is_file():
                bugs, checks = details(path)
                hidden=set(report.get('dismissed',[]))
                for original in bugs:
                    bug=original.copy()
                    detail=bug.pop('detail')
                    if only:
                        bug.update(detail)
                        bug['summary']=detail.get('note') or detail['actual']
                    if int(bug['key']) in linked:
                        continue
                    target=removed if int(bug['key']) in hidden else issues
                    target.append({**bug,'key':str(report['id'])+'-'+bug['key']})
            else:
                report = None
        item = dict(id=task, name=source['name'], status=source['status'], updated=source['updated'],
                    report=report, issues=issues, otherReport=bool(group and not report),
                    **summary)
        if report and linked:
            item['linkedIssues']=linked
            item['report']={**report,'bugs':len(issues),'linked':len(linked)}
        if only:
            item['checks'] = checks
            if removed:
                item['removedIssues']=removed
        tasks.append(item)
    result = dict(tasks=tasks,synced=r['synced'],error=r['error'],tag=r['tag'],status=r['status'],id=rid)
    result['automatic']=automatic_for(r['status'])
    monitor=db.execute('''SELECT seq,observed,last_auto,coalesce(i.qa,0) AS qaSeq
                          FROM monitoring m LEFT JOIN release_index i USING(rid) WHERE rid=?''',(rid,)).fetchone()
    if monitor:
        result['monitor']=dict(monitor)
    reused=[source['emptyListsAsOf'] for tid,source in members.items()
            if (not only or tid==only) and source.get('emptyListsAsOf')]
    if reused:
        result['emptyListsAsOf']=min(reused)
    if not only:
        inputs=list(regression.inputs(db,result,records,paths))
        result['regression']=regression.summary(db,result,inputs)
        if evidence is None:
            result['columns']=dict(tasks=sorted(task_statuses),bugs=sorted(bug_statuses))
        else:
            evidence.extend(inputs)
    return result
