"""Per-release observations and QA evidence. All writes share the snapshot transaction."""
from collections import Counter, defaultdict
from datetime import datetime, timedelta, timezone
import json
import re
import time
import unicodedata

from . import mdreports, storage
from .planfix import BUG, task_checks, walk

MSK = timezone(timedelta(hours=3))


def init(db):
    db.executescript("""
        CREATE TABLE IF NOT EXISTS monitoring(
            rid INTEGER PRIMARY KEY REFERENCES releases(id), since INTEGER NOT NULL,
            observed INTEGER NOT NULL, seq INTEGER NOT NULL DEFAULT 0, auto_started INTEGER DEFAULT 0,
            full_sync INTEGER DEFAULT 0, last_auto INTEGER DEFAULT 0);
        CREATE TABLE IF NOT EXISTS release_index(
            rid INTEGER PRIMARY KEY REFERENCES releases(id) ON DELETE CASCADE,
            labels TEXT, qa INTEGER NOT NULL DEFAULT 0);
        CREATE TRIGGER IF NOT EXISTS invalidate_labels AFTER UPDATE OF items ON releases
            BEGIN UPDATE release_index SET labels=NULL WHERE rid=NEW.id; END;
        CREATE TABLE IF NOT EXISTS directory_stamp(singleton INTEGER PRIMARY KEY, stamp TEXT NOT NULL);
        INSERT OR IGNORE INTO directory_stamp VALUES(1,hex(randomblob(12)));
        CREATE TRIGGER IF NOT EXISTS directory_added AFTER INSERT ON releases
            BEGIN UPDATE directory_stamp SET stamp=hex(randomblob(12)); END;
        CREATE TRIGGER IF NOT EXISTS directory_removed AFTER DELETE ON releases
            BEGIN UPDATE directory_stamp SET stamp=hex(randomblob(12)); END;
        CREATE TRIGGER IF NOT EXISTS directory_changed AFTER UPDATE OF tag,status,synced,error ON releases
            BEGIN UPDATE directory_stamp SET stamp=hex(randomblob(12)); END;
        CREATE TABLE IF NOT EXISTS daily(
            rid INTEGER REFERENCES releases(id), day TEXT, ready INTEGER, total INTEGER,
            PRIMARY KEY(rid,day));
        CREATE TABLE IF NOT EXISTS release_events(
            id INTEGER PRIMARY KEY, rid INTEGER NOT NULL REFERENCES releases(id),
            seq INTEGER NOT NULL, created INTEGER NOT NULL, kind TEXT NOT NULL,
            task TEXT, name TEXT, issue TEXT, title TEXT, before TEXT, after TEXT);
        CREATE INDEX IF NOT EXISTS events_by_release ON release_events(rid,id);
        CREATE TABLE IF NOT EXISTS observed_bugs(
            rid INTEGER REFERENCES releases(id), task TEXT, issue TEXT, initial INTEGER NOT NULL,
            PRIMARY KEY(rid,task,issue));
        CREATE TABLE IF NOT EXISTS qa_evidence(
            rid INTEGER REFERENCES releases(id), report INTEGER REFERENCES reports(id),
            item INTEGER, identity TEXT NOT NULL, pf TEXT, PRIMARY KEY(rid,report,item));
    """)
    db.execute('BEGIN IMMEDIATE')
    for row in db.execute('SELECT * FROM releases WHERE id NOT IN (SELECT rid FROM monitoring)').fetchall():
        observe(db,row['id'],None)
    # Backfill old installations without creating Planfix observations or QA events.
    for row in db.execute('''SELECT id,items FROM releases WHERE id NOT IN
                             (SELECT rid FROM release_index WHERE labels IS NOT NULL)'''):
        index_columns(db,row['id'],json.loads(row['items']))


