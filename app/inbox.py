"""Resolve an incoming QA report against the local snapshot. Never follow supplied links."""
import hashlib
import json
import re
import time
from urllib.parse import urlsplit

from . import mdreports as md, storage
from .mdreports import require
from .storage import Problem

TOKEN=r'[A-Za-z0-9_-]{16,80}'
STOP=set('для про при все как или это без после если что баг тест проверка тестирование задача задачи работа работает фронт бэк ошибка релиз test bug task'.split())


def check_actor(user):
    if user['role'] not in ('tester','admin'):
        raise Problem('Нужны права тестировщика.',403)


def document(text,task,tag,version=None):
    # Preserve the human-authored sections. Only rebuild the identity block.
    lines=text.split('\n')
    rest=[s for s in lines[1:] if not s.startswith(('- Задача: ','- Релиз: ','- Версия: '))]
    if version is None:
        version=next((s[len('- Версия: '):] for s in lines if s.startswith('- Версия: ')),'1')
    result='\n'.join([lines[0],'',f'- Задача: {task}',f'- Версия: {version}',f'- Релиз: {tag}',
                      '\n'.join(rest).strip()])+'\n'
    return result.encode()


def validate(args,origin):
    require(set(args)<={'title','keywords','task','release','planfixUrl','text'},'Неизвестное поле отчёта.')
    raw=args.get('text')
    require(isinstance(raw,str),'Передайте Markdown в поле text.')
    text=md.decode(raw.encode())
    title,meta,_=md.fields(text)
    require(title==args.get('title'),'Название не совпадает с заголовком Markdown.')
    keywords=args.get('keywords',[])
    require(isinstance(keywords,list) and len(keywords)<=20 and
            all(isinstance(k,str) and k.strip() and len(k)<=100 for k in keywords),'Проверьте ключевые слова.')
    ids=[str(value) for value in (meta.get('Задача'),args.get('task')) if value is not None]
    if 'planfixUrl' in args:
        link=args['planfixUrl']
        require(isinstance(link,str) and len(link)<=2048 and not re.search(r'[\s\\]',link),'Проверьте ссылку Planfix.')
        try:
            url=urlsplit(link)
        except ValueError:
            raise Problem('Проверьте ссылку Planfix.',422) from None
        path=re.fullmatch(r'/task/([1-9]\d{0,9})/?',url.path)
        require(origin and path and url.scheme=='https' and url.netloc.lower()==urlsplit(origin).netloc.lower(),
                'Нужна ссылка на задачу настроенного аккаунта Planfix.')
        ids.append(path[1])
    tags=[v for v in (meta.get('Релиз'),args.get('release')) if v is not None]
    require(all(re.fullmatch('[1-9][0-9]{0,9}',t) for t in ids) and len(set(ids))<=1,'Проверьте номер задачи.')
    require(all(isinstance(t,str) and t and t==t.strip() and not re.search(r'[\r\n]',t) for t in tags)
            and len(set(tags))<=1,'Проверьте тег релиза.')
    task=ids[0] if ids else None
    tag=tags[0] if tags else None
    # Placeholders are only for schema validation. Never persist or publish them.
    md.extract(document(text,task or '1',tag or 'v0.0'))
    return dict(title=title,task=task,tag=tag,keywords=keywords,body=text)


def normalized(name):
    return ' '.join(re.findall(r'[а-яa-z0-9]+',name.casefold().replace('ё','е')))


def words(name):
    return {w for w in normalized(name).split() if len(w)>2 and w not in STOP and not w.isnumeric()}


def members(db):
    for row in db.execute('SELECT id,tag,items,error FROM releases ORDER BY id DESC'):
        for tid,task in json.loads(row['items']).items():
            yield dict(rid=row['id'],tag=row['tag'],task=tid,name=task['name'],error=bool(row['error']))


def resolve(entry,choices):
    candidates=[c for c in choices if not entry['tag'] or c['tag']==entry['tag']]
    title=normalized(entry['title'])
    exact=[c for c in candidates if title and normalized(c['name'])==title]
    if entry['task']:
        hits=[c for c in candidates if c['task']==entry['task']]
        if exact and not any(c in exact for c in hits):
            return None
    elif exact:
        hits=exact if words(title) else []
    else:
        tokens=words(' '.join(entry['keywords'])) if entry['keywords'] else words(title)
        if len(tokens)<2:
            return None
        hits=[c for c in candidates if tokens<=words(c['name'])]
    return hits[0] if len(hits)==1 and not hits[0]['error'] else None


def receipt(db,row):
    ident=row['id']
    if not row['report']:
        return dict(id=ident,status='pending',url=f'/#inbox/{ident}')
    report=db.execute('SELECT task,version,rev,payload FROM reports WHERE id=?',(row['report'],)).fetchone()
    task,v,rev=report['task'],report['version'],report['rev']
    return dict(id=ident,status='published',task=task,release=json.loads(report['payload'])['release'],
                version=v,rev=rev,url=f'/reports/{task}/v{v}/r{rev}')


