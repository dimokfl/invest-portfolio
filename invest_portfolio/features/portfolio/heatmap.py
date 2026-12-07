"""Position weights and a proportional rectangular layout."""
from collections import defaultdict
from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal

from .bank_view import bank_money, futures_terms, quantity


@dataclass(frozen=True)
class PositionTile:
    name: str
    ticker: str
    value: Decimal
    change: Decimal | None
    estimated: bool
    native: tuple[str, Decimal] | None = None
    instrument: tuple[str | None, str | None] | None = None


def position_tiles(dataset, account, kind, groups, fx_book=None, *, period='day',
                   comparisons=None, fresh_futures=None, prior_rates=None, live_prices=None):
    if kind is None:
        return [], []
    comparisons = comparisons or {}
    fresh_futures = fresh_futures or {}
    if kind == 'currency':
        return cash_tiles(dataset, account, fx_book, prior_rates or {})
    tickers = dataset.position_tickers(account)
    valued = defaultdict(list)
    excluded = []
    for connection, position in dataset.position_records(account, kind):
        count = quantity(position.get('quantity'))
        if not count:
            continue
        uid, figi = position.get('instrumentUid'), position.get('figi')
        reference = dataset.security_reference.get(uid, {})
        ticker = reference.get('ticker') or position.get('ticker') or tickers.get(uid) or figi or ''
        name = reference.get('name') or dataset.instrument_name(ticker, figi, groups)
        if kind == 'futures':
            points, _, value, _, at = dataset.futures_quote(connection['id'], position)
            terms = fresh_futures.get(uid, {})
            updated_points, factor = futures_terms(terms)
            if (terms.get('at') or '') >= (at or '') and updated_points is not None:
                points = updated_points
            if points is not None and factor is not None:
                value = abs(count) * points * factor
        else:
            currency, mark = bank_money(position.get('currentPrice'))
            value = abs(count) * mark if mark is not None else None
            if value is not None and currency != 'RUB':
                value = fx_book.convert(value, currency) if fx_book else None
        if value is None or not value.is_finite() or value <= 0:
            excluded.append(f'{ticker} · {name}' if kind == 'futures' and ticker and ticker != name else name)
            continue
        change, estimated = position_change(dataset, connection['id'], position, count, period,
                                            comparisons, fresh_futures, live_prices)
        identity = uid or figi or (connection['id'], len(valued))
        valued[identity].append((name, ticker, value, change, estimated, (uid, figi)))
    tiles = []
    for rows in valued.values():
        total = sum(row[2] for row in rows)
        complete = all(row[3] is not None for row in rows)
        change = sum(row[2] * row[3] for row in rows) / total if complete else None
        tiles.append(PositionTile(*rows[0][:2], total, change, any(row[4] for row in rows),
                                  instrument=rows[0][5]))
    return sorted(tiles, key=lambda tile: (-tile.value, tile.name)), sorted(excluded)


def current_opening(dataset, account, instrument):
    """Earliest still-open cycle among the accounts represented by a tile."""
    uid, figi = instrument
    dates = []
    for connection, position in dataset.position_records(account, None):
        position_uid = position.get('instrumentUid')
        matches = uid == position_uid if uid and position_uid else figi and figi == position.get('figi')
        if not matches or not quantity(position.get('quantity')):
            continue
        if not dataset.complete_history(connection['id']):
            return None
        operations = dataset.position_operations(
            connection['id'], position, bond_figi_history=position.get('instrumentType') == 'bond')
        count = quantity(position.get('quantity'))
        opening = opening_from_trades(operations, count)
        if opening is None:
            return None
        dates.append(opening)
    return min(dates, default=None)


def opening_from_trades(operations, current):
    from .bank_view import MOSCOW_TIME
    from .bank_trade_reports import BUY, SELL
    from .read_model import number

    increases = BUY | {'INPUT_SECURITIES'}
    decreases = SELL | {'OUTPUT_SECURITIES'}
    clears = {'BOND_REPAYMENT_FULL', 'OPTION_EXPIRATION', 'FUTURE_EXPIRATION'}
    movements = []
    for row in operations:
        movement = str(row.get('type', '')).removeprefix('OPERATION_TYPE_')
        if movement not in increases | decreases | clears:
            continue
        try:
            stamp = datetime.fromisoformat(row['date'])
            if stamp.utcoffset() is None:
                return None
        except (KeyError, TypeError, ValueError):
            return None
        count = number(row.get('quantityDone'))
        if movement not in clears and (count is None or not count.is_finite() or count <= 0):
            return None
        movements.append((stamp, movement, count))
    held, opening = Decimal(0), None
    for stamp, movement, count in sorted(movements, key=lambda item: item[0]):
        previous = held
        if movement in clears:
            held = Decimal(0)
        else:
            held += count if movement in increases else -count
        if not held:
            opening = None
        elif not previous or (previous > 0) != (held > 0):
            opening = stamp.astimezone(MOSCOW_TIME).date() if movement in BUY | SELL else None
    return opening if held == current else None


