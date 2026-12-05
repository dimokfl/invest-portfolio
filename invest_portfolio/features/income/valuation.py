"""Indicative payout yield on one saved valuation basis, never trading ROI."""
from dataclasses import dataclass
from decimal import Decimal


@dataclass(frozen=True)
class ValuationBasis:
    amount:Decimal
    complete:bool
    notes:tuple
    def percent(self,income):
        return income/self.amount*100 if self.complete and self.amount>0 else None


def valuation_basis(groups,cash,book,notes=()):
    total=Decimal(0);issues=list(notes);complete=True
    for row in groups:
        value=row.get('value')
        missing_fx=False
        for leg in row.get('legs',()):
            if row.get('kind')!='bond':continue
            raw=leg.get('raw',{});currency=str(raw.get('currency_type') or '').upper()
            if not currency:missing_fx=True
            elif currency not in ('RUB','SUR'):
                if book is None or book.convert(Decimal(1),currency) is None:missing_fx=True
                elif not raw.get('_fx_note'):
                    # An explicitly saved RUB owner estimate is already RUB, not a native quote.
                    try:manual=Decimal(str(raw.get('manual_price_rub')))
                    except (ArithmeticError,ValueError):manual=None
                    if str(raw.get('price_source') or '').upper()=='MANUAL' and manual is not None and manual.is_finite() and manual>0 and manual==leg.get('price'):
                        issues.append('В основе сохранённая ручная рублёвая оценка: '+str(raw.get('name') or 'бумага')+'; это не свежая рыночная котировка')
                    else:missing_fx=True
        if missing_fx:
            complete=False;issues.append('Нет подтверждённого валютного пересчёта позиции');continue
        if value is None or row.get('unit')!='RUB' or row.get('kind') in ('option','future'):
            complete=False;issues.append('Нет полной рублёвой оценки позиции');continue
        total+=value
    if cash is None:complete=False;issues.append('Нет сохранённого денежного остатка счёта')
    for row in cash or ():
        try:
            value=Decimal(str(row['closing']));currency=str(row['currency']).upper()
            if not value.is_finite():raise ValueError('Invalid cash')
            if currency not in ('RUB','SUR') and value:
                value=book.convert(value,currency) if book else None
                if value is None:complete=False;issues.append('Нет курса для денежного остатка');continue
            total+=value
        except (KeyError,ValueError,ArithmeticError,TypeError):complete=False;issues.append('Денежный остаток требует сверки')
    return ValuationBasis(total,complete,tuple(dict.fromkeys(issues)))


def profile_valuations(path,sources,book):
    from features.portfolio.read_model import PortfolioReadModel
    model=PortfolioReadModel(path);latest={}
    for source in sources:
        identity=source['account_id'];previous=latest.get(identity)
        if previous is None or source['end']>previous['end']:latest[identity]=source
    result={}
    for identity in (None,*(a['id'] for a in model.accounts)):
        selected=model.accounts if identity is None else [a for a in model.accounts if a['id']==identity]
        rows=model.select(account=identity)
        cash=[];notes=[]
        for account in selected:
            source=latest.get(account['id'])
            if source is None or not source['records'].get('cash'):cash=None;break
            cash.extend(source['records']['cash']);notes.append('Деньги «'+account['name']+'» по отчёту на '+source['end'])
        dates=sorted({str(leg.get('quote_date'))[:10] for row in rows for leg in row['legs'] if leg.get('quote_date')})
        if dates:notes.insert(0,'Сохранённые котировки: '+dates[0]+' — '+dates[-1])
        if book:notes.append('Курс ЦБ: '+book.effective_date.isoformat())
        basis=valuation_basis(rows,cash,book,notes)
        gaps=[g for g in getattr(model,'source_position_gaps',()) if identity is None or g['account_id']==identity]
        gap_notes=tuple('В отчёте несопоставленная позиция: '+g['name']+' · '+g['quantity']+' бумаг на '+g['through'] for g in gaps)
        if model.warnings or gaps:basis=ValuationBasis(basis.amount,False,(*basis.notes,*model.warnings,*gap_notes))
        result[identity]=basis
    return result