def status(db,user,key):
    check_actor(user)
    row=db.execute('''SELECT i.* FROM inbox_receipts k JOIN report_inbox i ON i.id=k.entry
                      WHERE k.uid=? AND k.token=?''',(user['id'],key)).fetchone()
    if not row:
        raise Problem('Квитанция не найдена.',404)
    return receipt(db,row)


def submit(db,user,key,args,origin,publish):
    check_actor(user)
    require(re.fullmatch(TOKEN,key),'Нужен Idempotency-Key из 16–80 символов.')
    fingerprint=hashlib.sha256(json.dumps(args,sort_keys=True,ensure_ascii=False).encode()).hexdigest()
    uid=user['id']
    previous=db.execute('''SELECT i.* FROM inbox_receipts k JOIN report_inbox i ON i.id=k.entry
                           WHERE k.uid=? AND k.token=?''',(uid,key)).fetchone()
    if previous:
        if fingerprint!=previous['fingerprint']:
            raise Problem('Этот ключ уже использован для другого отчёта.',409)
        return receipt(db,previous)
    old=db.execute('SELECT * FROM report_inbox WHERE uid=? AND fingerprint=?',(uid,fingerprint)).fetchone()
    if old:
        ident=old['id']
    else:
        entry=validate(args,origin)
        candidate=resolve(entry,list(members(db)))
        report=None
        if candidate:
            task,tag=candidate['task'],candidate['tag']
            raw=document(entry['body'],task,tag)
            latest=storage.latest(db,task)
            if latest and latest['sha']==hashlib.sha256(raw).hexdigest():
                report=latest['id']
            elif latest is None and md.parse(md.decode(raw))['version']==1:
                report=publish(db,user,task,raw,False,create='*')['id']
        if not report:
            from . import media
            media.attach(db,uid,entry['body'],False)
        ident=db.execute('''INSERT INTO report_inbox(uid,fingerprint,title,keywords,task,tag,body,created,report)
                 VALUES(?,?,?,?,?,?,?,?,?)''',(uid,fingerprint,entry['title'],json.dumps(entry['keywords'],ensure_ascii=False),
                 entry['task'],entry['tag'],None if report else entry['body'],int(time.time()),report)).lastrowid
    db.execute('INSERT INTO inbox_receipts VALUES(?,?,?)',(uid,key,ident))
    return status(db,user,key)


def pending(db,user,count=False):
    if user['role'] not in ('admin','tester'):
        return 0 if count else []
    if count:
        return db.execute("SELECT count(*) FROM report_inbox WHERE report IS NULL AND (uid=? OR ?='admin')",
                          (user['id'],user['role'])).fetchone()[0]
    return [dict(r) for r in db.execute('''SELECT i.id,i.title,i.task,i.tag,i.created,u.name AS author
             FROM report_inbox i JOIN authors u ON i.uid=u.id
             WHERE i.report IS NULL AND (i.uid=? OR ?='admin') ORDER BY i.id DESC''',(user['id'],user['role']))]


def review(db,user,ident,args,publish,etag):
    check_actor(user)
    if args is None:
        db.execute('BEGIN')
    row=db.execute("SELECT * FROM report_inbox WHERE id=? AND (uid=? OR ?='admin')",
                   (ident,user['id'],user['role'])).fetchone()
    if not row:
        raise Problem('Отчёт не найден.',404)
    if row['report']:
        return receipt(db,row)
    entry=dict(row)
    entry['keywords']=json.loads(row['keywords'])
    choices=[c for c in members(db) if (not row['task'] or c['task']==row['task']) and
             (not row['tag'] or c['tag']==row['tag'])]
    if args is None:
        for c in choices:
            old=storage.latest(db,c['task'])
            if old:
                c.update(previous=etag(db,old),version=old['version'])
        return dict(id=ident,status='pending',title=row['title'],view=md.presentation(row['body'],draft=True),task=row['task'],
                    tag=row['tag'],keywords=entry['keywords'],choices=choices,suggested=resolve(entry,choices))
    selected=next((c for c in choices if c['rid']==args.get('rid') and c['task']==args.get('task')
                   and c['tag']==args.get('tag') and c['name']==args.get('name')),None)
    if not selected or selected['error']:
        raise Problem('Состав релиза изменился или снимок недоступен. Обновите данные.',409)
    task=selected['task']
    old=storage.latest(db,task)
    if old and (args.get('previous')!=etag(db,old) or args.get('retest') is not True):
        raise Problem('У задачи уже есть отчёт. Подтвердите новый ретест.',409)
    raw=document(row['body'],task,selected['tag'],old['version']+1 if old else 1)
    actor=dict(id=row['uid'],role='tester')
    result=publish(db,actor,task,raw,bool(old),match=args.get('previous') if old else None)
    db.execute('UPDATE report_inbox SET report=?,body=NULL,reviewer=? WHERE id=?',(result['id'],user['id'],ident))
    return receipt(db,db.execute('SELECT * FROM report_inbox WHERE id=?',(ident,)).fetchone())
