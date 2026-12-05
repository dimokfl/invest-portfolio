"""Read-only projection of versioned broker facts over unmodified legacy records."""
from collections import defaultdict
from datetime import date
from decimal import Decimal
import json


def read_sources(conn):
    if not conn.execute("SELECT 1 FROM sqlite_master WHERE name='broker_statement_runs'").fetchone():return []
    result=[]
    for row in conn.execute('SELECT * FROM broker_statement_runs WHERE active=1 ORDER BY end'):
        run=dict(row);run['records']=defaultdict(list)
        for category,payload in conn.execute('SELECT category,payload FROM broker_statement_records WHERE run_id=?',(run['id'],)):
            run['records'][category].append(json.loads(payload))
        result.append(run)
    return result


def apply_sources(data,row_type,*,update_positions=True):
    names=dict(data.account_catalog)
    # Exact instrument codes only. Duplicate legacy identities remain unresolved.
    codes=defaultdict(set)
    for key,asset in data.assets.items():
        if asset.get('ticker'):codes[str(asset['ticker']).strip().upper()].add(key)
        if asset.get('_verified_isin'):codes[str(asset['_verified_isin']).upper()].add(key)
    def choose(candidates,account):
        if len(candidates)==1:return next(iter(candidates))
        scoped={key for key in candidates if (*key,account) in data.operations}
        return next(iter(scoped)) if len(scoped)==1 else None
    covered=[];facts=[]
    for run in data.statement_sources:
        account=names[run['account_id']];start=date.fromisoformat(run['start']);end=date.fromisoformat(run['end'])
        covered.append((account,start,end));identities={};quantities=defaultdict(Decimal)
        for position in run['records']['position']:
            candidates=set().union(*(codes.get(str(code).upper(),set()) for code in [position['isin'],position['code'],*position.get('codes',())]))
            key=choose(candidates,account)
            if key is None:
                kind='bond' if 'обл' in position.get('security_type','').lower() else 'stock' if 'акц' in position.get('security_type','').lower() else 'fund'
                key=(kind,'broker:'+position['isin'])
                data.assets.setdefault(key,{'name':position['name'],'ticker':position['code']})
                if update_positions and Decimal(position['quantity'])>0:data.issues['Активы отчёта без подтверждённых условий будущих выплат']+=1
            identities[position['isin']]=key
            full=(*key,account);quantities[full]+=Decimal(position['quantity'])
            if isinstance(key[1],str) and key[1].startswith('broker:') and Decimal(position['quantity'])>0 and hasattr(data,'unmatched_positions'):
                data.unmatched_positions.append(dict(name=position['name'],kind=kind,isin=position['isin'],quantity=position['quantity'],account_id=run['account_id'],through=run['end']))
            if update_positions:data.operations.setdefault(full,[])
        if update_positions:data.position_snapshots[account]=(end,dict(quantities))
        for item in run['records']['income']:
            try:
                day=date.fromisoformat(item['day']);gross=Decimal(str(item['gross']));unit=Decimal(str(item['unit']));quantity=Decimal(str(item['quantity']))
                if item.get('kind') not in ('coupon','dividend') or any(not value.is_finite() or value<=0 for value in (gross,unit,quantity)) or abs(gross-unit*quantity)>Decimal('.01'):raise ValueError('Invalid receipt facts')
            except (KeyError,ValueError,TypeError,ArithmeticError):
                if hasattr(data,'receipt_problem_kinds'):data.receipt_problem_kinds.update(('bond','stock','fund'))
                data.issues['Некорректные суммы фактических выплат требуют сверки']+=1;continue
            if day>data.today:continue
            if item['currency']!='RUB':
                if hasattr(data,'receipt_problem_kinds'):data.receipt_problem_kinds.add('bond' if item['kind']=='coupon' else 'stock')
                data.issues['Валютные выплаты отчёта: нужен курс для рублёвого представления']+=1;continue
            key=identities.get(item['isin'])
            if key is None:
                candidates=set().union(*(codes.get(str(code).upper(),set()) for code in [item['isin'],*item.get('codes',())]))
                key=choose(candidates,account)
                if key is None:key=('bond' if item['kind']=='coupon' else 'stock','broker:'+item['isin'])
            asset=data.assets.get(key,{})
            facts.append((key,row_type(day,asset.get('name') or item['name'],'Купон' if item['kind']=='coupon' else 'Дивиденд',account,'received',Decimal(item['gross']),
                run['path']+' · '+item['evidence'],
                'Фактическое зачисление по брокерскому отчёту. До налога. Количество: '+item['quantity']+'; выплата на бумагу: '+item['unit']+' '+item['currency']+'. Дата реестра: '+(item['record_date'] or 'не указана')+'. Налог учитывается отдельными операциями, ставка автоматически не вычитается.',run['account_id'],Decimal(item['unit']),asset_type=key[0],asset_id=key[1],payment_id='broker:'+str(run['account_id'])+':'+run['file_hash']+':'+str(item.get('key',item['evidence'])))))
    legacy=[]
    for item in data.history:
        if any(start<=item.day<=end and (item.account==account or item.account_id is None) for account,start,end in covered):
            data.issues['Старые записи внутри покрытия отчётов исключены из представления для сверки']+=1
        else:legacy.append(item)
    data.history=sorted(legacy+[item for _,item in facts],key=lambda r:r.day)
    # Rebuild indexes without matching instrument display names.
    for mapping in (data.history_by_asset,data.history_by_instrument):
        for key in list(mapping):mapping[key]=[r for r in mapping[key] if r in legacy]
    for key,item in facts:
        data.history_by_asset[(*key,item.account)].append(item);data.history_by_instrument[key].append(item)
    for mapping in (data.history_by_asset,data.history_by_instrument):
        for rows in mapping.values():rows.sort(key=lambda r:r.day)