def cash_tiles(dataset, account, fx_book, prior_rates):
    tiles, excluded = [], []
    labels = {'RUB': 'Российский рубль', 'USD': 'Доллар США', 'EUR': 'Евро', 'CNY': 'Китайский юань'}
    for code, balances in dataset.currency_balances(account):
        if any(value is None for _, value in balances):
            excluded.append(code)
            continue
        balance = sum(value for _, value in balances)
        if not balance:
            continue
        rate = Decimal(1) if code == 'RUB' else fx_book.convert(1, code) if fx_book else None
        if rate is None:
            excluded.append(code)
            continue
        prior = prior_rates.get(code)
        change = (rate / prior - 1) * 100 if prior else None
        tiles.append(PositionTile(labels.get(code, code), code, abs(balance) * rate, change, False, (code, balance)))
    return sorted(tiles, key=lambda tile: (-tile.value, tile.name)), excluded


def position_change(dataset, account, position, count, period, comparisons, fresh_futures, live_prices):
    uid = position.get('instrumentUid')
    kind = position.get('instrumentType')
    sign = 1 if count > 0 else -1
    if period == 'holding':
        if kind == 'futures':
            current, entry, _, _, stamp = dataset.futures_quote(account, position)
            quote = fresh_futures.get(uid, {})
            updated_points, _ = futures_terms(quote)
            if (quote.get('at') or '') >= (stamp or '') and updated_points is not None:
                current = updated_points
        else:
            currency, current = bank_money(position.get('currentPrice'))
            basis_currency, entry = bank_money(position.get('averagePositionPrice'))
            if currency != basis_currency:
                return None, False
        return ((current / entry - 1) * 100 * sign if current is not None and entry and entry > 0 else None,
                False)
    if period in ('month', 'year'):
        change = comparisons.get(uid)
        return (change * sign if change is not None else None), False
    if live_prices:
        from .position_market import live_mark
        mark = live_mark(dataset, account, position, live_prices)
        if mark is not None and mark[1] is not None and mark[1] > 0:
            return (mark[0] / mark[1] - 1) * 100 * sign, False
    measured = dataset.daily_price_change(account, position)
    if measured:
        return measured[1], False
    if uid in comparisons:
        return comparisons[uid] * sign, False
    _, result, change, estimated = dataset.broker_daily_change(account, position)
    # A zero broker cash result without a comparable quote does not prove a flat market.
    if kind == 'bond' and (change is None or not change and (estimated or not result)):
        return None, False
    return change, estimated


def treemap(weights, width, height):
    """Squarify in descending area order and return boxes in input order."""
    if not weights or width <= 0 or height <= 0:
        return []
    total_weight = sum(weights)
    if min(weights) <= 0:
        raise ValueError('Expected positive treemap weights')
    areas = sorted(((index, float(weight / total_weight) * width * height)
                    for index, weight in enumerate(weights)), key=lambda item: -item[1])
    boxes = [None] * len(areas)
    x = y = 0
    start = 0
    while start < len(areas):
        vertical = width >= height
        side = height if vertical else width
        size = areas[start][1]
        end = start + 1
        worst = max(side * side / size, size / (side * side))
        while end < len(areas):
            smallest = areas[end][1]
            combined = size + smallest
            ratio = max(side * side * areas[start][1] / (combined * combined),
                        combined * combined / (side * side * smallest))
            if ratio > worst:
                break
            size, worst = combined, ratio
            end += 1
        depth = (width if vertical else height) if end == len(areas) else size / side
        offset = 0
        for index, area in areas[start:end]:
            length = area / depth
            if vertical:
                boxes[index] = (x, y + offset, depth, length)
            else:
                boxes[index] = (x + offset, y, length, depth)
            offset += length
        if vertical:
            x += depth
            width -= depth
        else:
            y += depth
            height -= depth
        start = end
    return boxes
