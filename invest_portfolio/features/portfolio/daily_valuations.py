"""Local observation journal. Quotes, cash flows and full NAV have distinct bases."""
from contextlib import closing
from dataclasses import dataclass, asdict
from datetime import datetime, date, timedelta
from decimal import Decimal
from hashlib import sha256
from pathlib import Path
from zoneinfo import ZoneInfo
import json
import sqlite3

ZERO=Decimal(0)


def stamp(value):
    parsed=datetime.fromisoformat(str(value).replace('Z','+00:00'))
    if parsed.utcoffset() is None:raise ValueError('Timestamp needs timezone')
    return parsed


def money(value):
    if not isinstance(value,dict) or value.get('currency','').upper()!='RUB':raise ValueError('RUB value required')
    units=value.get('units');nano=value.get('nano',0)
    if isinstance(units,bool) or isinstance(nano,bool):raise ValueError('Invalid money')
    if str(int(units))!=str(units) or str(int(nano))!=str(nano):raise ValueError('Invalid money')
    units=int(units);nano=int(nano)
    if abs(nano)>=1_000_000_000 or (units>0 and nano<0) or (units<0 and nano>0):raise ValueError('Invalid money')
    return Decimal(units)+Decimal(nano)/1_000_000_000


def encoded(value):return json.dumps(value,sort_keys=True,ensure_ascii=False,separators=(',',':'))


@dataclass(frozen=True)
class Observation:
    account:int
    basis:str
    day:str
    observed:str
    cutoff:str
    amount:str|None
    complete:bool
    source:str
    quality:str
    coverage_from:str=''
    coverage_to:str=''
    events:tuple=()
    flows_valid:bool=False
    identity:str=''
    zone:str=''


class Journal:
    def __init__(self,path):self.path=Path(path)

    def save(self,observations):
        self.path.parent.mkdir(parents=True,exist_ok=True)
        with closing(sqlite3.connect(self.path,timeout=5)) as conn:
            conn.execute('PRAGMA synchronous=FULL');conn.execute('BEGIN IMMEDIATE')
            try:
                version=conn.execute('PRAGMA user_version').fetchone()[0]
                if version not in (0,1):raise ValueError('Unsupported valuation journal version')
                conn.execute('CREATE TABLE IF NOT EXISTS observations (id TEXT PRIMARY KEY, account INTEGER NOT NULL, basis TEXT NOT NULL, day TEXT NOT NULL, observed TEXT NOT NULL, payload TEXT NOT NULL)')
                conn.execute('CREATE TABLE IF NOT EXISTS daily (account INTEGER NOT NULL, basis TEXT NOT NULL, day TEXT NOT NULL, observation_id TEXT NOT NULL REFERENCES observations(id), PRIMARY KEY(account,basis,day))')
                conn.execute('PRAGMA user_version=1')
                for item in observations:
                    validate(item)
                    payload=encoded(asdict(item));identity=sha256(payload.encode()).hexdigest()
                    conn.execute('INSERT OR IGNORE INTO observations VALUES (?,?,?,?,?,?)',(identity,item.account,item.basis,item.day,item.observed,payload))
                    old=conn.execute('SELECT o.observed,o.id FROM daily d JOIN observations o ON o.id=d.observation_id WHERE d.account=? AND d.basis=? AND d.day=?',(item.account,item.basis,item.day)).fetchone()
                    if old is not None and stamp(item.observed)==stamp(old[0]) and identity!=old[1]:raise ValueError('Conflicting equal-time observations')
                    if old is None or stamp(item.observed)>=stamp(old[0]):
                        conn.execute('INSERT INTO daily VALUES (?,?,?,?) ON CONFLICT(account,basis,day) DO UPDATE SET observation_id=excluded.observation_id',(item.account,item.basis,item.day,identity))
                conn.commit()
            except Exception:conn.rollback();raise

    def rows(self):
        if not self.path.exists():return []
        with closing(sqlite3.connect(self.path.resolve().as_uri()+'?mode=ro',uri=True)) as conn:
            if conn.execute('PRAGMA user_version').fetchone()[0]!=1:raise ValueError('Unsupported valuation journal version')
            result=[Observation(**json.loads(row[0])) for row in conn.execute('SELECT o.payload FROM daily d JOIN observations o ON o.id=d.observation_id ORDER BY d.day,d.account')]
            for item in result:validate(item)
            return result


