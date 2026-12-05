"""Principal cash flows remain separate from investment income."""
from datetime import date
from decimal import Decimal


def principal_rows(data,year,row_type,*,quantities=None):
    rows=[];names=dict(data.account_catalog)
    for run in data.statement_sources if quantities is None else ():
        account=names[run['account_id']]
        for item in run['records']['principal']:
            day=date.fromisoformat(item['day'])
            if day.year!=year or day>data.today or item['currency']!='RUB':continue
            identity,asset=next(((key,asset) for key,asset in data.assets.items() if key[0]=='bond' and asset.get('ticker')==item['isin']),((None,None),{}))
            kind='Амортизация' if 'амортиз' in item.get('subtype','').lower() else 'Погашение'
            rows.append(row_type(day,asset.get('name') or item['isin'],kind,account,'principal',Decimal(item['amount']),run['path']+' · '+item['evidence'],'Фактический возврат номинала по брокерскому отчёту. Не является доходом и не входит в расчёт доходности.',run['account_id'],asset_type=identity[0],asset_id=identity[1]))
    for key in data.operations if quantities is None else quantities:
        if key[0]!='bond':continue
        quantity=data.quantity_on(key,data.today) if quantities is None else quantities[key]
        asset=data.assets.get(key[:2],{})
        try:day=date.fromisoformat(str(asset.get('maturity_date'))[:10]);nominal=Decimal(str(asset.get('nominal_rub')))
        except Exception:continue
        if quantity<=0 or day.year!=year or day<=data.today or asset.get('is_archived') or asset.get('amortization') or str(asset.get('currency_type','')).upper()!='RUB' or not nominal.is_finite() or nominal<=0:continue
        rows.append(row_type(day,asset.get('name') or asset.get('ticker') or 'Облигация','Погашение',key[2],'principal',nominal*quantity,'legacy:bonds:'+str(key[1]),'Прогноз возврата номинала: последний локальный номинал × текущий остаток. Предполагается удержание до погашения; оферта, досрочное погашение и кредитные события могут изменить поступление. Условия требуют сверки с брокером. Не входит в доход и доходность.',data.account_ids.get(key[2]),nominal,asset_type=key[0],asset_id=key[1]))
    return tuple(sorted(rows,key=lambda row:row.day))
