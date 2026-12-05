"""Read-only account/class statistics. Asset values are not full account NAV."""
from dataclasses import dataclass
from contextlib import closing
from datetime import date
from decimal import Decimal,ROUND_HALF_UP
from pathlib import Path
import sqlite3
from .compact import number, scoped_payments, summarize_results
from .dossier import position_metrics

ZERO=Decimal(0)


def account_income(model, account, trade, asset_class='all'):
    """Realized trades plus received coupons and dividends, before tax."""
    kinds = {
        'купон': 'coupons', 'купоны': 'coupons', 'coupon': 'coupons',
        'дивиденд': 'dividends', 'дивиденды': 'dividends',
        'дивидент': 'dividends', 'dividend': 'dividends',
    }
    actual = model.receipt_total(asset_class, account)
    if actual is not None:
        rows = [row for row in model.receipt_rows
                if (account is None or row['account_id'] == account)
                and (asset_class == 'all' or row['asset_type'] == asset_class)]
        complete = actual['complete'] and not actual['pending'] and not actual['gaps']
    else:
        rows = []
        complete = False
        for position in model.select(asset_class, account, 'all', ''):
            payments, _ = scoped_payments(position, model.accounts)
            rows.extend(payments)
    received = {'coupons': [], 'dividends': []}
    for row in rows:
        kind = kinds.get(str(row.get('payment_type', '')).strip().casefold())
        if kind:
            amount = number(row.get('amount'))
            if amount is None:
                complete = False
            else:
                received[kind].append(amount)
    coupons, dividends = (sum(received[key], ZERO) if received[key] or complete else None
                          for key in ('coupons', 'dividends'))
    known = [value for value in (coupons, dividends) if value is not None]
    paid = sum(known, ZERO) if known else None
    trade_amount = trade['amount']
    result = trade_amount + paid if trade_amount is not None and paid is not None else None
    return dict(coupons=coupons, dividends=dividends, paid=paid, result=result,
                complete=complete, result_complete=trade['complete'] and complete)

@dataclass(frozen=True)
class CashLedger:
    rows:tuple
    available:bool
    def total(self,account):
        rows=[r for r in self.rows if account is None or r['account_id']==account]
        unassigned=any(r['account_id'] is None for r in self.rows)
        complete=self.available and bool(rows) and not unassigned and all(r['valid'] for r in rows)
        incoming=sum((r['amount'] for r in rows if r['valid'] and r['kind']=='Ввод'),ZERO)
        outgoing=sum((r['amount'] for r in rows if r['valid'] and r['kind']=='Вывод'),ZERO)
        return dict(incoming=incoming,outgoing=outgoing,net=incoming-outgoing if complete else None,complete=complete,count=len(rows))

def cash_ledger(path,today,accounts):
    names={a['name'].casefold():a['id'] for a in accounts};aliases={'осн':'Основной','акции':'Акционный'}
    rows=[]
    with closing(sqlite3.connect(Path(path).resolve().as_uri()+'?mode=ro',uri=True)) as conn:
        conn.row_factory=sqlite3.Row;conn.execute('PRAGMA query_only=ON')
        if not conn.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='cash_operations'").fetchone():return CashLedger((),False)
        for raw in conn.execute('SELECT * FROM cash_operations ORDER BY operation_date,id'):
            raw=dict(raw);day=str(raw['operation_date'])[:10]
            try:parsed=date.fromisoformat(day)
            except ValueError:parsed=None
            if parsed and parsed>today:continue
            account_name=str(raw.get('account') or '').strip();identity=names.get(aliases.get(account_name.casefold(),account_name).casefold())
            value=number(raw.get('amount'));kind=raw.get('operation_type')
            valid=identity is not None and parsed is not None and value is not None and value>=ZERO and kind in ('Ввод','Вывод')
            # Legacy REAL artifacts are normalized only in the view, never written back.
            amount=value.quantize(Decimal('.01'),rounding=ROUND_HALF_UP) if value is not None else None
            rows.append(dict(id=raw['id'],day=day,account=account_name,account_id=identity,kind=kind,amount=amount,valid=valid,
                             source='Старый учёт · cash_operations:'+str(raw['id'])+' · валюта RUB по форме старого приложения; не сверено с брокером'))
    return CashLedger(tuple(rows),True)

def metric(amount,complete=True,note=''):
    return dict(amount=amount,complete=complete,note=note)

def scope_summary(model,kind,account,flows=None):
    rows=[r for r in model.select(kind,account,'all','') if r['history'] or r['open']]
    current=[r for r in rows if r['open']]
    gaps=[g for g in getattr(model,'source_position_gaps',()) if (account is None or g['account_id']==account) and (kind=='all' or g['kind']==kind)]
    result={}
    for field in ('cost','value'):
        values=[position_metrics(r)[field] if r.get('unit')=='RUB' else None for r in current]
        complete=all(v is not None for v in values) and not gaps
        known=[v for v in values if v is not None]
        result[field]=metric(sum(known,ZERO) if known or not current else None,complete,
            'Стоимость только текущих активов, без свободных денег и НКД. '+('Есть позиции без полной рублёвой оценки.' if not complete else 'По сохранённым ценам.'))
    cost,value=result['cost'],result['value'];paired=cost['complete'] and value['complete'] and cost['amount'] is not None and value['amount'] is not None
    change=value['amount']-cost['amount'] if paired else None
    result['delta']=metric(change,paired,'Текущая стоимость минус стоимость покупки того же остатка. Без выплат, НКД, комиссий и налогов.')
    result['percent']=metric(change/cost['amount']*100 if paired and cost['amount']>0 else None,paired and cost['amount']>0,'Изменение стоимости остатка, не полная инвестиционная доходность.')
    totals=summarize_results(rows,model.accounts)
    for target,source in [('trade','trade'),('total','before_tax'),('paid','paid')]:
        t=totals[source];result[target]=metric(t['amount'],t['complete'],'За всю историю, до налога. '+ '; '.join(item['name']+': '+', '.join(item['reasons']) for item in t['details']))
    actual=model.receipt_total(kind,account)
    result['receipts']=metric(actual.get('count') if actual else None, bool(actual and actual['complete']),'Число записей полученных купонов и дивидендов по общей истории выплат.')
    if actual:
        result['paid']=metric(actual['amount'],actual['complete'],'Полученные купоны и дивиденды: тот же слой фактов, что в календаре. До налога.')
        if actual['pending'] or actual['gaps']:
            for key in ('trade','total'):result[key]['complete']=False;result[key]['note']+=' Есть несопоставленные данные.'
    result['positions']=metric(sum(1 for r in rows if r['open']),not gaps,'Количество уникальных инструментов с ненулевым остатком, а не количество единиц.')
    result['archive']=metric(sum(1 for r in rows if not r['open'] and r['history']),True,'Бумаги с историей операций и нулевым остатком на всех выбранных счетах.')
    if flows is not None:
        cash=flows.total(account);baseline=cash['net']
        result['net']=metric(baseline,cash['complete'],'Вводы минус выводы по старому учёту. Это не свободные деньги. Внутренние переводы отдельно не размечены; требуется сверка с брокером.')
        for key,valuation in [('growth_cost',cost),('growth_value',value)]:
            valid=baseline is not None and valuation['complete'] and valuation['amount'] is not None
            result[key]=metric(valuation['amount']-baseline if valid else None,valid,
                'Стоимость текущих активов минус вводы плюс выводы по старому учёту. Без свободных денег, не полный финансовый результат счёта.')
            result[key]['percent']=(valuation['amount']-baseline)/baseline*100 if valid and baseline>0 else None
    return result
