"""Validated Markdown for new QA evidence. The historical registry is read only."""
import hashlib
import json
import mmap
import re
from datetime import date

from .reports import REGISTRY, safe
from .storage import Problem

LIMIT = 2 * 1024 * 1024
KEY = r'[A-Za-z0-9_][A-Za-z0-9_.-]{0,79}'
STATUS = {'pass','fail','partial','na','unknown','note','blocked','skip'}
VERDICTS = {'ok':'Принять','fix':'На доработку','other':'Без вердикта'}
PLATFORMS = {'pc':'ПК','mobile':'Мобильный веб','a14':'Android 14','a16':'Android 16'}
PART = re.compile(rf'## (Проверка|Баг|Попутно|Техническое) ({KEY}) · (.+)')
KINDS = {'Проверка':{'Роль','Условия','Шаги','Ожидание','Платформы','Смоук'},
         'issue':{'Описание','Проверка','Приоритет','Важность','Платформы'},
         'report':{'Задача','Версия','Дата','Релиз','Вердикт','Вывод','Ветка','Frontend','Backend'}}


def decode(raw):
    if not 0 < len(raw) <= LIMIT:
        raise Problem('Нужен непустой Markdown до 2 МиБ.',413)
    try:
        text = raw.decode('utf-8-sig').replace('\r\n','\n').replace('\r','\n')
    except UnicodeError:
        raise Problem('Сохраните документ в UTF-8.',422) from None
    if not text.strip() or re.search(r'[\x00-\x08\x0b-\x1f\x7f]',text):
        raise Problem('Пустой документ или недопустимые управляющие символы.',422)
    return text


def require(ok, message):
    if not ok:
        raise Problem(message,422)


def fields(text):
    lines = text.split('\n')
    require(lines[0].startswith('# QA · ') and lines[0][7:].strip(), 'Первая строка должна начинаться с «# QA · Название задачи».')
    title = lines[0][7:].strip()
    require(len(title)<=500,'Слишком длинное название задачи.')
    meta, groups = {}, []
    target, allowed, previous = meta, KINDS['report'], None
    seen = set()
    for number,line in enumerate(lines[1:],2):
        if not line.strip():
            continue
        section = PART.fullmatch(line)
        if section:
            kind, key, name = section.groups()
            require(key not in seen and name.strip(),f'Строка {number}. Повтор ID или пустое название.')
            seen.add(key)
            target, previous = {}, None
            allowed = KINDS.get(kind,KINDS['issue'])
            groups.append((kind,key,name.strip(),target))
        elif line.startswith('  ') and previous in {'Шаги','Ожидание','Условия','Описание','Вывод'}:
            target[previous].append(line.strip())
        else:
            m=re.fullmatch(r'- ([^:]+): (.+)',line)
            require(m and m[1] in allowed and m[1] not in target and m[2].strip(),
                    f'Строка {number}. Проверьте заголовок секции, имя поля или повтор значения.')
            previous=m[1]
            target[previous]=[m[2].strip()]
    for record in [meta]+[g[3] for g in groups]:
        for key,values in record.items():
            record[key]='\n'.join(values)
    return title,meta,groups


def parse(text):
    title,m,groups=fields(text)
    task=m.get('Задача','')
    require(re.fullmatch('[1-9][0-9]{0,9}',task),'Укажите номер задачи Planfix.')
    require(re.fullmatch('[1-9][0-9]{0,5}',m.get('Версия','')),'Версия должна быть целым числом от 1 до 999999.')
    require(re.fullmatch(r'v[0-9]{1,6}(?:\.[0-9]{1,6}){1,3}(?:[-+][\w.-]{1,32})?',m.get('Релиз','')),
            'Укажите тег релиза, например v3.34.0.')
    try:
        day=date.fromisoformat(m['Дата']).isoformat()
        require(day==m['Дата'],'Формат даты ГГГГ-ММ-ДД.')
    except (ValueError,KeyError):
        raise Problem('Укажите дату в формате ГГГГ-ММ-ДД.',422) from None
    require(m.get('Вердикт') in VERDICTS,'Вердикт должен быть ok, fix или other.')
    checks,issues=[],[]
    for kind,key,name,values in groups:
        if kind=='Проверка':
            require(all(k in values for k in ('Шаги','Ожидание','Платформы')),f'{key} — нужны шаги, ожидание и платформы.')
            require(values.get('Смоук','нет') in ('да','нет'),f'{key} — для смоука укажите да или нет.')
            cells={}
            for pair in values['Платформы'].split(','):
                device,_,state=pair.strip().partition('=')
                require(re.fullmatch(KEY,device) and device not in cells and state in STATUS,
                        f'{key} — проверьте платформы и результаты, например pc=pass, mobile=fail.')
                cells[device]=dict(status=state)
            checks.append(dict(id=key,name=name,actions=values['Шаги'],expected=values['Ожидание'],
                               precondition=values.get('Условия',''),role=values.get('Роль',''),
                               smoke=values.get('Смоук')=='да',cells=cells))
        else:
            require('Описание' in values,f'{key} — укажите описание.')
            devices=[v.strip() for v in values['Платформы'].split(',')] if 'Платформы' in values else []
            require(all(re.fullmatch(KEY,v) for v in devices),f'{key} — нужны коды платформ через запятую.')
            issues.append(dict(id=key,title=name,summary=values['Описание'],criterion=values.get('Проверка'),
                               severity=values.get('Важность',''),priority=values.get('Приоритет',''),
                               platforms=devices,technical=kind=='Техническое',incidental=kind=='Попутно'))
    require(checks,'Добавьте хотя бы одну проверку.')
    ids={c['id'] for c in checks}
    require(all(not i['criterion'] or i['criterion'] in ids for i in issues),'Дефект ссылается на неизвестную проверку.')
    return dict(task=task,title=title,version=int(m['Версия']),day=day,release=m['Релиз'],
                verdict=m['Вердикт'],decision=m.get('Вывод',VERDICTS[m['Вердикт']]),
                branch=m.get('Ветка',''),frontend=m.get('Frontend',''),backend=m.get('Backend',''),
                checks=checks,issues=issues,platforms=PLATFORMS)


