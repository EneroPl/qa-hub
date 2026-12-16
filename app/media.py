"""Same-origin report media. Never follow Markdown URLs or serve user-supplied HTML."""
import base64
import binascii
import hashlib
import os
import re
import secrets
import time

from . import storage
from .storage import Problem

LIMIT=32*1024*1024
FORMATS={'image/png':'png','image/jpeg':'jpg','image/webp':'webp','image/gif':'gif',
         'video/mp4':'mp4','video/webm':'webm'}
REF=r'[a-f0-9]{64}\.(?:png|jpg|webp|gif|mp4|webm)'
PREFIX='/api/media/'


def path(ref):
    return storage.DATA/'media'/ref


def identify(data):
    if data.startswith(b'\x89PNG\r\n\x1a\n') and data[12:16]==b'IHDR':
        return 'image/png'
    if data.startswith(b'\xff\xd8\xff'):
        return 'image/jpeg'
    if data.startswith(b'RIFF') and data[8:12]==b'WEBP':
        return 'image/webp'
    if data.startswith((b'GIF87a',b'GIF89a')):
        return 'image/gif'
    if data[4:8]==b'ftyp' and data[8:12] in (b'isom',b'iso2',b'mp41',b'mp42',b'avc1',b'M4V ',b'dash',b'iso5',b'iso6'):
        return 'video/mp4'
    if data.startswith(b'\x1aE\xdf\xa3') and b'webm' in data[:128]:
        return 'video/webm'
    return None


def record(db,uid,ref):
    db.execute('''INSERT INTO media_uploads(ref,uid,created) VALUES(?,?,?)
                  ON CONFLICT(ref,uid) DO UPDATE SET created=excluded.created''',(ref,uid,int(time.time())))


def upload(db,uid,env,lock):
    size=int(env.get('CONTENT_LENGTH') or 0)
    mime=env.get('CONTENT_TYPE','').split(';')[0].strip().lower()
    if not 0<size<=LIMIT:
        raise Problem('Медиафайл должен быть от 1 байта до 32 МиБ.',413)
    if mime not in FORMATS:
        raise Problem('Допустимы PNG, JPEG, WebP, GIF, MP4 и WebM.',415)
    tmp=storage.TEMP/(secrets.token_hex(24)+'.part')
    digest=hashlib.sha256()
    try:
        left=size
        with tmp.open('xb') as out:
            while left:
                block=env['wsgi.input'].read(min(left,131072))
                if not block:
                    raise Problem('Загрузка прервалась.')
                if left==size and identify(block[:128])!=mime:
                    raise Problem('Файл не соответствует указанному формату.',422)
                digest.update(block)
                out.write(block)
                left-=len(block)
        ref=digest.hexdigest()+'.'+FORMATS[mime]
        lock()
        if not path(ref).exists():
            os.replace(tmp,path(ref))
        record(db,uid,ref)
        return dict(url=PREFIX+ref,mime=mime,size=size)
    finally:
        tmp.unlink(missing_ok=True)


def parse(value,bind=None):
    result=[]
    for line in value.splitlines():
        match=re.fullmatch(r'(!?)\[([^\[\]\r\n]{1,140})\]\(([^()\s]+)\)',line)
        if not match or len(result)>=8:
            raise Problem('Нужно до 8 вложений, каждое отдельной строкой Markdown.',422)
        image,label,href=match.groups()
        raw=None
        if href.startswith('data:'):
            header,_,encoded=href[5:].partition(';base64,')
            try:
                raw=base64.b64decode(encoded,validate=True)
            except (ValueError,binascii.Error):
                raise Problem('Некорректный base64 в поле «Медиа».',422) from None
            if header not in FORMATS or identify(raw[:128])!=header:
                raise Problem('Неверный тип вложения в Markdown.',422)
            ref=hashlib.sha256(raw).hexdigest()+'.'+FORMATS[header]
            mime=header
        elif href.startswith(PREFIX) and re.fullmatch(REF,href[len(PREFIX):]):
            ref=href[len(PREFIX):]
            mime=next(k for k,v in FORMATS.items() if ref.endswith('.'+v))
            if not path(ref).is_file():
                raise Problem('Медиафайл ещё не загружен в QA Hub.',422)
        else:
            raise Problem('Для медиа используйте результат загрузки QA Hub или data URI.',422)
        if bool(image)!=mime.startswith('image/'):
            raise Problem('Для изображения используйте ![подпись](…), для видео — [подпись](…).',422)
        if bind:
            bind(ref,raw)
        result.append(dict(label=label,mime=mime,url=PREFIX+ref))
    return result


