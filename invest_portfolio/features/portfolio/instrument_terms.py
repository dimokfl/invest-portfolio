"""Broker instrument terms and read-only resolution for an open position."""
from datetime import date, datetime
from decimal import Decimal, InvalidOperation

from .bank_view import bank_money, quantity


def parse_day(value):
    try:
        return datetime.fromisoformat(value).date() if isinstance(value, str) else None
    except ValueError:
        return None


def derivative_terms(contract):
    result = {}
    for key in ('name', 'basicAsset', 'ticker'):
        value = contract.get(key)
        if isinstance(value, str) and 0 < len(value) <= 160 and value.isprintable():
            result[key] = value
    expiry = parse_day(contract.get('expirationDate'))
    if expiry and expiry > date(1970, 1, 1):
        result['expiry'] = expiry.isoformat()
    direction = contract.get('direction')
    if direction in ('OPTION_DIRECTION_CALL', 'OPTION_DIRECTION_PUT'):
        result['optionType'] = 'Call' if direction == 'OPTION_DIRECTION_CALL' else 'Put'
    currency, price = bank_money(contract.get('strikePrice'))
    if currency and price is not None and price > 0:
        result['strike'] = {'currency': currency, 'amount': str(price)}
    return result


def coupon_amounts(events, uid, figi=None):
    """Deduplicate exact repeats and omit dates with conflicting source terms."""
    by_day = {}
    for row in events:
        if not isinstance(row, dict) or row.get('instrumentId') not in (None, '', uid, figi):
            continue
        if figi and row.get('figi') not in (None, '', figi):
            continue
        day = parse_day(row.get('couponDate'))
        currency, value = bank_money(row.get('payOneBond'))
        if day:
            known = currency and value is not None and value > 0
            by_day.setdefault(day.isoformat(), set()).add((currency, str(value.normalize()) if known else None))
    return [[day, *(next(iter(values)) if len(values) == 1 else (None, None))]
            for day, values in sorted(by_day.items())]


def coupon_event_terms(events, uid, figi=None):
    """Read published annual rates and amounts from GetBondEvents."""
    by_day = {}
    for row in events:
        if not isinstance(row, dict) or row.get('eventType') != 'EVENT_TYPE_CPN':
            continue
        if row.get('instrumentId') not in (None, '', uid, figi):
            continue
        stamp = parse_day(row.get('payDate'))
        if stamp is None:
            continue
        currency, amount = bank_money(row.get('payOneBond'))
        try:
            rate = quantity(row.get('couponInterestRate'))
        except (ArithmeticError, TypeError, ValueError):
            rate = None
        known_amount = currency and amount is not None and amount.is_finite() and amount > 0
        known_rate = rate is not None and rate.is_finite() and rate > 0
        terms = (currency if known_amount else None, str(amount) if known_amount else None,
                 str(rate) if known_rate else None)
        by_day.setdefault(stamp.isoformat(), set()).add(terms)
    return {stamp: list(next(iter(values))) if len(values) == 1 else [None, None, None]
            for stamp, values in by_day.items()}


def scheduled_coupons(schedule, reference):
    """Fill unpublished amounts only from a current bulletin for the same payment."""
    events = schedule.get('events', ())
    if ((parse_day(reference.get('coupon_terms_checked')) or date.min)
            < (parse_day(schedule.get('fetched')) or date.min)):
        return events
    terms = reference.get('coupon_terms', {})
    return [[day, *terms[day][:2], fix] if value is None and day in terms and terms[day][1] is not None
            else [day, currency, value, fix] for day, currency, value, fix in events]


def next_coupon_details(today, snapshot_schedule, reference):
    """Return the next dated event even when its amount or rate is unpublished."""
    events = snapshot_schedule.get('events', ())
    saved = reference.get('coupon_amounts', ())
    snapshot_at = parse_day(snapshot_schedule.get('fetched'))
    reference_at = parse_day(reference.get('coupon_amounts_checked'))
    # A newer complete bulletin supersedes the older schedule, even for an absent amount.
    if reference_at is not None and (snapshot_at is None or reference_at > snapshot_at):
        events = saved
    latest_calendar = max(snapshot_at or date.min, reference_at or date.min)
    terms_at = parse_day(reference.get('coupon_terms_checked')) or date.min
    published = reference.get('coupon_terms', {})
    if terms_at >= latest_calendar and not any(day >= today.isoformat() for day, *_ in events):
        events = [(day, currency, value) for day, (currency, value, _) in published.items()]
    for event in sorted(events, key=lambda event: event[0]):
        day, currency, value, *_ = event
        stamp = parse_day(day)
        if stamp is None or stamp < today:
            continue
        terms_currency, terms_value, rate = published.get(day, (None, None, None))
        if value is None and terms_at >= latest_calendar:
            currency, value = terms_currency, terms_value
        value = _positive_decimal(value) if currency else None
        rate = _positive_decimal(rate)
        if terms_at < latest_calendar and terms_value is not None and (
                terms_currency != currency or _positive_decimal(terms_value) != value):
            rate = None
        return stamp, currency if value is not None else None, value, rate
    return None


def _positive_decimal(raw):
    try:
        value = Decimal(raw)
    except (InvalidOperation, TypeError, ValueError):
        return None
    return value if value.is_finite() and value > 0 else None


def next_coupon(today, snapshot_schedule, reference):
    """Return only a dated, confirmed cash amount per bond in the original currency."""
    event = next_coupon_details(today, snapshot_schedule, reference)
    return event[:3] if event and event[2] is not None else None
