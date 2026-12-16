"""Read a task description or bug attachments on demand. No file paths from the client."""
import base64
import binascii
import hashlib
import http.client
import json
import os
import re
import threading
import time
from urllib.parse import urljoin, urlsplit

from . import media, planfix, kitmaterials
from .storage import Problem

# Leave the other WSGI workers available while Planfix serves attachments.
_slot = threading.BoundedSemaphore(1)
LIMIT = 8 * 1024 * 1024
MAX_IMAGES = 8
IMAGE = re.compile(r'\.(?:png|jpe?g|gif|webp)$', re.I)
HOST = re.compile(r'(?:[a-z0-9-]+\.)+planfix\.(?:ru|com)')


class Description(planfix.Description):
    def __init__(self,video=False):
        super().__init__()
        self.video = video
        self.inline = []
        self.references = {}

    def handle_starttag(self, tag, attrs):
        super().handle_starttag(tag, attrs)
        if (tag == 'img' or self.video and tag in ('video','source')) and not self.hidden:
            # Only inline data and verified Planfix getfile URLs can supply image bytes.
            fields = dict(attrs)
            src = fields.get('src') or ''
            caption = fields.get('alt') or fields.get('title') or ''
            if src.startswith('data:image/') or self.video and src.startswith('data:video/'):
                self.inline.append((caption,src))
            elif src:
                self.references.setdefault(src,caption)


def _signed_image(src):
    # Only Planfix's own signed getfile operation, never arbitrary src, API paths or actions.
    origin = os.environ['QA_PLANFIX_ORIGIN'].rstrip('/')
    return bool(re.fullmatch(re.escape(origin) +
        r'/\?action=getfile&uniqueid=[1-9][0-9]{0,18}&planfixauth=[a-zA-Z0-9._~-]{12,256}', src))


def _get(path, limit, *, binary=False):
    host = urlsplit(os.environ['QA_PLANFIX_ORIGIN']).hostname
    signed = binary and _signed_image(path)
    url = path if signed else 'https://' + host + '/rest/' + path
    for hop in range(4):
        target = urlsplit(url)
        # A signed Planfix download may redirect to its specific storage bucket.
        storage_redirect = hop>0 and binary and target.hostname=='planfix.storage.yandexcloud.net'
        if (target.scheme != 'https' or not (HOST.fullmatch(target.hostname or '') or storage_redirect) or
                target.username is not None or target.password is not None or target.port not in (None,443)):
            raise Problem('Адрес загрузки файла не принадлежит Planfix.',502)
        headers = {'Accept':'application/octet-stream, image/*, video/*' if binary else 'application/json'}
        if not hop:
            planfix.request_slot()
            if not signed:
                headers['Authorization'] = 'Bearer ' + os.environ['QA_PLANFIX_TOKEN']
        # The local relay is bound to the account host. Never forward credentials on redirects.
        conn = (planfix.connection(host) if target.hostname == host
                else http.client.HTTPSConnection(target.hostname,timeout=10))
        try:
            conn.request('GET', target.path + ('?' + target.query if target.query else ''), headers=headers)
            response = conn.getresponse()
            if binary and not storage_redirect and response.status in (301,302,303,307,308) and response.getheader('Location'):
                url = urljoin(url,response.getheader('Location'))
                continue
            if response.status == 429:
                raise Problem('Исчерпан лимит запросов Planfix. Повторите позже.',429)
            if response.status in (401,403):
                raise Problem('У интеграции нет доступа к этим данным Planfix.',502)
            if response.status != 200:
                raise Problem('Planfix не вернул запрошенные данные.',502)
            raw = response.read(limit+1)
            if len(raw)>limit:
                raise Problem('Превышен лимит размера контекста.',413)
            if response.length:
                raise http.client.IncompleteRead(raw)
            if binary:
                return raw
            payload = json.loads(raw)
            if not isinstance(payload,dict) or payload.get('result')!='success':
                raise Problem('Planfix не вернул данные задачи.',502)
            return payload
        finally:
            conn.close()
    raise Problem('Не удалось получить файл из Planfix.',502)


def task_description(tid):
    task = _get(f'task/{tid}?fields=id,name,description',2*1024*1024).get('task')
    if (not isinstance(task,dict) or task.get('id')!=int(tid) or
            not isinstance(task.get('name'),str) or not task['name'].strip() or
            not isinstance(task.get('description') or '',str)):
        raise Problem('Planfix не подтвердил данные основной задачи.',502)
    return task


def file_sources(tid,*,bug):
    sources = {}
    path = f'task/{tid}/files' if bug else f'task/{tid}/files?onlyFromDescription=true'
    files = _get(path,1024*1024).get('files')
    if not isinstance(files,list):
        raise ValueError()
    ids = set()
    for f in files:
        if not isinstance(f,dict) or not isinstance(f.get('name'),str):
            continue
        name,key = f['name'],f.get('id')
        if not (IMAGE.search(name) or bug and re.search(r'\.(mp4|webm)$',name,re.I)):
            continue
        if f.get('link') or type(key) is not int or key<=0 or key in ids:
            continue
        ids.add(key)
        sources[f'file/{key}/download'] = name
    return sources


