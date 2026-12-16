#!/usr/bin/python3 -I
"""Installed by the operator. Runs outside the release and never imports repository code."""
import fcntl
import json
import os
from pathlib import Path
import pwd
import re
import shutil
import subprocess
import sys
import time
from urllib.parse import urlsplit

ROOT = Path('/opt/qa-hub')
SLOTS = ROOT / 'slots'
UPSTREAM = ROOT / 'deploy' / 'upstream.inc'
REPO = 'https://github.com/EneroPl/qa-hub.git'
DEPLOYER = 'ygpublish'
BRANCH = 'refs/heads/main'
ENV = Path('/etc/ygqa/production.env')
PORT_RE = re.compile(r'(?<=proxy_pass http://127\.0\.0\.1:)818[012](?=;)')


def run(*args, timeout=60, user=None, quiet=False):
    cmd = [str(a) for a in args]
    if user:
        cmd = ['/usr/sbin/runuser', '-u', user, '--', *cmd]
    result = subprocess.run(cmd, check=True, timeout=timeout, cwd='/', stdin=subprocess.DEVNULL,
                            stdout=subprocess.PIPE, stderr=subprocess.DEVNULL if quiet else None,
                            text=True, env={'PATH':'/usr/sbin:/usr/bin:/sbin:/bin',
                                            'LANG':'C.UTF-8', 'GIT_TERMINAL_PROMPT':'0'})
    return result.stdout.strip()


def service(port):
    return 'ygqa.service' if port=='8180' else f'ygqa@{port}.service'


def check_head(revision):
    ref = run('git', 'ls-remote', '--exit-code', REPO, BRANCH, user=DEPLOYER)
    if ref.split()[0] != revision:
        raise RuntimeError('Requested revision is no longer main')


def build(slot, revision):
    # Only the inactive slot can be rebuilt, and the slot parent is owned by root.
    if slot.parent != SLOTS or slot.name not in ('8181','8182') or slot.is_symlink():
        raise RuntimeError('Bad release directory')
    if slot.exists():
        shutil.rmtree(slot)
    slot.mkdir(mode=0o755)
    account = pwd.getpwnam(DEPLOYER)
    src, env = slot/'src', slot/'venv'
    for folder in (src,env):
        folder.mkdir(mode=0o755)
        os.chown(folder,account.pw_uid,account.pw_gid)
    run('git','clone','--quiet','--depth=1','--no-tags','--branch=main',REPO,src,user=DEPLOYER,timeout=100)
    if run('git','-C',src,'rev-parse','HEAD',user=DEPLOYER) != revision:
        raise RuntimeError('main changed during checkout')
    run('/usr/bin/python3','-m','venv',env,user=DEPLOYER)
    run(env/'bin/python','-I','-m','pip','--disable-pip-version-check','install',
        '--no-cache-dir','--only-binary=:all:','-r',src/'requirements.txt',user=DEPLOYER,timeout=150)
    (slot/'version.env').write_text('QA_REVISION='+revision+'\n',encoding='ascii')


def probe(port, host, revision, secure=False):
    opts=['curl','--silent','--noproxy','*','--max-time','3']
    if secure:
        opts.extend(['--resolve',f'{host}:{port}:127.0.0.1'])
        base = f'https://{host}:{port}'
    else:
        opts.extend(['-H','Host: '+host])
        base = f'http://127.0.0.1:{port}'
    for _ in range(20):
        try:
            data = json.loads(run(*opts,'--fail',base+'/healthz',quiet=True))
            denied = run(*opts,'-o','/dev/null','-w','%{http_code}',base+'/api/reports',quiet=True)
            if data.get('revision')==revision and denied=='401':
                return
        except (subprocess.SubprocessError, ValueError, AttributeError):
            pass
        time.sleep(.5)
    raise RuntimeError('Readiness check failed on port '+port)


def set_upstream(config):
    tmp=UPSTREAM.with_suffix('.next')
    tmp.write_text(config)
    os.replace(tmp,UPSTREAM)
    run('nginx','-t','-q')
    run('systemctl','reload','nginx')


def drain(port):
    for _ in range(60):
        if not run('ss','-Htn','state','established',f'sport = :{port}'):
            return
        time.sleep(1)
    raise RuntimeError('Previous requests still active')


def rollout(revision):
    before = UPSTREAM.read_text()
    old, = PORT_RE.findall(before)
    new = '8182' if old=='8181' else '8181'
    settings = dict(line.split('=',1) for line in ENV.read_text().splitlines()
                    if '=' in line and not line.startswith('#'))
    host = urlsplit(settings['QA_ALT_ORIGIN']).hostname
    if not host or not re.fullmatch(r'[A-Za-z0-9.-]+',host):
        raise RuntimeError('Bad public host')
    check_head(revision)
    if old!='8180' and (SLOTS/old/'version.env').read_text().strip()=='QA_REVISION='+revision:
        for port in ('443','9443'):
            probe(port,host,revision,True)
        print('Already serving',revision)
        return
    drain(new)
    run('systemctl','stop',service(new))
    build(SLOTS/new,revision)
    run('/usr/bin/python3','-I','-c',
        'import sqlite3; src=sqlite3.connect("file:/var/lib/ygqa/catalog.sqlite3?mode=ro",uri=True); '
        'dst=sqlite3.connect("/var/lib/ygqa/predeploy.sqlite3"); src.backup(dst); dst.close(); src.close()',
        user='ygqa')
    switched = False
    try:
        run('systemctl','start',service(new))
        probe(new,host,revision)
        check_head(revision)
        run('systemctl','enable',service(new))
        switched = True
        set_upstream(PORT_RE.sub(new,before))
        for port in ('443','9443'):
            probe(port,host,revision,True)
    except BaseException:
        if switched:
            set_upstream(before)
        run('systemctl','disable','--now',service(new))
        raise
    print('Serving',revision,flush=True)
    run('systemctl','disable',service(old))
    time.sleep(2)
    drain(old)
    run('systemctl','stop',service(old))


if __name__=='__main__':
    request = re.fullmatch(r'deploy ([a-f0-9]{40})',sys.stdin.read(64))
    if not request or os.getuid()!=0:
        sys.exit('Only deploy <commit SHA> is accepted')
    os.umask(0o022)
    with open('/run/ygqa-rollout.lock','a') as lock:
        fcntl.flock(lock,fcntl.LOCK_EX)
        rollout(request[1])
