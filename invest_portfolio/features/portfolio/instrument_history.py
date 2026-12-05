"""Instrument history from saved broker snapshots. Monetary totals stay in their own currency."""
from collections import defaultdict
from datetime import datetime
from decimal import Decimal

from .bank_history_replay import bond_aliases, market_day
from .bank_trade_reports import BUY, SELL, MOVEMENTS, _afks_api_only, _instruments, _trade_rows
from .bank_view import EVENT_TYPES, LEDGER_KINDS, MARGIN_TYPES, PAYOUTS, bank_money, event_asset_kind, position_valuation
from .compact import operation_metrics
from .report_catalog import BANK_FACT_REPORTS
from shared.instrument_search import prefix_match


KINDS = {value: key for key, value in LEDGER_KINDS.items()}
ZERO = Decimal(0)
EXECUTED = 'OPERATION_STATE_EXECUTED'
FEES = BANK_FACT_REPORTS['fees']
TAXES = BANK_FACT_REPORTS['taxes']


def catalogue(dataset, groups=()):
    aliases = defaultdict(set)
    records = []
    for _, snapshot in dataset.observed(None):
        for row in (*snapshot.get('portfolio', {}).get('positions', ()), *snapshot.get('operations', ())):
            if row.get('state', EXECUTED) != EXECUTED:
                continue
            uid, figi = row.get('instrumentUid'), row.get('figi')
            if uid and figi:
                aliases[figi].add(uid)
            records.append(row)
    choices, resolved_names = {}, {}
    reference = getattr(dataset, 'security_reference', {})
    issues = bond_aliases(records)
    for row in records:
        uid, figi = row.get('instrumentUid'), row.get('figi')
        kind = event_asset_kind(row)
        if kind not in KINDS or not (uid or figi):
            continue
        if not uid and len(aliases[figi]) == 1:
            uid = next(iter(aliases[figi]))
        if not uid and len(aliases[figi]) > 1:
            continue
        key = (kind, issues.get(uid, uid) or figi)
        paper = choices.setdefault(key, dict(kind=kind, instrumentUid=uid, figi=figi, ticker='', name='',
                                             aliases=set(), uids=set()))
        if uid:
            paper['uids'].add(uid)
        paper['figi'] = paper['figi'] or figi
        for field in ('ticker', 'isin', 'figi'):
            if row.get(field):
                paper['aliases'].add(row[field])
        details = reference.get(uid, {})
        ticker = details.get('ticker') or row.get('ticker') or ''
        isin = details.get('isin') or row.get('isin')
        paper['aliases'].update(value for value in (ticker, isin) if value)
        paper['ticker'] = paper['ticker'] or ticker
        identifiers = {str(v or '').casefold() for v in (row.get('ticker'), ticker, figi, uid, isin)}
        identifiers.add('инструмент не указан')
        candidates = (details.get('name'), row.get('name'))
        name = next((name for name in candidates if name and name.casefold() not in identifiers), None)
        if not name and not paper['name']:
            for code in (ticker, isin, figi):
                if not code:
                    continue
                if code not in resolved_names:
                    resolved_names[code] = dataset.instrument_name(code, None, groups)
                resolved = resolved_names[code]
                if resolved and resolved.casefold() not in identifiers:
                    name = resolved
                    break
        if name and (not paper['name'] or name == details.get('name')):
            paper['name'] = name
            if name == details.get('name') and details.get('ticker'):
                paper['ticker'] = details['ticker']
    for paper in choices.values():
        paper['named'] = bool(paper['name'])
        paper['name'] = paper['name'] or paper['ticker'] or paper['figi'] or 'Инструмент без названия'
    return dict(sorted(choices.items(), key=lambda pair: (pair[1]['name'].casefold(), pair[1]['ticker'])))


def matches(paper, query):
    return prefix_match(query, paper['name'], paper['ticker'], *paper['aliases'])


def paper_matches(paper, row):
    uid, other_uid = paper['instrumentUid'], row.get('instrumentUid')
    if uid and other_uid:
        return other_uid in paper['uids']
    return bool(paper['figi'] and paper['figi'] == row.get('figi'))


def open_change(dataset, paper, account):
    values = defaultdict(lambda: ZERO)
    missing = False
    for _, position in dataset.position_records(account, paper['kind']):
        if not paper_matches(paper, position):
            continue
        _, _, change, _ = position_valuation(position)
        unit, _ = bank_money(position.get('currentPrice'))
        if change is None or not unit:
            missing = True
        else:
            values[unit] += change
    return values, missing


def _instrument_events(dataset, account, snapshot, paper):
    if paper['kind'] == 'bond':
        events = [row for row in snapshot.get('operations', ())
                  if row.get('state') == EXECUTED and paper_matches(paper, row)]
    else:
        events = dataset.position_operations(account, paper)
    identifiers = {row.get('id') for row in events if row.get('id')}
    return [*events, *(row for row in snapshot.get('operations', ())
                       if row.get('state') == EXECUTED and row.get('type') == 'OPERATION_TYPE_BROKER_FEE'
                       and row.get('parentOperationId') in identifiers and row.get('id') not in identifiers)]