def has_inline_media(html):
    if not isinstance(html,str) or '<' not in html:
        return False
    parser = Description(video=True)
    parser.feed(html)
    parser.close()
    if any(_signed_image(src) for src in parser.references):
        return True
    for _,src in parser.inline:
        header,sep,encoded = src.partition(';base64,')
        if sep and header[5:] in media.FORMATS:
            try:
                if media.identify(base64.b64decode(encoded[:172],validate=True))==header[5:]:
                    return True
            except (ValueError,binascii.Error):
                pass
    return False


def _read(tid,*,bug=False):
    count_limit = 24 if bug else MAX_IMAGES
    limit = 64*1024*1024 if bug else LIMIT
    overflow = ('Вместились не все медиа. Максимум 24 файла, по 32 МиБ, всего до 64 МиБ.'
                if bug else 'Вместились не все изображения. Лимит — 8 файлов и 8 МиБ суммарно.')
    started = time.monotonic()
    task = task_description(tid)
    parser = Description(video=bug)
    parser.feed(task.get('description') or '')
    parser.close()
    text = '\n'.join(' '.join(line.split()) for line in ''.join(parser.parts).splitlines() if line.strip())
    images, warnings, seen = [], [], set()
    remaining = limit

    def add(name,raw):
        nonlocal remaining
        mime = media.identify(raw[:128])
        if not mime or (not bug and not mime.startswith('image/')):
            raise ValueError()
        digest = hashlib.sha256(raw).hexdigest()
        if digest in seen:
            return
        seen.add(digest)
        if len(images)>=count_limit or len(raw)>min(remaining,media.LIMIT):
            raise Problem(overflow,413)
        remaining -= len(raw)
        label = ' '.join(name.split())[:140]
        if not label or re.search(r'://|planfixauth|signature=|base64,|^data:',label,re.I):
            label = ('Видео ' if mime.startswith('video/') else 'Изображение ')+str(len(images)+1)
        images.append((label,mime,digest,raw))

    for name,src in parser.inline:
        try:
            add(name,base64.b64decode(src.split(';base64,',1)[-1],validate=True))
        except (ValueError,binascii.Error,Problem):
            warnings.append('Часть встроенных файлов недоступна или превышает лимит.')
            if not bug:
                break
    # Some inline images are absent from /files?onlyFromDescription=true. The signed
    # URL is used only during this read and never included in the returned document.
    sources = {src:name for src,name in parser.references.items() if _signed_image(src)}
    try:
        sources.update(file_sources(tid,bug=bug))
        if len(set(parser.references))>len(sources):
            warnings.append('В описании есть изображения без доступного файла Planfix.')
    except (ValueError,OSError,http.client.HTTPException,Problem):
        warnings.append('Не удалось получить список медиа Planfix.' if bug else 'Не удалось получить список изображений из описания Planfix.')
    for n,(source,name) in enumerate(sources.items()):
        if n>=(count_limit*2 if bug else count_limit) or len(images)>=count_limit or remaining<=0:
            warnings.append(overflow)
            break
        if time.monotonic()-started>32:
            warnings.append('Не все файлы успели загрузиться.')
            break
        try:
            add(name,_get(source,min(remaining,media.LIMIT),binary=True))
        except Problem as exc:
            warnings.append(overflow if bug and exc.status==413 else str(exc))
            if exc.status==429 or not bug and exc.status==413:
                break
        except (ValueError,OSError,http.client.HTTPException):
            warnings.append('Не удалось загрузить часть медиа Planfix.' if bug else 'Не удалось загрузить часть изображений Planfix.')
    return dict(id=str(tid),title=' '.join(task['name'].split()),description=text,
                images=images,warnings=list(dict.fromkeys(warnings)))


def load(db,rid,tid,uid):
    row = db.execute('SELECT tag,items FROM releases WHERE id=?',(rid,)).fetchone()
    if not row or tid not in json.loads(row['items']):
        raise Problem('Задачи нет в этом релизе.',404)
    if not planfix.enabled():
        raise Problem('Подключение Planfix не настроено.',503)
    if not _slot.acquire(blocking=False):
        raise Problem('Уже загружается контекст. Повторите через несколько секунд.',429)
    try:
        result = _read(tid)
        images = result.pop('images')
        result['images'] = []
        if images:
            manifest = kitmaterials.store(db,uid,rid,tid,row['tag'],images)
            result['images'] = manifest.pop('images')
            result['materials'] = manifest
        return result
    except (ValueError,OSError,http.client.HTTPException,RecursionError):
        raise Problem('Не удалось получить описание из Planfix. Повторите загрузку.',502) from None
    finally:
        _slot.release()