def validate(item):
    stamp(item.observed);stamp(item.cutoff);date.fromisoformat(item.day)
    if type(item.account) is not int or item.account<1 or item.basis not in ('assets','nav'):raise ValueError('Invalid observation scope')
    if item.amount is not None and not Decimal(item.amount).is_finite():raise ValueError('Invalid valuation')
    if item.basis=='nav':
        if not item.identity or not item.zone or stamp(item.observed).astimezone(ZoneInfo(item.zone)).date().isoformat()!=item.day:raise ValueError('Invalid NAV identity or day')
    ids=set()
    for event in item.events:
        if len(event)!=3 or not isinstance(event[0],str) or event[0] in ids or not Decimal(event[2]).is_finite():raise ValueError('Invalid cash event')
        ids.add(event[0]);stamp(event[1])


def broker_observation(payload,account,remote,zone):
    if payload.get('schema')!=2 or payload.get('account_id')!=remote:raise ValueError('Snapshot binding mismatch')
    portfolio=payload['portfolio']
    if portfolio.get('accountId',remote)!=remote:raise ValueError('Wrong portfolio account')
    amount=money(portfolio['totalAmountPortfolio'])
    observed=stamp(payload['fetched_at']);cutoff=stamp(payload['operations_to'])
    if cutoff>observed or observed-cutoff>timedelta(minutes=5):raise ValueError('Inconsistent refresh interval')
    start=stamp(payload.get('history_from') or payload['operations_from'])
    end=stamp(payload.get('history_to') or payload['operations_to'])
    if start>=end or end<cutoff:raise ValueError('Invalid flow coverage')
    events=[];seen={};valid=True
    for op in payload['operations']:
        identity=op.get('id');body=encoded(op)
        if not isinstance(identity,str) or not identity:valid=False;continue
        if identity in seen:
            if seen[identity]!=body:valid=False
            continue
        seen[identity]=body
        if op.get('brokerAccountId',remote)!=remote:valid=False;continue
        if op.get('state')=='OPERATION_STATE_CANCELED':continue
        kind=op.get('type','')
        if kind not in ('OPERATION_TYPE_INPUT','OPERATION_TYPE_OUTPUT') and not any(word in kind for word in ('TRANSFER','INPUT','OUTPUT')):continue
        try:
            when=stamp(op['date'])
            if not start<=when<end:raise ValueError('Flow outside coverage')
            if kind not in ('OPERATION_TYPE_INPUT','OPERATION_TYPE_OUTPUT') or op.get('state')!='OPERATION_STATE_EXECUTED':raise ValueError('Unconfirmed transfer')
            value=money(op['payment'])
            if (kind.endswith('_INPUT') and value<0) or (kind.endswith('_OUTPUT') and value>0):raise ValueError('Unexpected transfer sign')
            events.append((sha256(identity.encode()).hexdigest(),when.isoformat(),str(value)))
        except (ValueError,TypeError,KeyError,ArithmeticError):valid=False
    return Observation(account,'nav',observed.astimezone(ZoneInfo(zone)).date().isoformat(),observed.isoformat(),cutoff.isoformat(),str(amount),True,
                       'Т-Инвестиции · полная стоимость · '+sha256(encoded(payload).encode()).hexdigest(),
                       'Последний сохранённый срез обновления; не биржевое закрытие',start.isoformat(),end.isoformat(),tuple(sorted(events)),valid,sha256(remote.encode()).hexdigest(),zone)