def attach(db,uid,text,published):
    """Reserve pending media, publish with a report, and keep raw base64 out of JSON."""
    if '- Медиа: ' not in text:
        return
    from .mdreports import fields
    def bind(ref,raw):
        if raw is not None:
            if not path(ref).exists():
                tmp=storage.TEMP/(secrets.token_hex(24)+'.part')
                try:
                    tmp.write_bytes(raw)
                    os.replace(tmp,path(ref))
                finally:
                    tmp.unlink(missing_ok=True)
            record(db,uid,ref)
        if not db.execute('''SELECT 1 FROM media_uploads WHERE ref=? AND
                           (uid=? OR used=2 OR (used=1 AND EXISTS
                           (SELECT 1 FROM users WHERE id=? AND role='admin')))''',(ref,uid,uid)).fetchone():
            raise Problem('У вложения нет доступной загрузки. Загрузите файл повторно.',422)
        record(db,uid,ref)
        db.execute('UPDATE media_uploads SET used=max(used,?) WHERE ref=? AND uid=?',
                   (2 if published else 1,ref,uid))
    for _,_,_,values in fields(text)[2]:
        if 'Медиа' in values:
            parse(values['Медиа'],bind)


def cleanup(db):
    expired=db.execute('DELETE FROM media_uploads WHERE used=0 AND created<? RETURNING ref',
                       (int(time.time())-86400,)).fetchall()
    for ref, in expired:
        if not db.execute('SELECT 1 FROM media_uploads WHERE ref=?',(ref,)).fetchone():
            path(ref).unlink(missing_ok=True)


def resolve(db,user,ref):
    file=path(ref)
    if not db.execute('''SELECT 1 FROM media_uploads WHERE ref=? AND
            (used=2 OR uid=? OR (used=1 AND ?='admin'))''',(ref,user['id'],user['role'])).fetchone() or not file.is_file():
        raise Problem('Вложение недоступно.',404)
    mime=next(k for k,v in FORMATS.items() if ref.endswith('.'+v))
    return file,mime


def serve(request,db,user,ref):
    return serve_file(request,*resolve(db,user,ref))


def serve_file(request,file,mime):
    size=file.stat().st_size
    request.headers.append(('Accept-Ranges','bytes'))
    wanted=request.env.get('HTTP_RANGE')
    if not wanted:
        return request.respond(file,mime=mime)
    m=re.fullmatch(r'bytes=([0-9]{0,12})-([0-9]{0,12})',wanted)
    if not m or not (m[1] or m[2]):
        raise Problem('Неверный диапазон.',416)
    start=int(m[1]) if m[1] else max(0,size-int(m[2]))
    end=min(size-1,int(m[2])) if m[1] and m[2] else size-1
    if start>end:
        request.headers.append(('Content-Range',f'bytes */{size}'))
        raise Problem('Диапазон за пределами файла.',416)
    request.headers.extend([('Content-Type',mime),('Content-Length',str(end-start+1)),
                            ('Content-Range',f'bytes {start}-{end}/{size}')])
    request.start('206 Partial Content',request.headers)
    def chunks():
        with file.open('rb') as f:
            f.seek(start)
            while f.tell()<=end:
                data=f.read(min(131072,end+1-f.tell()))
                if not data:
                    break
                yield data
    return chunks()
