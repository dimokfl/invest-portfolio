"""Certainty of coupon amounts, including offer and nominal-reset boundaries."""
from datetime import date


def _day(value):
    try:return date.fromisoformat(str(value)[:10])
    except (ValueError,TypeError):return None


def coupon_certainty(asset,payment,nearest_day):
    kind=str(asset.get('coupon_type') or '').strip().casefold()
    if any(word in kind for word in ('фикс','пост')):
        status='announced';note='Фиксированный купон: опубликованная сумма. Выплата не гарантирована, сохраняется риск эмитента.'
    elif any(word in kind for word in ('флоат','плава','перемен')):
        if payment['day']==nearest_day and payment.get('unit') is not None:
            status='announced';note='Плавающий купон: известна сумма только ближайшей выплаты. Следующие купоны могут измениться.'
        else:
            status='estimated';note='Плавающий купон: дальняя выплата является прогнозом. Сумма из источника использована как сценарная оценка; ставка может измениться.'
    else:
        status='estimated';note='Тип купона не подтверждён: сумма показана как оценка до проверки условий выпуска.'
    if payment.get('unit') is None:
        status='estimated';note='Сумма этой выплаты не опубликована: используется явно обозначенный сценарий.'
    payment_day=_day(payment['day'])
    offer_day=_day(asset.get('offer_date'))
    has_offer=bool(asset.get('offer')) or offer_day is not None
    if has_offer and (offer_day is None or payment_day>=offer_day):
        status='estimated'
        note+=' Условия после оферты не подтверждены: сценарий предполагает сохранение бумаги и купона, но купон может измениться, а дальнейшие выплаты могут прекратиться.'
        if offer_day is None:note+=' Дата оферты не установлена.'
    amortization_day=_day(asset.get('amortization_date'))
    if asset.get('amortization') and (amortization_day is None or payment_day>=amortization_day):
        status='estimated'
        note+=' График изменения номинала не подтверждён: расчётная сумма после амортизации может измениться. Сценарий не подтверждает будущий номинал.'
    return status,note
