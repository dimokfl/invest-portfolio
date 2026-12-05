"""Explain current holdings forecast coverage without treating missing income as zero."""
from dataclasses import dataclass
from datetime import date
from decimal import Decimal

@dataclass(frozen=True)
class ForecastCoverage:
    name:str
    account:str
    kind:str
    quantity:Decimal
    included:bool
    method:str
    reason:str
    position_date:date | None


def forecast_coverage(data,account=None,kind=None):
    included={entry[1]:entry for entry in data.forecastable}
    result=[]
    for key in data.operations:
        quantity=data.quantity_on(key,data.today)
        if quantity<=0 or (account is not None and key[2]!=account):continue
        category={'bond':'Купон','stock':'Дивиденд','fund':'Прочее'}.get(key[0],'Прочее')
        if kind is not None and category!=kind:continue
        asset=data.assets.get(key[:2],{});entry=included.get(key)
        method=('Постоянный купон × остаток; дата по истории' if key[0]=='bond' else 'Прошлый дивиденд на бумагу × остаток') if entry else 'Не рассчитан'
        if entry and entry[0]=='published':method='График '+entry[5].get('provider','MOEX')+'; известная сумма или прогноз × количество'
        if entry and entry[0]=='bond' and len(entry)>9 and entry[9] is not None:method='Последний выплаченный купон на бумагу × остаток; дата по ритму'
        reason='Оценка при неизменном составе; будущая выплата не подтверждена' if entry else data.forecast_exclusions.get(key,'Нет подтверждённых условий денежной выплаты')
        unknown=sum(row['key']==key for row in getattr(data,'published_unknown',()))
        if unknown:reason+=f'; дат без рассчитанной суммы: {unknown}'
        snapshot=data.position_snapshots.get(key[2])
        result.append(ForecastCoverage(asset.get('name') or asset.get('ticker') or 'Актив без названия',key[2],category,quantity,entry is not None,method,reason,snapshot[0] if snapshot else None))
    return tuple(sorted(result,key=lambda row:(row.account,row.name)))
