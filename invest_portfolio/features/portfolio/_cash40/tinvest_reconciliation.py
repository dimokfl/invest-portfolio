"""Reconcile staging snapshots without writing accounting operations."""
from collections import Counter
from datetime import date, datetime
from decimal import Decimal
import json
from .tinvest_price import is_unverified_metric_value, has_unverified_metric, metric_issue
from .tinvest_identity import is_identity_unverified
from zoneinfo import ZoneInfo


def timestamp(value):
    result = datetime.fromisoformat(value)
    if result.utcoffset() is None:
        raise ValueError('Broker timestamp has no timezone')
    return result


def operation_signature(operation):
    # Only child ordering is immaterial. A sorted list keeps multiplicity;
    # children have no operation IDs and never become independent cash flows.
    content = dict(operation)
    children = content.get('childOperations')
    if children is None or children == []:
        content.pop('childOperations', None)
    elif isinstance(children, list):
        content['childOperations'] = sorted(
            json.dumps(child, sort_keys=True, ensure_ascii=True, allow_nan=False)
            for child in children
        )
    return json.dumps(content, sort_keys=True, ensure_ascii=True, allow_nan=False)


def operation_content(operation):
    # The broker can reissue operation and parent IDs. Compare the other fields.
    return operation_signature({key: value for key, value in operation.items()
                                if key not in ('id', 'cursor', 'parentOperationId')})


def merge_operations(previous, incoming, start, end, *, verify_contents=False):
    start, end = timestamp(start), timestamp(end)
    if end <= start:
        raise ValueError('Invalid refresh interval')
    # Broker operation IDs can change. Replace the fully fetched window rather
    # than accumulating IDs from successive responses in that interval.
    retained = {}
    previous_window = []
    for operation in previous:
        try:
            inside = start <= timestamp(operation['date']) < end
        except (KeyError, TypeError, ValueError):
            inside = False
        if inside:
            previous_window.append(operation)
        else:
            retained[operation['id']] = operation
    incoming = tuple(incoming)
    incoming_in_window = {}
    for operation in incoming:
        try:
            if start <= timestamp(operation['date']) < end:
                incoming_in_window[operation['id']] = operation
        except (KeyError, TypeError, ValueError):
            continue
    if len(incoming_in_window) < len(previous_window):
        raise ValueError('Replacement operation window shrank; reconciliation required')
    if verify_contents:
        # A removed or changed operation needs review even if a new one
        # makes the replacement page equally large.
        old_contents = Counter(map(operation_content, previous_window))
        new_contents = Counter(map(operation_content, incoming_in_window.values()))
        if old_contents - new_contents:
            raise ValueError('Replacement changes previously verified operations')
    for operation in incoming:
        retained[operation['id']] = operation
    return list(retained.values())


def operation_key(operation, day):
    kind = {
        'OPERATION_TYPE_COUPON': 'coupon',
        'OPERATION_TYPE_DIVIDEND': 'dividend',
    }.get(operation.get('type'))
    code = str(operation.get('ticker') or '').strip().upper()
    cash = operation_money(operation)
    if not kind or not code or cash is None:
        return None
    currency, amount = cash
    return (day, kind, code, currency, amount) if amount > 0 else None


def operation_money(operation, field='payment', *, allow_zero=False):
    if is_identity_unverified(operation):
        return None
    if field == 'yield':
        return None  # Informational result is never a cash-flow field.
    payment = operation.get(field)
    if is_unverified_metric_value(payment):
        return None
    if not isinstance(payment, dict):
        return None
    currency = str(payment.get('currency') or '').upper()
    try:
        amount = Decimal(int(payment.get('units', 0))) + Decimal(int(payment.get('nano', 0))) / 1_000_000_000
    except (ValueError, TypeError, OverflowError):
        return None
    return (currency, amount) if currency and (amount or allow_zero) else None


def reconcile(operations, sources, account_id, timezone):
    zone = ZoneInfo(timezone)
    periods = []
    report_keys = Counter()
    for run in sources:
        if run['account_id'] != account_id:
            continue
        periods.append((date.fromisoformat(run['start']), date.fromisoformat(run['end'])))
        for item in run['records'].get('income', ()):
            for code in {str(code).strip().upper() for code in [item['isin'], *item.get('codes', ())]}:
                if code:
                    report_keys[(date.fromisoformat(item['day']), item['kind'], code,
                                 item['currency'], Decimal(item['gross']))] += 1

    classified = []
    candidates = Counter()
    for operation in operations:
        key = None
        try:
            day = timestamp(operation['date']).astimezone(zone).date()
        except (KeyError, TypeError, ValueError):
            status = 'invalid_date'
        else:
            if is_identity_unverified(operation):
                status = 'operation_identity_unverified'
            elif has_unverified_metric(operation):
                status = metric_issue(operation)
            elif operation.get('state') != 'OPERATION_STATE_EXECUTED':
                status = 'not_executed'
            elif any(start <= day <= end for start, end in periods):
                status = 'covered'
                key = operation_key(operation, day)
                if key is not None:
                    candidates[key] += 1
            else:
                status = 'outside'
        classified.append((operation['id'], status, key))
    return {
        identity: 'matched' if key is not None and report_keys[key] == candidates[key] == 1 else status
        for identity, status, key in classified
    }
