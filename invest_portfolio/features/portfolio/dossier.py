"""Presentation metrics for the remaining position, using existing source conventions."""
from decimal import Decimal
from features.portfolio.read_model import number


BOND_TYPES = {'Корп': 'Корпоративный', 'Корпоративная': 'Корпоративный',
              'Муниц': 'Муниципальный', 'Муниципальная': 'Муниципальный',
              'Гос': 'Государственный', 'Государственная': 'Государственный'}
COUPON_TYPES = {'Фикс': 'Фиксированный', 'Флоат': 'Плавающий',
                'Перем': 'Переменный', 'Диск': 'Дисконтный'}


def full_type(key, value):
    labels = {'bond_type': BOND_TYPES, 'coupon_type': COUPON_TYPES}
    return labels.get(key, {}).get(value, value)


def position_metrics(row):
    qty=number(row.get('qty'));avg=number(row.get('avg'));price=number(row.get('price'))
    cost=value=delta=percent=None
    # Derivative amounts require contract-specific valuation; never guess a multiplier.
    if row['kind'] in ('bond','stock','fund') and qty is not None and not row.get('mixed'):
        if qty==0 and not row.get('open'):
            cost=value=delta=Decimal(0)
        elif qty>0:
            cost=qty*avg if avg is not None and avg>0 else None
            value=qty*price if price is not None and price>0 else None
            if cost is not None and value is not None:
                delta=value-cost
                if cost>0:percent=delta/cost*100
    return {'avg':avg,'price':price,'cost':cost,'value':value,'delta':delta,'percent':percent}