def index_columns(db,rid,items):
    from .board import collect_statuses
    tasks,bugs=set(),set()
    collect_statuses(items,tasks,bugs)
    db.execute('''INSERT INTO release_index(rid,labels) VALUES(?,?)
                  ON CONFLICT(rid) DO UPDATE SET labels=excluded.labels''',
               (rid,json.dumps([sorted(tasks),sorted(bugs)],ensure_ascii=False)))


def qa_changed(db,rid):
    db.execute('''INSERT INTO release_index(rid,qa) VALUES(?,1)
                  ON CONFLICT(rid) DO UPDATE SET qa=qa+1''',(rid,))


def normalize(title):
    text=unicodedata.normalize('NFKC',title).strip().casefold().replace('ё','е')
    # Keep meaningful symbols, including a minus between digits and a missing
    # negation. Punctuation and whitespace must not turn 1.5 into 15.
    return ' '.join(re.findall(r'\w+|[+<>=/−%]|(?<=\d)[.,:-](?=\d)',BUG.sub('',text)))


def bugs(source):
    return {('pf-task-' if 'status' in node else 'pf-item-')+str(node['id']):node
            for node in walk(task_checks(source) or []) if BUG.match(node['name'])}


def match(issues, planfix):
    """Only one-to-one matches within the same task and exact release tag."""
    titles=defaultdict(list)
    descriptions=defaultdict(list)
    for key,bug in planfix.items():
        titles[normalize(bug['name'])].append(key)
        if bug.get('description'):
            descriptions[normalize(bug['description'])].append(key)
    proposals={}
    for index,issue in issues:
        title=normalize(issue['title'])
        summary=normalize(issue['summary'])
        names=titles.get(title,[])
        texts=descriptions.get(summary,[]) if len(summary)>=36 and len(summary.split())>=5 else []
        if names and texts:
            hits=set(names).intersection(texts)
        elif not texts and len(title)>=10 and len(title.split())>=2:
            hits=set(names)
        else:
            hits=set()
        if len(hits)==1:
            proposals[index]=next(iter(hits))
    counts=Counter(proposals.values())
    return {i:key for i,key in proposals.items() if counts[key]==1}


def reconcile(db,rid,tag,items,task=None):
    """Revisit published versions when either the report or Planfix changes."""
    if not items:
        return
    query="""SELECT r.id,r.task,r.sha,r.version,r.rev FROM reports r
             WHERE json_extract(payload,'$.release')=? AND json_extract(payload,'$.format')='md'
             AND NOT EXISTS(SELECT 1 FROM reports n WHERE n.task=r.task AND n.version=r.version AND n.rev>r.rev)"""
    args=(tag,)
    if task:
        query+=' AND r.task=?'
        args+=(task,)
    for row in db.execute(query,args):
        tid,report=row['task'],row['id']
        if tid not in items:
            continue
        path=storage.location(row['sha'])
        if not path.is_file():
            continue
        hidden=storage.dismissed(db,report)
        issues=[(n,i) for n,i in enumerate(mdreports.read(path)['issues'],1)
                if not i['technical'] and not i['incidental'] and n not in hidden]
        known=dict(db.execute('SELECT item,pf FROM qa_evidence WHERE rid=? AND report=? AND pf IS NOT NULL',
                              (rid,report)))
        pf=bugs(items[tid])
        prior={}
        if row['rev']>1:
            prior=dict(db.execute('''SELECT e.identity,e.pf FROM qa_evidence e JOIN reports r ON r.id=e.report
                                     WHERE e.rid=? AND r.task=? AND r.version=? AND r.rev=? AND e.pf IS NOT NULL''',
                                  (rid,tid,row['version'],row['rev']-1)))
        proposals=match(issues,pf)
        occurrences=Counter()
        for index,i in issues:
            title=normalize(i['title'])
            occurrences[title]+=1
            identity=json.dumps([title,occurrences[title]],ensure_ascii=False)
            key=known.get(index) or proposals.get(index) or prior.get(identity)
            if index not in known and key and key in known.values():
                key=None
            db.execute('''INSERT INTO qa_evidence VALUES(?,?,?,?,?)
                          ON CONFLICT(rid,report,item) DO UPDATE SET pf=excluded.pf WHERE pf IS NOT excluded.pf''',
                       (rid,report,index,identity,key))


