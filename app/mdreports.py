"""Validation and rendering for Markdown QA reports."""
import hashlib
import re
from datetime import date

from .storage import Problem
from . import media

LIMIT = 2 * 1024 * 1024
TASK = r'[1-9][0-9]{0,9}'
KEY = r'[A-Za-z0-9_][A-Za-z0-9_.-]{0,79}'
STATUS = {'pass','fail','partial','na','unknown','note','blocked','skip'}
VERDICTS = {'ok':'Принять','fix':'На доработку','other':'Без вердикта'}
PLATFORMS = {'pc':'ПК','mobile':'Мобильный веб','a14':'Android 14','a16':'Android 16'}
PART = re.compile(rf'## (Проверка|Баг|Попутно|Техническое) ({KEY}) · (.+)')
KINDS = {'Проверка':{'Роль','Условия','Шаги','Ожидание','Платформы','Смоук'},
         'issue':{'Описание','Проверка','Приоритет','Важность','Платформы',
                  'Окружение','Шаги','Ожидаемый результат','Фактический результат','Воспроизведение','Медиа'},
         'report':{'Задача','Версия','Дата','Релиз','Вердикт','Вывод','Ветка','Frontend','Backend'}}


def safe(value, length=240):
    return ' '.join(str(value or '').split())[:length]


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
        elif line.startswith('  ') and previous in {'Шаги','Ожидание','Условия','Описание','Вывод',
                                                   'Окружение','Ожидаемый результат','Фактический результат','Воспроизведение','Медиа'}:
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
    require(re.fullmatch(TASK,task),'Укажите номер задачи Planfix.')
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
            require('Описание' in values or 'Фактический результат' in values,f'{key} — укажите описание или фактический результат.')
            devices=[v.strip() for v in values['Платформы'].split(',')] if 'Платформы' in values else []
            require(all(re.fullmatch(KEY,v) for v in devices),f'{key} — нужны коды платформ через запятую.')
            issues.append(dict(id=key,title=name,summary=values.get('Описание') or values['Фактический результат'],
                               criterion=values.get('Проверка'),environment=values.get('Окружение',''),
                               steps=values.get('Шаги',''),expected=values.get('Ожидаемый результат',''),
                               actual=values.get('Фактический результат',''),media=media.parse(values.get('Медиа','')),
                               reproduced=values.get('Воспроизведение',''),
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
    return dict(**data,format='md',sha=hashlib.sha256(raw).hexdigest(),size=len(raw),
                bugs=len(issues)-side-technical,side=side,technical=technical)


def read(path):
    return parse(decode(path.read_bytes()))


def issue_details(data,issue):
    """Read old QA Kit multiline descriptions without rewriting any existing revision."""
    check=next((c for c in data['checks'] if c['id']==issue['criterion']),{})
    platforms=', '.join(PLATFORMS.get(p,p) for p in issue['platforms'])
    env=issue['environment'] or platforms
    if data['branch'] and data['branch'] not in env:
        env+='\nВетка · '+data['branch']
    parts={k:[] for k in ('note','steps','expected','actual','reproduced','retests')}
    section='note'
    variant=''
    labels={'Ожидалось':'expected','Факт':'actual','Проверено':'reproduced','Ретест':'retests'}
    text=issue['summary'] if issue['summary']!=issue['actual'] else ''
    if issue['actual'] and '\nРетест · ' in issue['actual']:
        actual,*retests=issue['actual'].split('\nРетест · ')
        issue={**issue,'actual':actual}
        parts['retests'].extend(retests)
    for line in text.splitlines():
        marker,sep,value=line.partition(' · ')
        if line in ('Веб','Приложение') and '\n1. ' in text:
            variant=line
            continue
        if sep and marker in labels:
            section=labels[marker]
            line=value if section=='retests' or not variant else variant+' · '+value
        elif re.match(r'^\d+[.)]\s+',line):
            section='steps'
            if variant and line.startswith('1. '):
                parts['steps'].append(variant)
        parts[section].append(line)
    view={k:'\n'.join(v) for k,v in parts.items()}
    for key in ('steps','expected','actual','reproduced'):
        if issue[key]:
            view[key]=issue[key]
    view['steps']=view['steps'] or check.get('actions','')
    view['expected']=view['expected'] or check.get('expected','')
    if not view['actual']:
        view['actual']=view.pop('note','')
    return dict(**view,environment=env.strip(),media=issue['media'])


def presentation(text,*,draft=False):
    if draft:
        # Validate with temporary IDs, render the original identity block unchanged.
        from .inbox import document
        data=parse(decode(document(text,'1','v0.0')))
    else:
        data=parse(text)
    chunks=[]
    current=[]
    issue=False
    def flush():
        if current and not issue:
            chunks.append(dict(markdown='\n'.join(current)))
    by_id={i['id']:i for i in data['issues']}
    for line in text.splitlines():
        section=PART.fullmatch(line)
        if section:
            flush()
            current=[]
            issue=section[1]!='Проверка'
            if issue:
                i=by_id[section[2]]
                chunks.append(dict(kind=section[1],code=i['id'],title=i['title'],severity=i['severity'],
                                   priority=i['priority'],criterion=i['criterion'],**issue_details(data,i)))
        if not issue:
            current.append(line)
    flush()
    return chunks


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


def render(path,hidden=()):
    return visible_text(decode(path.read_bytes()),hidden)


def cells(c):
    values=c.get('cells')
    return [(p,v) for p,v in values.items() if isinstance(v,dict)] if isinstance(values,dict) else []
