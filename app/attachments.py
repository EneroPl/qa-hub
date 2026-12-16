"""Browser-only media for one Planfix bug and ZIPs of already readable attachments."""
import http.client
import json
import re
import tempfile
import time
import zipfile
from functools import lru_cache
from wsgiref.util import FileWrapper

from . import kitmaterials, media, planfix, storage, taskcontext
from .storage import Problem

FILES = re.compile(r'/api/attachments/([a-f0-9]{32})/(IMG-[0-9]{2})')
BUG = re.compile(r'/api/board/([1-9]\d{0,9})/([1-9]\d{0,9})/bug-media/([1-9]\d{0,17})')


def require_bug(db,rid,task,bug):
    row = db.execute('SELECT tag,items FROM releases WHERE id=?',(rid,)).fetchone()
    item = json.loads(row['items']).get(task) if row else None
    if item:
        for node in planfix.walk(planfix.task_checks(item) or []):
            if 'status' in node and str(node['id'])==bug and planfix.BUG.match(node['name']):
                return row['tag'],node
    raise Problem('Бага нет в задаче этого релиза.',404)


@lru_cache(maxsize=512)
def _available(bug,inline,modified,period):
    # Cache only a boolean, outside the access check. No image/video downloads here.
    if inline or taskcontext.file_sources(bug,bug=True):
        return True
    if inline is None:  # Older snapshots lack the inline flag.
        return taskcontext.has_inline_media(taskcontext.task_description(bug).get('description'))
    return False


def presence(db,rid,task,bug):
    _,node = require_bug(db,rid,task,bug)
    if not planfix.enabled():
        return dict(bug=bug,available=False)
    try:
        available = _available(bug,node.get('inlineMedia'),node.get('modified'),int(time.monotonic()//300))
        return dict(bug=bug,available=available)
    except (OSError,ValueError,RecursionError,http.client.HTTPException):
        raise Problem('Не удалось проверить вложения Planfix.',502) from None


def load(db,uid,rid,task,bug):
    tag,_ = require_bug(db,rid,task,bug)
    if not planfix.enabled():
        raise Problem('Подключение Planfix не настроено.',503)
    if not taskcontext._slot.acquire(blocking=False):
        raise Problem('Идёт загрузка из Planfix. Повторите через несколько секунд.',429)
    try:
        data = taskcontext._read(bug,bug=True)
        files = []
        if data['images']:
            result = kitmaterials.store(db,uid,rid,task,tag,data['images'],bug=bug)
            for image in result['images']:
                files.append(dict(label=image['name'],mime=image['mime'],size=image['size'],
                                  sha256=image['sha256'],url=f"/api/attachments/{result['ref']}/{image['id']}"))
        return dict(bug=bug,files=files,warnings=data['warnings'])
    except (OSError,ValueError,RecursionError,http.client.HTTPException):
        raise Problem('Не удалось получить медиа из Planfix.',502) from None
    finally:
        taskcontext._slot.release()


def resolve(db,user,url):
    report = re.fullmatch(rf'/api/media/({media.REF})',url)
    if report:
        return media.resolve(db,user,report[1])
    m = FILES.fullmatch(url)
    if not m or user['role'] not in ('tester','admin'):
        raise Problem('Вложение недоступно.',404)
    row = db.execute('''SELECT s.rid,s.task,b.bug,r.items,i.sha256,i.mime,i.size
                        FROM kit_sets s JOIN releases r ON r.id=s.rid AND r.tag=s.tag
                        JOIN kit_images i ON i.ref=s.ref LEFT JOIN bug_media b ON s.ref=b.ref
                        WHERE s.uid=? AND s.ref=? AND i.id=? AND s.expires>?''',
                     (user['id'],m[1],m[2],int(time.time()))).fetchone()
    if not row or row['task'] not in json.loads(row['items']):
        raise Problem('Доступ к материалам истёк. Откройте их заново.',404)
    if row['bug']:
        require_bug(db,row['rid'],row['task'],row['bug'])
    path = storage.DATA/'kit-materials'/row['sha256']
    if not path.is_file() or path.stat().st_size!=row['size']:
        raise Problem('Вложение недоступно. Откройте материалы заново.',404)
    return path,row['mime']


def archive(request,db,user,args):
    urls,prefix = args.get('files'),args.get('prefix')
    if (not isinstance(prefix,str) or not re.fullmatch(r'[a-z0-9-]{1,60}',prefix)
            or not isinstance(urls,list) or not 1<=len(urls)<=64
            or not all(isinstance(x,str) for x in urls) or len(set(urls))!=len(urls)):
        raise Problem('Неверный список вложений.',422)
    files = [resolve(db,user,url) for url in urls]
    if sum(path.stat().st_size for path,_ in files)>256*1024*1024:
        raise Problem('Больше 256 МиБ. Скачайте файлы по отдельности.',413)
    # Media is already compressed. Release the write lock before copying to disk.
    db.commit()
    tmp = tempfile.TemporaryFile(dir=storage.TEMP)
    try:
        with zipfile.ZipFile(tmp,'w',compression=zipfile.ZIP_STORED) as bundle:
            for i,(path,mime) in enumerate(files,1):
                bundle.write(path,f'{prefix}-{i:02}.{media.FORMATS[mime]}')
        size = tmp.tell()
        tmp.seek(0)
        request.headers.extend([('Content-Type','application/zip'),('Content-Length',str(size)),
                                ('Content-Disposition',f'attachment; filename="{prefix}.zip"')])
        request.start('200 OK',request.headers)
        return FileWrapper(tmp,65536)
    except Exception:
        tmp.close()
        raise
