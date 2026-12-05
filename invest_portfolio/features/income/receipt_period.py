"""Ruble projection of cash receipts, preserving the native payment journal."""
from collections import defaultdict
from calendar import monthrange
from datetime import date, timedelta
from decimal import Decimal


def twelve_months(year, month):
    return [((year * 12 + month - 1 + step) // 12, (month - 1 + step) % 12 + 1)
            for step in range(12)]


def receipt_amounts(rows, today, rate_on):
    values = []
    for row in rows:
        value = row.amount
        if value is not None and row.currency != 'RUB':
            rate = rate_on(row.currency, row.day if row.status == 'received' else today)
            value = value * rate if rate is not None else None
        values.append(value)
    return values


def monthly_totals(rows, values):
    totals = defaultdict(Decimal)
    for row, value in zip(rows, values, strict=True):
        if value is not None:
            totals[row.day.year, row.day.month] += value
    return dict(totals)


def estimate_dividends(bank, account, today, months, timeline):
    """Shift prior issuer cash dividends one year and scale by current long positions."""
    from features.income.snapshot_data import SnapshotRow
    from features.portfolio.bank_view import quantity

    official = defaultdict(list)
    for row in timeline:
        if row.kind == 'Дивиденд' and row.status in ('received', 'waiting', 'announced'):
            official[row.account_id, row.bank_instrument].append(row.day)
    positions = getattr(bank, 'position_records', None)
    if positions is None:
        return []
    reference = getattr(bank, 'security_reference', {})
    equities = {}
    counts = defaultdict(Decimal)
    for connection, position in positions(account, 'share'):
        count = quantity(position.get('quantity'))
        uid = position.get('instrumentUid')
        if uid and count is not None and count.is_finite():
            key = connection['id'], uid
            counts[key] += count
            equities[key] = (connection, position)
    results = []
    for (account_id, uid), count in counts.items():
        if count <= 0:
            continue
        connection, position = equities[account_id, uid]
        info = reference.get(uid, {})
        for raw in info.get('dividend_amounts', ()):
            try:
                stamp, currency, value = raw
                day = date.fromisoformat(stamp)
                value = Decimal(value)
            except (ArithmeticError, TypeError, ValueError):
                continue
            if not today - timedelta(days=366) <= day <= today or not value.is_finite() or value <= 0:
                continue
            year = day.year + 1
            expected = date(year, day.month, min(day.day, monthrange(year, day.month)[1]))
            if (expected <= today or (expected.year, expected.month) not in months
                    or any(abs((expected - other).days) <= 35 for other in official[account_id, uid])):
                continue
            name = info.get('name') or info.get('ticker') or position.get('ticker') or position.get('figi') or 'Акция'
            results.append(SnapshotRow(
                expected, name, 'Дивиденд', connection['name'], 'dividend_forecast', value * count,
                'История дивидендов Т-Банка',
                f'Выплата на акцию от {day:%d.%m.%Y} × текущий остаток ({count:g}). Дата и сумма ориентировочные.',
                account_id, value, currency=currency, bank_instrument=uid))
    return results
