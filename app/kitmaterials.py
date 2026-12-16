"""Private, short-lived material sets. No Planfix URLs or secrets in the cache."""
import json
import re
import secrets
import time

from . import media, storage
from .storage import Problem

TTL = 24 * 3600
MAX_SETS = 128
MAX_BYTES = 256 * 1024 * 1024
ROUTE = re.compile(r'/api/kit/materials/([a-f0-9]{32})(?:/(IMG-0[1-8]))?')


def unavailable():
    return Problem('Материалы недоступны. Создайте новый запрос в QA Hub под своим аккаунтом.',404)


def cleanup(db):
    # The writer lock also serializes this sweep with file creation across deploy slots.
    db.execute('DELETE FROM kit_sets WHERE expires<=?',(int(time.time()),))
    root = storage.DATA/'kit-materials'
    if not root.is_dir():
        return
    live = {row[0] for row in db.execute('SELECT DISTINCT sha256 FROM kit_images')}
    for file in root.iterdir():
        if re.fullmatch(r'[0-9a-f]{64}(?:\.part)?',file.name) and file.name not in live:
            try:
                file.unlink(missing_ok=True)
            except PermissionError:
                # On Windows a download can still be open. Retry next minute.
                pass


def describe(db,row):
    images = db.execute('''SELECT id,name,mime,size,sha256 FROM kit_images
                           WHERE ref=? ORDER BY id''',(row['ref'],))
    return {**dict(row),'images':[dict(im) for im in images]}


def store(db,uid,rid,task,tag,images,*,bug=None):
    # Only after the network reads. Never hold SQLite's writer lock while fetching Planfix.
    db.execute('BEGIN IMMEDIATE')
    owner = db.execute("SELECT 1 FROM users WHERE id=? AND active=1 AND role IN ('tester','admin')",(uid,)).fetchone()
    if not owner:
        raise Problem('Войдите в сервис под учётной записью тестировщика.',403)
    release = db.execute('SELECT items FROM releases WHERE id=? AND tag=?',(rid,tag)).fetchone()
    if not release or task not in json.loads(release['items']):
        raise Problem('Состав релиза изменился. Обновите задачу.',409)
    now = int(time.time())
    ref = secrets.token_hex(16)
    row = dict(ref=ref,rid=rid,task=task,tag=tag,expires=now+(1800 if bug else TTL))
    if db.execute('SELECT COUNT(*) FROM kit_sets WHERE uid=? AND expires>?',(uid,now)).fetchone()[0]>=MAX_SETS:
        raise Problem('Слишком много запросов с материалами. Повторите позже.',429)
    db.execute('INSERT INTO kit_sets(ref,uid,rid,task,tag,expires) VALUES(:ref,:uid,:rid,:task,:tag,:expires)',
               dict(row,uid=uid))
    if bug:
        from .attachments import require_bug
        require_bug(db,rid,task,bug)
        db.execute('INSERT INTO bug_media(ref,bug) VALUES(?,?)',(ref,bug))
    for i,(name,mime,digest,raw) in enumerate(images,1):
        db.execute('INSERT INTO kit_images(ref,id,name,mime,size,sha256) VALUES(?,?,?,?,?,?)',
                   (ref,f'IMG-{i:02}',name,mime,len(raw),digest))
    size = db.execute('SELECT SUM(size) FROM (SELECT sha256, MAX(size) AS size FROM kit_images GROUP BY sha256)').fetchone()[0]
    if size>MAX_BYTES:
        raise Problem('Хранилище временных изображений заполнено. Повторите позже.',429)
    root = storage.DATA/'kit-materials'
    root.mkdir(mode=0o700,exist_ok=True)
    for _,_,digest,raw in images:
        target = root/digest
        if not target.exists():
            temp = root/(digest+'.part')
            temp.write_bytes(raw)
            temp.replace(target)
    result = describe(db,row)
    db.commit()
    return result


def serve(request,db,uid,ref,image):
    if request.post:
        raise Problem('Материалы доступны только для чтения.',405)
    if request.env.get('QUERY_STRING'):
        raise Problem('Параметры запроса не поддерживаются.')
    db.execute('BEGIN')
    row = db.execute('''SELECT s.ref,s.rid,s.task,s.tag,s.expires FROM kit_sets s
                        JOIN releases r ON r.id=s.rid AND r.tag=s.tag
                        WHERE s.ref=? AND s.uid=? AND s.expires>?
                        AND NOT EXISTS(SELECT 1 FROM bug_media b WHERE b.ref=s.ref)''',(ref,uid,int(time.time()))).fetchone()
    if not row:
        raise unavailable()
    members = db.execute('SELECT items FROM releases WHERE id=?',(row['rid'],)).fetchone()
    if row['task'] not in json.loads(members[0]):
        raise unavailable()
    if not image:
        return request.respond(describe(db,row))
    record = db.execute('SELECT mime,size,sha256 FROM kit_images WHERE ref=? AND id=?',(ref,image)).fetchone()
    if not record:
        raise unavailable()
    file = storage.DATA/'kit-materials'/record['sha256']
    try:
        if file.stat().st_size!=record['size']:
            raise unavailable()
        request.headers.extend([('Content-Disposition',f'attachment; filename="{image}.{media.FORMATS[record["mime"]]}"'),
                                ('ETag','"'+record['sha256']+'"')])
        return request.respond(file,mime=record['mime'])
    except FileNotFoundError:
        raise unavailable() from None