def published(db,task,tag):
    for r in db.execute('SELECT id,items FROM releases WHERE tag=?',(tag,)):
        items=json.loads(r['items'])
        if task in items:
            reconcile(db,r['id'],tag,items,task)
            qa_changed(db,r['id'])


# Only the latest revision of each version contributes to the live index.
EVIDENCE="""SELECT e.report,e.item,e.identity,e.pf,r.task,r.version,r.rev
    FROM qa_evidence e JOIN reports r ON r.id=e.report JOIN releases l ON l.id=e.rid
    WHERE e.rid=? AND json_extract(r.payload,'$.release')=l.tag
    AND NOT EXISTS(SELECT 1 FROM dismissed_issues d WHERE d.report=e.report AND d.item=e.item)
    AND NOT EXISTS(SELECT 1 FROM reports n WHERE n.task=r.task AND n.version=r.version AND n.rev>r.rev)"""


def links(db,rid):
    result=defaultdict(list)
    for row in db.execute(EVIDENCE+' AND e.pf IS NOT NULL ORDER BY r.version DESC',(rid,)):
        result[row['task'],row['pf']].append(dict(id=row['report'],item=row['item'],task=row['task'],
                                                  version=row['version'],rev=row['rev']))
    return result


def state(source):
    from .board import readiness
    return readiness(task_checks(source) if source.get('treeLoaded') else None,source.get('reopened'))


def observe(db,rid,previous,*,full=False,automatic=False,now=None):
    """Compare only successful observations. The initial snapshot is a baseline, not a batch of events."""
    now=int(time.time()) if now is None else now
    release=db.execute('SELECT * FROM releases WHERE id=?',(rid,)).fetchone()
    items=json.loads(release['items'])
    index_columns(db,rid,items)
    db.execute('INSERT OR IGNORE INTO monitoring(rid,since,observed) VALUES(?,?,?)',(rid,now,now))
    db.execute('''UPDATE monitoring SET seq=seq+1,observed=?,
                  full_sync=CASE WHEN ? THEN ? ELSE full_sync END,
                  last_auto=CASE WHEN ? THEN ? ELSE last_auto END WHERE rid=?''',
               (now,full,now,automatic,now,rid))
    seq=db.execute('SELECT seq FROM monitoring WHERE rid=?',(rid,)).fetchone()[0]
    old=json.loads(previous['items']) if previous else {}
    current={tid:state(source) for tid,source in items.items()}
    done=sum(v['readiness']=='ready' for v in current.values())
    if any(v['readiness']=='unknown' for v in current.values()):
        done=None
    day=datetime.fromtimestamp(now,MSK).date().isoformat()
    db.execute('INSERT OR REPLACE INTO daily VALUES(?,?,?,?)',(rid,day,done,len(items)))

    def event(kind,tid=None,before='',after='',key=None,title=''):
        name=(items.get(tid) or old.get(tid) or {}).get('name','')
        db.execute('''INSERT INTO release_events(rid,seq,created,kind,task,name,issue,title,before,after)
                      VALUES(?,?,?,?,?,?,?,?,?,?)''',(rid,seq,now,kind,tid,name,key,title,before,after))

    if previous:
        if previous['status']!=release['status']:
            event('release',before=previous['status'],after=release['status'])
        for tid in old.keys()-items.keys():
            event('removed',tid)
    for tid,source in items.items():
        former=old.get(tid)
        if previous and not former:
            event('added',tid,after=source['status'])
        if former:
            prior,latest=state(former),current[tid]
            if former['status']!=source['status']:
                event('status',tid,former['status'],source['status'])
            if former['name']!=source['name']:
                event('renamed',tid,former['name'],source['name'])
            if prior!=latest and 'unknown' not in (prior['readiness'],latest['readiness']):
                kind='progress'
                if prior['readiness']=='ready' and latest['total'] and latest['completed']<latest['total']:
                    kind='returned'
                elif latest['readiness']=='ready' and prior['readiness']!='ready':
                    kind='ready'
                event(kind,tid,*(f"{s['completed']} из {s['total']}" for s in (prior,latest)))
        current_bugs=bugs(source)
        old_bugs=bugs(former) if former else {}
        for key,bug in current_bugs.items():
            inserted=db.execute('INSERT OR IGNORE INTO observed_bugs VALUES(?,?,?,?)',
                                (rid,tid,key,not previous)).rowcount
            if not previous:
                continue
            prior=old_bugs.get(key)
            if prior is None:
                kind='found' if inserted else 'restored'
            elif prior['done']!=bug['done']:
                kind='fixed' if bug['done'] else 'reopened'
            elif prior.get('status')!=bug.get('status') or prior['name']!=bug['name']:
                kind='bugStatus'
            else:
                continue
            def label(b):
                return (b.get('status') or ('Выполнен' if b['done'] else 'Открыт')) if b else ''
            event(kind,tid,label(prior),label(bug),key,bug['name'])
        for key in old_bugs.keys()-current_bugs.keys():
            event('bugRemoved',tid,key=key,title=old_bugs[key]['name'])
    reconcile(db,rid,release['tag'],items)
    from . import taskbook
    taskbook.observe(db,release,items,old,now)