def extract(raw, expected=None):
    data=parse(decode(raw))
    require(not expected or data['task']==expected,'Номер задачи не совпадает с адресом запроса.')
    issues=data.pop('issues')
    data.pop('platforms')
    side=sum(i['incidental'] for i in issues)
    technical=sum(i['technical'] for i in issues)
    data['checks']=len(data['checks'])
    for field in ('decision','branch','frontend','backend'):
        data[field]=safe(data[field],500)
    return dict(**data,format='md',legacy=False,sha=hashlib.sha256(raw).hexdigest(),size=len(raw),
                bugs=len(issues)-side-technical,side=side,technical=technical)


def registry(path):
    with path.open('rb') as f, mmap.mmap(f.fileno(),0,access=mmap.ACCESS_READ) as buf:
        if buf[:12].removeprefix(b'\xef\xbb\xbf').startswith(b'# QA '):
            return parse(decode(buf[:]))
        start=buf.find(REGISTRY)
        if start>=0:
            start+=len(REGISTRY)
            end=buf.find(b'</script>',start,start+8*1024*1024)
            if end>=0:
                return json.loads(buf[start:end])
    return {'checks':[],'issues':[]}


def visible_text(text,hidden):
    if not hidden:
        return text
    result=[]
    skip=False
    index=0
    for line in text.split('\n'):
        section=PART.fullmatch(line)
        if section:
            if section[1]!='Проверка':
                index+=1
            skip=section[1]=='Баг' and index in hidden
        if not skip:
            result.append(line)
    return '\n'.join(result).rstrip()+'\n'


def render(path, report,hidden=()):
    """Serve the exact Markdown input or a text projection of a historical QA registry."""
    if report.get('format')=='md':
        return visible_text(decode(path.read_bytes()),hidden)
    data=registry(path)
    lines=['# QA · '+report['title'],'',f"- Задача: {report['task']}",f"- Версия: {report['version']}"]
    def add(label,value):
        if value:
            lines.append(f'- {label}: '+str(value).strip().replace('\r','').replace('\n','\n  '))
    for label,field in [('Релиз','release'),('Дата','day'),('Вердикт','verdict'),('Вывод','decision'),
                        ('Ветка','branch'),('Frontend','frontend'),('Backend','backend')]:
        add(label,report.get(field))
    if not data['checks'] and not data['issues']:
        lines.extend(['','> Архив без реестра проверок. Подробности доступны в исходном файле.'])
    for c in data['checks']:
        lines.extend(['',f"## Проверка {c['id']} · {c.get('name') or c['id']}"])
        for label,key in [('Роль','role'),('Условия','precondition'),('Шаги','actions'),('Ожидание','expected')]:
            add(label,c.get(key))
        add('Смоук','да' if c.get('smoke') else 'нет')
        add('Платформы',', '.join(f"{p}={v.get('status','unknown')}" for p,v in cells(c)))
        for p,v in cells(c):
            if v.get('detail'):
                lines.append(f"> {p} · {safe(v['detail'],4000)}")
    for n,i in enumerate(data['issues'],1):
        if n in hidden:
            continue
        kind='Техническое' if i.get('technical') else 'Попутно' if i.get('incidental') else 'Баг'
        lines.extend(['',f"## {kind} {i['id']} · {i.get('title') or i['id']}"])
        for label,k in [('Описание','summary'),('Проверка','criterion'),('Важность','severity'),('Приоритет','priority')]:
            add(label,i.get(k))
        if isinstance(i.get('platforms'),list):
            add('Платформы',', '.join(map(str,i['platforms'])))
    return '\n'.join(lines)+'\n'


def cells(c):
    values=c.get('cells')
    return [(p,v) for p,v in values.items() if isinstance(v,dict)] if isinstance(values,dict) else []