def collect(context,model,now):
    """Read existing sources only. Never refresh a token or copy it into the journal."""
    from .account_summary import scope_summary
    result=[];issues=[];zone=context.config.timezone
    today=now.astimezone(ZoneInfo(zone)).date().isoformat()
    bindings=context.settings.get('tinvest_account_tokens',{})
    for account in model.accounts:
        identity=int(account['id']);value=scope_summary(model,'all',identity)['value']
        # Local assets are an observed saved-data baseline, never a fresh full NAV.
        dates=sorted({str(leg.get('quote_date')) for row in model.select('all',identity,'current','') for leg in row['legs'] if leg.get('quote_date')})
        source=encoded(dict(amount=str(value['amount']),complete=value['complete'],quotes=dates))
        result.append(Observation(identity,'assets',today,now.isoformat(),now.isoformat(),str(value['amount']) if value['amount'] is not None else None,value['complete'],
                                  'Сохранённые позиции · '+sha256(source.encode()).hexdigest(),
                                  'Без свободных денег и НКД; даты цен: '+(', '.join(dates[:3]) if dates else 'не подтверждены'),zone=zone))
        binding=bindings.get(str(identity),{}) if isinstance(bindings,dict) else {}
        remote=binding.get('account_id') if isinstance(binding,dict) else None
        if not isinstance(remote,str) or not remote:continue
        path=context.config.data_dir/'broker-snapshots'/f'{identity}-{sha256(remote.encode()).hexdigest()}.json'
        try:
            if path.stat().st_size>32*1024*1024:raise ValueError('Oversized snapshot')
            item=broker_observation(json.loads(path.read_text(encoding='utf-8')),identity,remote,zone)
            if stamp(item.observed)>now:raise ValueError('Future source')
            result.append(item)
        except (OSError,ValueError,TypeError,KeyError,ArithmeticError):issues.append('Не удалось подтвердить полную оценку одного из счетов')
    return result,issues


def interval(previous,current):
    raw=None if previous.amount is None or current.amount is None else Decimal(current.amount)-Decimal(previous.amount)
    result=dict(change=raw,flow=None,adjusted=None,reason='')
    if not previous.identity or previous.identity!=current.identity or not previous.zone or previous.zone!=current.zone:
        result.update(change=None,reason='Привязка счёта или часовой пояс изменились; нужна новая база сравнения');return result
    if previous.basis!='nav' or current.basis!='nav' or not previous.complete or not current.complete:
        result['reason']='Нужны две полные оценки с учётом денег';return result
    start=stamp(previous.cutoff);end=stamp(current.cutoff)
    if end<=start or not current.flows_valid or not current.coverage_from or stamp(current.coverage_from)>start or stamp(current.coverage_to)<end:
        result['reason']='Не подтверждено покрытие вводов и выводов';return result
    # A changed earlier cash history must be reconciled instead of silently changing growth.
    old={tuple(e) for e in previous.events if stamp(current.coverage_from)<=stamp(e[1])<start}
    prefix={tuple(e) for e in current.events if stamp(current.coverage_from)<=stamp(e[1])<start}
    if old!=prefix:result['reason']='История переводов изменилась; требуется сверка';return result
    flow=sum((Decimal(e[2]) for e in current.events if start<=stamp(e[1])<end),ZERO)
    result.update(flow=flow,adjusted=raw-flow if raw is not None else None,
                  reason='По подтверждённому покрытию сохранённых вводов и выводов; срезы обновления, не закрытия торгов')
    return result


def timeline(rows,accounts,account=None):
    wanted={int(account)} if account is not None else {int(a['id']) for a in accounts}
    points={}
    for row in rows:
        if row.account in wanted and row.basis=='nav':points.setdefault(row.day,{})[row.account]=row
    days=[(day,items) for day,items in sorted(points.items()) if set(items)==wanted and all(r.complete and r.amount is not None and r.identity and r.zone for r in items.values())
          and len({r.zone for r in items.values()})==1
          and max(stamp(r.observed) for r in items.values())-min(stamp(r.observed) for r in items.values())<=timedelta(minutes=5)]
    records=[];growth=ZERO;broken=False
    for index,(day,items) in enumerate(days):
        nav=sum((Decimal(r.amount) for r in items.values()),ZERO)
        entry=dict(day=day,value=nav,change=None,flow=None,adjusted=None,growth=ZERO if index==0 else None,reason='Первый полный снимок — база сравнения',
                   observed=max(items.values(),key=lambda r:stamp(r.observed)).observed,zone=next(iter(items.values())).zone)
        if index:
            prior_day,prior=days[index-1];results=[interval(prior[a],items[a]) for a in wanted]
            for key in ('change','flow','adjusted'):
                entry[key]=sum((r[key] for r in results),ZERO) if all(r[key] is not None for r in results) else None
            entry['reason']='; '.join(sorted({r['reason'] for r in results}))
            broken=broken or entry['adjusted'] is None
            if not broken:growth+=entry['adjusted'];entry['growth']=growth
            entry['previous_day']=prior_day
        records.append(entry)
    return records
