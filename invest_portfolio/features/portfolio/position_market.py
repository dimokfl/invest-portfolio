"""Translate live market quotes into comparable cash values for open holdings."""
from datetime import datetime
from decimal import Decimal

from .bank_view import bank_money, futures_terms, quantity


def cash_quotes(position, quote, reference):
    _, current, previous, closed = quote
    unit, _ = bank_money(position.get('currentPrice'))
    if unit != 'RUB':
        return None
    kind = position.get('instrumentType')
    if kind in ('share', 'etf'):
        factor = Decimal(1)
    elif kind == 'bond' and reference.get('nominal_unit') == unit and reference.get('nominal'):
        factor = Decimal(reference['nominal']) / 100
    else:
        return None
    return current * factor, previous * factor if previous is not None else None, closed


def live_mark(dataset, account, position, quotes):
    uid = position.get('instrumentUid')
    quote = quotes.get(uid)
    if quote is None or position.get('archived'):
        return None
    at, _, _, _ = quote
    as_of = datetime.now(dataset.zone)
    if at.astimezone(dataset.zone).date() != as_of.date():
        return None
    snapshot = dataset.snapshots.get(account, {}).get('fetched_at')
    if snapshot:
        try:
            if at <= datetime.fromisoformat(snapshot):
                return None
        except (TypeError, ValueError):
            return None
    if position.get('instrumentType') == 'futures':
        terms = dataset.snapshots.get(account, {}).get('future_quotes', {}).get(uid, {})
        _, factor = futures_terms(terms)
        if factor is None:
            return None
        _, current, previous, closed = quote
        prices = current * factor, previous * factor if previous is not None else None, closed
    else:
        prices = cash_quotes(position, quote, dataset.security_reference.get(uid, {}))
    if prices is None:
        return None
    count = quantity(position.get('quantity'))
    if not count:
        return None
    price, previous, closed = prices
    return price, previous, closed, at, count
