"""One-off owner operation for the two inventoried imports. Never runs on startup."""
import json
import re

from . import storage
from .storage import Problem


def retire(db,args):
    if not db.in_transaction:
        raise RuntimeError('A locked transaction is required')
    rows=db.execute('SELECT id,sha,payload FROM reports ORDER BY id').fetchall()
    ids=[r['id'] for r in rows]
    documents=[json.loads(r['payload']) for r in rows]
    total=sum(item['size'] for item in documents)
    if ((len(rows),total) not in ((15,179138742),(14,173575106))
            or ids!=list(range(1,len(rows)+1)) or any(r.get('format') for r in documents)
            or args.get('ids')!=ids or args.get('bytes')!=total):
        raise Problem('Состав импорта изменился.',409)
    for table in ('pending','report_inbox','inbox_receipts','regression_docs'):
        if db.execute(f'SELECT 1 FROM {table} LIMIT 1').fetchone():
            raise Problem('Появились дополнительные документы.',409)
    files=[]
    for row,item in zip(rows,documents):
        if not re.fullmatch('[a-f0-9]{64}',row['sha']):
            raise Problem('Неизвестный идентификатор.',409)
        path=storage.FILES/(row['sha']+'.html')
        if path.is_symlink() or not path.is_file() or path.stat().st_size!=item['size']:
            raise Problem('Проверьте файлы импорта.',409)
        files.append(path)
    if set(storage.FILES.iterdir())!=set(files) or storage.FILES.is_symlink():
        raise Problem('Есть дополнительные файлы.',409)
    auxiliaries=[storage.DATA/name for name in ('cases.json','release-map.json')]
    if any(p.is_symlink() or (p.exists() and not p.is_file()) for p in auxiliaries):
        raise Problem('Проверьте файлы сценариев.',409)
    result=dict(revisions=len(rows),bytes=total,files=len(files),
                releases=db.execute('SELECT count(*) FROM releases').fetchone()[0])
    if args.get('confirmed') is not True:
        return dict(result,deleted=False)
    db.execute('PRAGMA secure_delete=ON')
    db.execute('DELETE FROM dismissed_issues')
    db.executemany('DELETE FROM reports WHERE id=?',[(i,) for i in ids])
    if db.execute('PRAGMA foreign_key_check').fetchone():
        raise Problem('Ошибка проверки связей.',409)
    db.commit()
    for path in files+auxiliaries:
        path.unlink(missing_ok=True)
    return dict(result,deleted=True,remaining=db.execute('SELECT count(*) FROM reports').fetchone()[0],
                filesLeft=len(list(storage.FILES.iterdir())),indexesLeft=sum(p.exists() for p in auxiliaries))
