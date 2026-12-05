"""Read-only market inputs for comparisons of current positions."""
from calendar import monthrange
from datetime import date, timedelta

from .bank_view import quantity
from ._cash40.tinvest_readonly import BrokerReadError


def period_start(today, period):
    months = 1 if period == 'month' else 12
    year, month = divmod(today.year * 12 + today.month - 1 - months, 12)
    month += 1
    return date(year, month, min(today.day, monthrange(year, month)[1]))


def verified_close(rows, cutoff, zone):
    from datetime import datetime

    prices = {}
    for row in rows:
        if row.get('isComplete') is not True:
            continue
        try:
            stamp = datetime.fromisoformat(row['time'])
            day = stamp.astimezone(zone).date()
            close = quantity(row.get('close'))
        except (ArithmeticError, KeyError, TypeError, ValueError):
            continue
        if stamp.tzinfo and 0 <= (cutoff - day).days <= 14 and close is not None and close.is_finite() and close > 0:
            prices.setdefault(day, set()).add(close)
    latest = max(prices, default=None)
    return next(iter(prices[latest])) if latest and len(prices[latest]) == 1 else None


def market_comparisons(reader, uids, cutoff, zone):
    from datetime import datetime, timezone
    from time import monotonic

    result = {}
    prices = reader._read('MarketDataService/GetLastPrices', {'instrumentId': uids, 'lastPriceType': 'LAST_PRICE_EXCHANGE'})
    prices_by_uid = {}
    for row in prices.get('lastPrices', ()):
        try:
            uid = row['instrumentUid']
            stamp = datetime.fromisoformat(row['time'])
            price = quantity(row['price'])
        except (ArithmeticError, KeyError, TypeError, ValueError):
            continue
        if uid in uids and stamp.tzinfo and price is not None and price.is_finite() and price > 0:
            prices_by_uid.setdefault(uid, []).append((stamp, price))
    for uid in uids:
        if monotonic() >= reader._deadline - 1:
            break
        values = prices_by_uid.get(uid, ())
        if len(values) != 1:
            continue
        stamp, current = values[0]
        age = datetime.now(timezone.utc) - stamp
        trade_day = stamp.astimezone(zone).date()
        boundary = cutoff if cutoff is not None else trade_day - timedelta(days=1)
        if trade_day <= boundary or not timedelta(0) <= age <= timedelta(days=14):
            continue
        try:
            response = reader._read('MarketDataService/GetCandles', {
                'instrumentId': uid, 'from': f'{boundary - timedelta(days=14)}T00:00:00Z',
                'to': f'{boundary + timedelta(days=1)}T00:00:00Z',
                'interval': 'CANDLE_INTERVAL_DAY', 'candleSourceType': 'CANDLE_SOURCE_EXCHANGE',
            })
        except BrokerReadError as error:
            if getattr(error, 'status', None) not in (400, 404):
                break
            continue
        prior = verified_close(response.get('candles', ()), boundary, zone)
        if prior is not None:
            result[uid] = (current / prior - 1) * 100
    return result
