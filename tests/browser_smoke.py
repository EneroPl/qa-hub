"""Exercise real HTTP sessions against disposable, offline QA Hub data."""
import os
from pathlib import Path
import secrets
import subprocess
import sys
import threading
from wsgiref.simple_server import make_server, WSGIRequestHandler

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
for key in list(os.environ):
    if key.startswith('QA_') and key!='QA_BROWSER':
        del os.environ[key]

from test_markdown import MarkdownTests
from app import quality, server, storage


class Quiet(WSGIRequestHandler):
    def log_message(self,*args):
        pass


def main():
    case=MarkdownTests()
    try:
        case.setUp()
        with storage.database() as db:
            quality.observe(db,800,None,full=True)
        password=secrets.token_urlsafe(24)
        case.c.request('/api/password',dict(password=password))
        for role in ('tester','viewer'):
            case.c.request('/api/users',dict(login=role,name=role,password=password,role=role))
        with make_server('127.0.0.1',0,server.app,handler_class=Quiet) as http:
            server.ORIGIN=f'http://127.0.0.1:{http.server_port}'
            worker=threading.Thread(target=http.serve_forever,daemon=True)
            worker.start()
            try:
                subprocess.run(['node','tests/smoke.cjs'],cwd=ROOT,timeout=90,check=True,
                               env=dict(os.environ,QA_TEST_URL=server.ORIGIN,QA_TEST_PASSWORD=password))
            finally:
                http.shutdown()
                worker.join()
    finally:
        case.doCleanups()


if __name__=='__main__':
    main()
