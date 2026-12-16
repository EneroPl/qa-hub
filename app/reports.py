"""Read only the bounded metadata in a Yourgood QA export. Never execute HTML."""
import base64
import hashlib
import html
import json
import mmap
import re
from datetime import date

LIMIT = 64 * 1024 * 1024
TASK = r'[A-Za-z0-9_][A-Za-z0-9_.-]{0,63}'
NAME = re.compile(rf'({TASK})-Report-v([1-9]\d{{0,5}})\.html')
REGISTRY = b'<script id="registry" type="application/json">'
# Only reviewed QA-template scripts run in the opaque-origin report frame.
SCRIPTS = {
    'NvHl8Tmll7cg+0LCliFfgJ83dT9XAQJtq5YQaQs02Jg=',
    'qoKUuN9r7n6Is34rmNpAusVCHh7uL6qb8Ud/Cn4GqIU=',
    'C1gYcxkIoop25JLME+e40+F+n4LduWLuNLBnKrQMNSU=',
    'b+X7xx4Ho9lZrUzMKobsG3M3+HzrbHEAICqqG9ebzUQ=',
}
ACTIONS = {
    '10c75f92db77d46a16c6340f5fa404b25c328224ee285ee983d4287fecb3bc67',
    'c0f9eca3d65dba5cb3f33c28fec6fdcdac5769fd1a23dc19c8966a5efadbfc8e',
}


def script_policy(buf, task):
    allowed = set()
    for m in re.finditer(rb'<script>(.{1,30000}?)</script>', buf, re.S):
        src = m[1].replace(b'\r\n', b'\n').replace(b'\r', b'\n')
        digest = base64.b64encode(hashlib.sha256(src).digest()).decode()
        normalized = src.replace(task.encode(), b'@@TASK@@')
        if digest in SCRIPTS or hashlib.sha256(normalized).hexdigest() in ACTIONS:
            allowed.add(digest)
    return sorted(allowed)


def safe(value, length=240):
    return ' '.join(str(value or '').split())[:length]


def extract(path, filename, archive=False):
    match = NAME.fullmatch(filename)
    if not match:
        raise ValueError('Имя файла должно иметь вид 100001-Report-v1.html')
    task, ver = match[1], int(match[2])
    if not 1 <= path.stat().st_size <= LIMIT:
        raise ValueError('Нужен непустой HTML до 64 МиБ.')
    with path.open('rb') as f, mmap.mmap(f.fileno(), 0, access=mmap.ACCESS_READ) as buf:
        info = dict(task=task, version=ver, size=len(buf), sha=hashlib.sha256(buf).hexdigest())
        start = buf.find(REGISTRY)
        if start < 0:
            if not archive:
                raise ValueError('В файле нет реестра QA. Загрузите полный HTML из генератора.')
            return dict(**info, legacy=True, title='Архивный отчёт', scripts=[])
        start += len(REGISTRY)
        end = buf.find(b'</script>', start, start + 8 * 1024 * 1024)
        if end < 0 or buf.find(REGISTRY, start) >= 0:
            raise ValueError('Некорректный реестр QA или объём данных превышает 8 МиБ.')
        try:
            d = json.loads(buf[start:end])
            if (not isinstance(d, dict) or d.get('full') is not True or
                    str(d['task']) != task or type(d['version']) is not int or d['version'] != ver):
                raise ValueError('Номер задачи или версия не совпадают с содержимым.')
            issues, checks = d['issues'], d['checks']
            if not (isinstance(d['title'], str) and d['title'].strip() and
                    isinstance(checks, list) and isinstance(issues, list) and
                    all(isinstance(x, dict) and x.get('id') for x in issues + checks)):
                raise ValueError('Отсутствуют обязательные поля отчёта QA.')
            day = date.fromisoformat(d['date']).isoformat()
            if len({x['id'] for x in issues}) != len(issues):
                raise ValueError('Повтор идентификатора дефекта.')
        except (KeyError, TypeError, AttributeError, RecursionError, json.JSONDecodeError):
            raise ValueError('Повреждены данные отчёта QA.') from None
        head = buf[:min(1024 * 1024, len(buf))].decode('utf-8', 'replace')

        def field(pattern):
            found = re.search(pattern, head, re.S)
            return safe(html.unescape(re.sub('<[^>]+>', '', found[1]))) if found else ''

        decision = field(r'class="summary11">\s*<strong>(.{1,900}?)</strong>') or safe(d.get('decision'))
        verdict = 'fix' if 'доработ' in decision.lower() else 'ok' if re.search(r'\bпринять\b', decision.lower()) else 'other'
        technical = sum(bool(i.get('technical')) for i in issues)
        side = sum(bool(i.get('incidental')) and not i.get('technical') for i in issues)
        return dict(**info, legacy=False, title=safe(d['title']), day=day, branch=safe(d.get('branch')),
                    frontend=safe(d.get('frontend')), backend=safe(d.get('backend')),
                    verdict=verdict, decision=decision, checks=len(checks),
                    bugs=len(issues)-technical-side, side=side, technical=technical,
                    release=field(r'<dt>Релиз</dt><dd>(.{1,500}?)</dd>') or safe(d.get('release')),
                    status=field(r'<dt>Статус</dt><dd>(.{1,300}?)</dd>'),
                    asof=field(r'<span>Planfix на (.{1,16}?)</span>'),
                    scripts=script_policy(buf, task))


def report_csp(hashes):
    allow = ' '.join("'sha256-"+h+"'" for h in hashes) or "'none'"
    return ("sandbox allow-scripts allow-downloads allow-popups allow-modals; default-src 'none'; "
            "img-src data: blob:; media-src data: blob:; style-src 'unsafe-inline'; script-src "
            + allow + "; form-action 'none'; base-uri 'none'; frame-ancestors 'self'")