def report(db,rid,until=None,period='all',kind='all'):
    db.execute('BEGIN')
    release=db.execute('SELECT * FROM releases WHERE id=?',(rid,)).fetchone()
    if not release:
        raise storage.Problem('Релиз не найден.',404)
    meta=db.execute('SELECT m.*,coalesce(i.qa,0) AS qaSeq FROM monitoring m LEFT JOIN release_index i USING(rid) WHERE m.rid=?',(rid,)).fetchone()
    if not meta:
        raise storage.Problem('Ещё нет снимка релиза.',404)
    counts=dict(db.execute('SELECT kind,count(*) FROM release_events WHERE rid=? GROUP BY kind',(rid,)))
    bugs,initial=db.execute('SELECT count(*),coalesce(sum(initial),0) FROM observed_bugs WHERE rid=?',(rid,)).fetchone()
    qa={}
    for row in db.execute(EVIDENCE,(rid,)):
        key=(row['task'],row['identity'])
        qa[key]=qa.get(key,False) or bool(row['pf'])
    days=[dict(r) for r in db.execute('SELECT day,ready,total FROM daily WHERE rid=? ORDER BY day',(rid,))]
    members=json.loads(release['items'])
    ever=set(members)
    ever.update(row[0] for row in db.execute(
        "SELECT DISTINCT task FROM release_events WHERE rid=? AND kind='removed'",(rid,)))
    if period not in ('all','last','day','week') or kind not in (
            'all','returned','ready','found','fixed','reopened','added','removed','status','progress',
            'release','restored','bugStatus','bugRemoved','renamed'):
        raise storage.Problem('Неизвестный фильтр истории.')
    start=int(time.time())-{'day':86400,'week':604800}[period] if period in ('day','week') else 0
    events=[dict(r,available=r['task'] in members) for r in db.execute(
        '''SELECT id,seq,created,kind,task,name,issue,title,before,after FROM release_events
           WHERE rid=? AND id<? AND created>=? AND seq>=? AND (?='all' OR kind=?)
           ORDER BY id DESC LIMIT 101''',(rid,until or 2**63-1,start,meta['seq'] if period=='last' else 0,kind,kind))]
    return dict(since=meta['since'],observed=meta['observed'],seq=meta['seq'],qaSeq=meta['qaSeq'],lastAuto=meta['last_auto'],
                fullSync=meta['full_sync'],tasks=len(members),ever=len(ever),
                planfix=bugs,baseline=initial,qa=sum(not v for v in qa.values()),
                counts=counts,days=days,events=events[:100],more=len(events)>100)