def build_history(dataset, paper, account, today, *, start=None, cycles=None, period_marks=None):
    rows, notes = [], set()
    components = defaultdict(lambda: defaultdict(lambda: ZERO))
    daily = defaultdict(lambda: defaultdict(lambda: ZERO))
    complete = dataset.complete_history(account)
    if not complete:
        notes.add('История Т-Банка загружена частично.')
    for info, snapshot in dataset.observed(account):
        events = [row for row in _instrument_events(dataset, info['id'], snapshot, paper)
                  if row.get('date') and market_day(row['date']) <= today]
        if not events:
            continue
        movements = []
        quantity_seen = False
        for row in events:
            day = market_day(row['date'])
            code = row.get('type', '')
            movement = code.removeprefix('OPERATION_TYPE_')
            unit, value = bank_money(row.get('payment'))
            price_unit, price = bank_money(row.get('price'))
            visible = start is None or day >= start
            title = EVENT_TYPES.get(code) or {
                'INPUT_SECURITIES': 'Зачисление бумаг', 'OUTPUT_SECURITIES': 'Списание бумаг',
                'OPTION_EXPIRATION': 'Экспирация опциона', 'FUTURE_EXPIRATION': 'Экспирация фьючерса',
            }.get(movement) or FEES.get(code) or TAXES.get(code) or movement or 'Операция без типа'
            if movement in BUY | SELL:
                title = 'Покупка' if movement in BUY else 'Продажа'
            if movement in MOVEMENTS:
                movements.append(row)
                quantity_seen |= movement in SELL or movement.startswith('BOND_REPAYMENT') or movement == 'OUTPUT_SECURITIES'
            if title in PAYOUTS:
                category = 'Выплаты'
            elif code in MARGIN_TYPES:
                category, title = 'Вариационная маржа', 'Вариационная маржа · ' + title.lower()
            elif code == 'OPERATION_TYPE_BROKER_FEE':
                category = 'Комиссии сделок'
            else:
                category = None
            if visible and category and unit and value is not None:
                components[unit][category] += value
                daily[unit][day] += value
            elif visible and category:
                notes.add('В отдельных проводках нет суммы или валюты.')
            if visible:
                rows.append((day, title, info['name'], row.get('quantityDone'), price_unit, price, unit, value))
        asset = paper['kind']
        if asset == 'futures':
            notes.add('Полный результат срочного контракта не подтверждён. Видны привязанные проводки и денежные движения.')
            continue
        if not movements:
            notes.add('Сохранённых сделок по одной из позиций недостаточно для проверки результата.')
            continue
        if asset == 'option':
            points = [(datetime.fromisoformat(row['date']), row['type'].removeprefix('OPERATION_TYPE_'), row)
                      for row in movements]
            tracks, redemptions = {('option', paper['instrumentUid']): points}, {}
            missing = any(row.get('type') == 'OPERATION_TYPE_OPTION_EXPIRATION' for row in events)
        else:
            subset = {**snapshot, 'operations': movements}
            tracks, redemptions, missing = _instruments(subset, today, KINDS[asset])
        for identity, points in tracks.items():
            trades = _trade_rows(points, redemptions.get(identity))
            units = {unit for _, _, _, _, unit, _ in trades}
            if cycles is not None:
                cycles.extend(_closed_cycles(trades, info['name'], dataset.complete_history(info['id']) and not missing))
            if (not dataset.complete_history(info['id']) or missing or len(units) != 1 or None in units
                    or any(bad for *_, bad in trades)):
                notes.add('Для части сделок, переводов или погашений себестоимость не подтверждена.')
                continue
            if trades[0][3] < ZERO and trades[0][1] != 'SELL_MARGIN':
                notes.add('Входящая позиция не подтверждена.')
                continue
            if _afks_api_only(points, info['name'], None):
                notes.add('AFKS · по API, не сверено с выпиской.')
            unit = next(iter(units))
            changes = defaultdict(lambda: ZERO)
            def closed(event, value):
                changes[market_day(event['operation_date'])] += value
            result = operation_metrics([event for _, _, event, _, _, _ in trades], on_close=closed)['realized']
            if result is not None:
                recorded = {day: value for day, value in changes.items() if start is None or day >= start}
                if start is None or recorded:
                    components[unit]['Закрытые сделки'] += sum(recorded.values(), ZERO)
                for day, *_ in trades:
                    if start is None or day >= start:
                        daily[unit][day] += ZERO
                for day, value in recorded.items():
                    daily[unit][day] += value
                if period_marks is not None and start is not None:
                    # Pricing an already open position at the start would require a dated instrument mark.
                    opening = next((row[3] for row in reversed(trades) if row[0] < start), ZERO)
                    ending = trades[-1][3]
                    mark = ZERO if not opening and not ending else None
                    at = (snapshot.get('finalization') or {}).get('portfolio_at') or snapshot.get('fetched_at')
                    if not opening and ending and at and market_day(at) == today:
                        matched = [position for position in snapshot.get('portfolio', {}).get('positions', ()) if paper_matches(paper, position)]
                        if len(matched) == 1 and bank_money(matched[0].get('currentPrice'))[0] == unit:
                            mark = position_valuation(matched[0])[2]
                    period_marks.setdefault(unit, []).append(mark)
        if quantity_seen and not tracks:
            notes.add('Есть движения без подтверждённой привязки к сделкам.')
    return sorted(rows, key=lambda row: row[0]), components, daily, sorted(notes)


def _closed_cycles(trades, account, complete):
    cycle, previous, valid = [], ZERO, complete
    for day, movement, event, balance, unit, unpriced in trades:
        if not cycle and event['quantity'] and event['quantity'] < ZERO and movement != 'SELL_MARGIN':
            valid = False
        cycle.append((day, event, unit))
        valid &= not unpriced
        if balance and previous and (balance > ZERO) != (previous > ZERO):
            # Keep the interval through the next flat balance. The crossing split is unverified.
            valid = False
        previous = balance
        if balance or event['quantity'] is None:
            continue
        currencies = {part[2] for part in cycle}
        amount = operation_metrics([item[1] for item in cycle])['realized'] if valid and len(currencies) == 1 else None
        first, last = cycle[0][0], cycle[-1][0]
        yield first, last, (last - first).days, account, unit, amount
        cycle, valid = [], complete
