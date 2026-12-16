"""Initialize an empty installation using a pre-hashed password from the deploying PC."""
from app.storage import database, init
import re
from pathlib import Path

if __name__=='__main__':
    init()
    digest=Path('work/initial.hash').read_text('ascii').strip()
    if not re.fullmatch('[a-f0-9]{32}:[a-f0-9]{64}',digest):
        raise SystemExit('Invalid hash')
    with database() as db:
        updated=db.execute('UPDATE users SET secret=? WHERE id=1 AND secret IS NULL',(digest,))
        if updated.rowcount!=1:
            raise SystemExit('Owner has already been initialized.')
        print('Owner initialized')
