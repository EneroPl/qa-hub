"""Read-only, session-bound WebSocket for personal taskbook updates."""
import asyncio
import errno
import json
import threading
import time
from http import HTTPStatus
from http.cookies import CookieError, SimpleCookie
from urllib.parse import urlsplit

from . import server, storage, taskbook

def session(db,key):
    return db.execute('''SELECT uid,expires FROM sessions JOIN users ON users.id=uid
                         WHERE key=? AND active=1 AND role IN ('tester','admin') AND expires>?''',(key,time.time())).fetchone()


def state(db,uid):
    # Never send names or employee IDs over the socket. The authenticated UI
    # requests task details only after its own membership or snapshot changed.
    keys=[]
    versions={}
    for rid,tid,seq,error in db.execute('''SELECT s.rid,s.task,m.seq,r.error FROM active_subscriptions s
              JOIN releases r ON r.id=s.rid LEFT JOIN monitoring m ON m.rid=s.rid
              WHERE s.uid=? ORDER BY s.rid,s.task''',(uid,)):
        keys.append(f'{rid}/{tid}')
        versions[rid]=[seq,bool(error)]
    return dict(keys=keys,versions=versions,unread=taskbook.unread(db,uid))


def authenticate(ws,request):
    if request.path!='/api/taskbook/ws':
        return ws.respond(HTTPStatus.NOT_FOUND,'Not found')
    try:
        origin=request.headers.get('Origin')
        host=request.headers.get('Host')
        if origin not in filter(None,(server.ORIGIN,server.ALT_ORIGIN)) or host!=(
                urlsplit(origin).netloc if server.EXTERNAL else f'127.0.0.1:{server.LIVE_PORT}'):
            return ws.respond(HTTPStatus.FORBIDDEN,'Invalid origin')
        cookie=SimpleCookie(request.headers.get('Cookie',''))
        key=server.uid_key(cookie[server.AUTH_COOKIE].value)
    except (CookieError,KeyError):
        return ws.respond(HTTPStatus.UNAUTHORIZED,'Login required')
    with storage.database() as db:
        if not session(db,key):
            return ws.respond(HTTPStatus.UNAUTHORIZED,'Login required')
    ws.session_key=key


# Planfix writes on a worker thread. Notify the local event loop only after commit.
_listeners=set()
_guard=threading.Lock()
FALLBACK_SECONDS=2


def release_committed():
    with _guard:
        for loop,event in _listeners:
            loop.call_soon_threadsafe(event.set)


async def push(ws):
    from websockets.exceptions import ConnectionClosed
    try:
        await stream(ws)
    except ConnectionClosed:
        pass


async def stream(ws):
    previous=version=None
    expires=0
    changed=asyncio.Event()
    listener=(asyncio.get_running_loop(),changed)
    with _guard:
        _listeners.add(listener)
    incoming=asyncio.create_task(ws.recv())
    wake=asyncio.create_task(changed.wait())
    try:
        with storage.database() as db:
            while True:
                current=db.execute('PRAGMA data_version').fetchone()[0]
                if version!=current or time.time()>=expires:
                    version=current
                    db.execute('BEGIN')
                    row=session(db,ws.session_key)
                    if not row:
                        db.rollback()
                        await ws.close(4001,'Session expired')
                        return
                    expires=row['expires']
                    snapshot=state(db,row['uid'])
                    db.commit()
                    if previous!=snapshot:
                        before=set(previous['keys']) if previous else set(snapshot['keys'])
                        after=set(snapshot['keys'])
                        await ws.send(json.dumps(dict(snapshot,uid=row['uid'],added=sorted(after-before),
                                                       removed=sorted(before-after))))
                        previous=snapshot
                # A timeout also covers manual subscriptions, sign-outs and other deploy slots.
                done,_=await asyncio.wait((incoming,wake),timeout=FALLBACK_SECONDS,
                                          return_when=asyncio.FIRST_COMPLETED)
                if incoming in done:
                    incoming.result()
                    await ws.close(1008,'Read only')
                    return
                if wake in done:
                    changed.clear()
                    wake=asyncio.create_task(changed.wait())
    finally:
        with _guard:
            _listeners.discard(listener)
        for job in (incoming,wake):
            job.cancel()
        await asyncio.gather(incoming,wake,return_exceptions=True)


async def run():
    from websockets.asyncio.server import serve
    while True:
        try:
            async with serve(push,'127.0.0.1',server.LIVE_PORT,process_request=authenticate,
                             compression=None,max_size=512,max_queue=2,server_header=None,
                             open_timeout=5,close_timeout=3) as listener:
                await listener.serve_forever()
        except OSError as exc:
            # The retiring slot serves the same database until nginx switches.
            if exc.errno not in (errno.EADDRINUSE,10048):
                raise
            await asyncio.sleep(2)


def start():
    threading.Thread(target=lambda:asyncio.run(run()),daemon=True,name='taskbook-live').start()
