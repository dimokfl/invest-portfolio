"""Explicit per-unit coupon scenarios. Never divide receipts by current holdings."""
from datetime import date
from decimal import Decimal


def floating(asset):
    return any(word in str(asset.get('coupon_type') or '').lower() for word in ('плава','перемен','флоат','float'))


def last_paid_reference(references,code,today):
    valid=[]
    for row in references:
        try:
            if str(row['code']).upper()!=str(code).upper():continue
            day=date.fromisoformat(row['day']);unit=Decimal(str(row['unit']))
            currency=str(row['currency']).upper()
            if day>today or unit<=0 or not unit.is_finite() or not row['source'] or len(currency)!=3:continue
            valid.append(dict(row,unit=str(unit),currency=currency))
        except (KeyError,ValueError,TypeError,ArithmeticError):continue
    if not valid:return None
    latest=max(row['day'] for row in valid);candidates=[r for r in valid if r['day']==latest]
    if len({(Decimal(r['unit']),r['currency']) for r in candidates})!=1:return None
    return candidates[0]


def after_offer(asset,payment):
    try:
        return bool(asset.get('offer') or asset.get('offer_date')) and date.fromisoformat(payment['day'])>=date.fromisoformat(asset['offer_date'])
    except (KeyError,ValueError,TypeError):return False


def offer_reference(asset,rows,source):
    """Known per-paper amount before the offer, never an aggregate receipt."""
    boundary=asset.get('offer_date');valid=[]
    if not boundary:return None
    for row in rows:
        try:
            day=date.fromisoformat(row['day']);unit=Decimal(str(row['unit']))
            if day>=date.fromisoformat(boundary) or not unit.is_finite() or unit<=0:continue
            valid.append(dict(day=row['day'],unit=str(unit),currency=row['currency'],source=source,source_kind='published'))
        except (KeyError,ValueError,TypeError,ArithmeticError):continue
    return max(valid,key=lambda r:r['day']) if valid else None


def project_coupon(asset,payment,quantity,reference,book):
    currency=str(payment.get('currency') or '').upper()
    currency='RUB' if currency=='SUR' else currency
    value=payment.get('unit');scenario=value is None
    if scenario:
        fixed=any(word in str(asset.get('coupon_type') or '').lower() for word in ('фикс','пост'))
        if reference is None or not (floating(asset) or (fixed and after_offer(asset,payment))):return None
        ref_currency='RUB' if reference['currency']=='SUR' else reference['currency']
        if ref_currency!=currency:return None
        value=reference['unit']
    try:unit=Decimal(str(value))
    except (ValueError,ArithmeticError):return None
    if not unit.is_finite() or unit<=0:return None
    amount=unit*quantity
    note=payment.get('certainty_note','')
    certainty=payment.get('certainty','estimated')
    if scenario:
        certainty='estimated'
        basis='последней известной сумме купона до оферты' if reference.get('source_kind')=='published' else 'последнему выплаченному купону'
        note+=f" Оценка по {basis} {reference['unit']} {currency} на бумагу от {reference['day']} × расчётное количество. Источник: {reference['source']}. Купон может измениться."
    if currency!='RUB':
        if book is None:return None
        converted=book.convert(amount,currency)
        if converted is None:return None
        rate=book.rates.get(currency)
        note+=f' Исходная сумма {amount} {currency}; курс ЦБ {rate} ₽ за единицу на {book.effective_date.isoformat()}. Рублёвая сумма оценочная: будущий курс неизвестен.'
        amount=converted;certainty='estimated'
    return dict(amount=amount,unit=unit,certainty=certainty,note=note)
