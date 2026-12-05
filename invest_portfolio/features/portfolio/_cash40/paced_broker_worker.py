"""Bounded read-only segment. Credentials stay in RAM, no worker filesystem writes."""
from datetime import datetime, timedelta, timezone
from uuid import uuid4
from .tinvest_readonly import TInvestReader,BrokerReadError,BrokerScopeError,safe_diagnostic,validate_balances
from .tinvest_rate import Clock,RateController,safe_rate_state
from .tinvest_history import scope_proof,collect_history
from .tinvest_sync import stamp,wire_time,safe_finalization


def read_principal_events(reader, uid, figi, start, end, lookback, horizon):
    from ..bank_view import EVENT_TYPES, PRINCIPAL, bank_money

    response = reader._read('InstrumentsService/GetBondEvents', {
        'instrumentId': uid, 'from': start, 'to': end, 'type': 'EVENT_TYPE_MTY',
    })
    events = response.get('events')
    if not isinstance(events, list) or len(events) > 500:
        return None
    by_event = {}
    for row in events:
        if not isinstance(row, dict) or row.get('eventType') != 'EVENT_TYPE_MTY':
            continue
        if row.get('instrumentId') not in (None, '', uid, figi):
            continue
        operation = row.get('operationType')
        kind = PRINCIPAL[1] if operation in ('CA', 'OA') else EVENT_TYPES.get(operation)
        if kind not in PRINCIPAL:
            kind = PRINCIPAL[0]
        try:
            day = datetime.fromisoformat(stamp(row['payDate'])).date()
            fix = row.get('fixDate')
            record = datetime.fromisoformat(stamp(fix)).date() if fix else None
            currency, value = bank_money(row.get('payOneBond'))
        except (ArithmeticError, KeyError, TypeError, ValueError):
            continue
        if lookback <= day <= horizon:
            terms = (currency, str(value) if currency and value is not None and value > 0 else None,
                     record.isoformat() if record else None)
            by_event.setdefault((day.isoformat(), kind), set()).add(terms)
    return [[day, kind, *next(iter(terms))] for (day, kind), terms in sorted(by_event.items())
            if len(terms) == 1]


def read_payout_schedules(reader, portfolio, previous, clock):
    from ..bank_view import MOSCOW_TIME, bank_money, quantity

    as_of = clock.utcnow().astimezone(MOSCOW_TIME).date()
    horizon = as_of + timedelta(days=366)
    lookback = as_of - timedelta(days=7)
    known = dict(previous)
    pending = []
    seen = set()
    for position in portfolio.get('positions', ()):
        uid, kind = position.get('instrumentUid'), position.get('instrumentType')
        count = quantity(position.get('quantity'))
        if not uid or uid in seen or kind not in ('bond', 'share', 'etf') or count is None or count <= 0:
            continue
        seen.add(uid)
        cached = previous.get(uid)
        cached = cached or {}
        if cached.get('schema') != 2 or cached.get('fetched') != as_of.isoformat():
            pending.append((cached.get('fetched', ''), uid, kind, position.get('figi')))
        if kind == 'bond' and cached.get('principal_fetched') != as_of.isoformat():
            pending.append((cached.get('principal_fetched', ''), uid, 'principal', position.get('figi')))
    pending.sort(key=lambda entry: (entry[0], entry[2] == 'principal'))
    start = stamp(datetime.combine(lookback, datetime.min.time(), tzinfo=timezone.utc))
    end = stamp(datetime.combine(horizon, datetime.max.time(), tzinfo=timezone.utc))
    for _, uid, kind, figi in pending:
        if clock.monotonic() >= reader._deadline - 2:
            break
        coupon = kind == 'bond'
        try:
            if kind == 'principal':
                events = read_principal_events(reader, uid, figi, start, end, lookback, horizon)
                if events is not None:
                    known[uid] = {**known.get(uid, {}), 'principal_events': events,
                                  'principal_fetched': as_of.isoformat()}
                continue
            response = reader._read('InstrumentsService/' + ('GetBondCoupons' if coupon else 'GetDividends'),
                                    {'instrumentId': uid, 'from': start, 'to': end})
        except BrokerReadError as error:
            if error.diagnostic_reason in ('limit', 'timeout', 'network', 'tls', 'throttled', 'incomplete'):
                break
            continue
        events = response.get('events' if coupon else 'dividends')
        if not isinstance(events, list) or len(events) > 500:
            continue
        by_date = {}
        for row in events:
            if not isinstance(row, dict) or coupon and figi and row.get('figi') not in (None, '', figi):
                continue
            if not coupon and str(row.get('dividendType', '')).casefold() in ('cancelled', 'canceled', 'return of capital'):
                continue
            try:
                day = datetime.fromisoformat(stamp(row['couponDate' if coupon else 'paymentDate'])).date()
                fix = row.get('fixDate' if coupon else 'recordDate')
                record = datetime.fromisoformat(stamp(fix)).date() if fix else None
                code, value = bank_money(row.get('payOneBond' if coupon else 'dividendNet'))
            except (ArithmeticError, KeyError, TypeError, ValueError):
                continue
            if not lookback <= day <= horizon:
                continue
            amount = str(value) if code and value is not None and value > 0 else None
            by_date.setdefault(day.isoformat(), set()).add((code, amount, record.isoformat() if record else None))
        # Replace the future from a successful bulletin. Keep the history even
        # when the instrument leaves the portfolio or the new bulletin drops old dates.
        retained = {event[0]: event for event in known.get(uid, {}).get('events', ())
                    if event[0] < as_of.isoformat()}
        retained.update((day, [day, *next(iter(terms))])
                        for day, terms in by_date.items() if len(terms) == 1)
        known[uid] = {**known.get(uid, {}), 'schema': 2, 'fetched': as_of.isoformat(),
                      'events': [retained[day] for day in sorted(retained)]}
    return known


def read_futures_quotes(reader, portfolio, clock, previous=None):
    from ..bank_view import quantity

    instruments = sorted({row['instrumentUid'] for row in portfolio.get('positions', ())
                          if row.get('instrumentUid') and row.get('instrumentType') == 'futures'})[:10]
    previous = previous or {}
    quotes = {uid: dict(previous[uid]) for uid in instruments if uid in previous}
    if not instruments or clock.monotonic() >= reader._deadline - 2:
        return quotes
    try:
        response = reader._read('MarketDataService/GetLastPrices',
                                {'instrumentId': instruments, 'lastPriceType': 'LAST_PRICE_EXCHANGE'})
    except BrokerReadError:
        return quotes
    for uid in instruments:
        rows = [row for row in response.get('lastPrices', ()) if isinstance(row, dict)
                and row.get('instrumentUid') == uid]
        if len(rows) == 1:
            try:
                at = wire_time(rows[0]['time'])
                price = quantity(rows[0].get('price'))
                if price is not None and price.is_finite() and price > 0:
                    quote = quotes.setdefault(uid, {})
                    if not quote.get('at') or at >= wire_time(quote['at']):
                        quote.update(points=str(price), at=stamp(at))
            except (ArithmeticError, KeyError, TypeError, ValueError):
                pass
    # Repair incomplete contracts first so a bounded refresh cannot starve later UIDs.
    for uid in sorted(quotes, key=lambda uid: bool(quotes[uid].get('step_value'))):
        quote = quotes[uid]
        if clock.monotonic() >= reader._deadline - 2:
            continue
        try:
            terms = reader._read('InstrumentsService/GetFuturesMargin', {'instrumentId': uid})
            increment = quantity(terms.get('minPriceIncrement'))
            step_value = quantity(terms.get('minPriceIncrementAmount'))
            currencies = {terms.get(key, {}).get('currency', '').upper()
                          for key in ('initialMarginOnBuy', 'initialMarginOnSell')}
            if (increment is not None and increment.is_finite() and increment > 0
                    and step_value is not None and step_value.is_finite() and step_value > 0
                    and currencies == {'RUB'}):
                quote.update(increment=str(increment), step_value=str(step_value))
        except (BrokerReadError, ArithmeticError, AttributeError, TypeError, ValueError):
            continue
    return quotes


def read_derivative_specs(reader, portfolio, previous, archive, clock):
    from ..bank_view import bank_money

    specs = dict(previous)
    active = [(row.get('instrumentUid'), row.get('instrumentType'))
              for row in portfolio.get('positions', ()) if row.get('instrumentType') in ('option', 'futures')]
    for uid, kind in dict.fromkeys((*active, *archive)):
        if clock.monotonic() >= reader._deadline - 2:
            break
        if not uid or uid in specs:
            continue
        method = 'OptionBy' if kind == 'option' else 'FutureBy'
        try:
            response = reader._read('InstrumentsService/' + method, {'idType': 'INSTRUMENT_ID_TYPE_UID', 'id': uid})
            contract = response.get('instrument', {})
            if not isinstance(contract, dict) or contract.get('uid') != uid:
                continue
            result = {}
            for key in ('name', 'basicAsset', 'ticker'):
                text = contract.get(key)
                if isinstance(text, str) and 0 < len(text) <= 160 and text.isprintable():
                    result[key] = text
            if contract.get('expirationDate'):
                result['expiry'] = datetime.fromisoformat(stamp(contract['expirationDate'])).date().isoformat()
            direction = contract.get('direction')
            if direction in ('OPTION_DIRECTION_CALL', 'OPTION_DIRECTION_PUT'):
                result['optionType'] = 'Call' if direction == 'OPTION_DIRECTION_CALL' else 'Put'
            code, price = bank_money(contract.get('strikePrice'))
            if code and price is not None and price > 0:
                result['strike'] = {'currency': code, 'amount': str(price)}
            if result:
                specs[uid] = result
        except (BrokerReadError, ArithmeticError, AttributeError, TypeError, ValueError):
            continue
    return specs


def segment_worker(pipe,token,remote,*,jobs=(),opened=None,run=None,epoch=None,target=None,
                   transport=None,clock=None,rate_state=None,page_limit=100,cancelled=None,include_withdrawal=False,
                   include_evening_closes=False, previous_schedules=None, previous_specs=None, archive=(),
                   optional_budget=None, previous_futures=None):
    reader=None;windows=[];diagnostic=None;holdings=None;code='setup:unknown';state='incomplete'
    clock=clock or Clock();controller=None
    evening_closes = {}
    future_quotes = {}
    payout_schedules = {}
    derivative_specs = {}
    try:
        if type(include_withdrawal) is not bool:raise BrokerScopeError('Invalid source mode')
        controller=RateController.from_state(rate_state,clock=clock,cancelled=cancelled) if rate_state is not None else RateController(clock=clock,cancelled=cancelled)
        reader=TInvestReader(token,single_account=True,opener=transport,clock=clock,request_controller=controller,
                             market_quotes=include_evening_closes)
        reader._deadline=clock.monotonic()+50;reader._remaining_bytes=32*1024*1024
        segment=uuid4().hex
        def account_check():
            row,=reader.accounts()
            if remote is not None and (row['id']!=remote or stamp(row.get('openedDate'))!=stamp(opened)):
                raise BrokerScopeError('Linked account changed')
            return row
        row=account_check()
        if remote is None:
            pipe.send(('paced_account',dict(account=dict(id=row['id'],opened=stamp(row.get('openedDate'))),rate=controller.state())));code=None;return
        proof=scope_proof(remote,opened,run,segment,epoch)
        # A single aggregate page/row/child/byte/deadline budget spans all windows.
        pages=rows=children=0;read=reader._read
        def bounded(method,body):
            nonlocal pages,rows,children
            history=method=='OperationsService/GetOperationsByCursor'
            if history and (pages>=page_limit or rows>=10000 or children>=10000):
                raise BrokerReadError('Segment budget exhausted',code='limit')
            data=read(method,body)
            if history:
                pages+=1;items=data.get('items',[])
                if type(items) is list:
                    rows+=len(items)
                    children+=sum(len(x['childOperations']) for x in items if type(x) is dict and type(x.get('childOperations')) is list)
                if rows>10000 or children>10000:raise BrokerReadError('Segment budget exhausted',code='limit')
            return data
        reader._read=bounded
        code=None
        for window in jobs:
            if clock.monotonic()>=reader._deadline-2 or pages>=page_limit or rows>=10000 or children>=10000:break
            result=collect_history(reader,remote,*(wire_time(x) for x in window[:2]),proof)
            if result.get('diagnostic_only'):
                diagnostic=result['diagnostic_report']
                reasons={i['reason'] for i in diagnostic['issues'] if i['severity']=='block'}
                for reason in ('access','scope','tls','throttled','timeout','limit','network'):
                    if reason in reasons:code='operations:'+reason;break
                break
            windows.append((tuple(window),result))
        if len(windows)==len(jobs):
            started=stamp(clock.utcnow())
            # Fresh scope for finalization, even if no pending history remains.
            account_check()
            final_scope=scope_proof(remote,opened,run,segment,epoch)
            reader.diagnostic_stage='portfolio'
            portfolio=reader._read('OperationsService/GetPortfolio',dict(accountId=remote,currency='RUB'))
            from .tinvest_valuation import isolate_portfolio_valuations
            portfolio=isolate_portfolio_valuations(portfolio)
            portfolio_at=stamp(clock.utcnow());validate_balances(portfolio,{},allow_valuation_markers=True)
            reader.diagnostic_stage='positions'
            positions=reader._read('OperationsService/GetPositions',dict(accountId=remote))
            positions_at=stamp(clock.utcnow());validate_balances({},positions)
            bundle=dict(schema=3,account_id=remote,scope=final_scope,history_target=stamp(target),
                        portfolio=portfolio,positions=positions,started_at=started,portfolio_at=portfolio_at,
                        positions_at=positions_at,completed_at=stamp(clock.utcnow()),full_financial_acceptance=False)
            if include_withdrawal:
                withdrawal=reader.withdrawal_limits(remote);withdrawal_at=stamp(clock.utcnow())
                account_check();verified_at=stamp(clock.utcnow())
                post_scope=scope_proof(remote,opened,run,uuid4().hex,epoch)
                bundle.update(schema=4,withdrawal_limits=withdrawal,withdrawal_at=withdrawal_at,
                              verified_at=verified_at,post_scope=post_scope,completed_at=stamp(clock.utcnow()))
            if not safe_finalization(bundle,run=run,origin=opened,target=target,epoch=epoch):
                raise BrokerScopeError('Final source proof unavailable')
            holdings=bundle;state='complete'
            if include_evening_closes:
                if optional_budget is not None:
                    reader._deadline = min(reader._deadline, clock.monotonic() + optional_budget)
                from ..bank_view import CLOSE_PRICE_INSTRUMENTS, previous_evening_prices
                uids = sorted({row['instrumentUid'] for row in portfolio.get('positions', ())
                               if row.get('instrumentUid') and row.get('instrumentType') in CLOSE_PRICE_INSTRUMENTS})
                for offset in range(0, len(uids), 200):
                    if clock.monotonic() >= reader._deadline - 2:
                        break
                    batch = uids[offset:offset + 200]
                    try:
                        prices = reader._read('MarketDataService/GetClosePrices',
                                              {'instruments': [{'instrumentId': uid} for uid in batch]})
                        evening_closes.update(previous_evening_prices(portfolio, prices, portfolio_at))
                    except (BrokerReadError, TypeError, ValueError):
                        # Quotes are optional. Publish the validated account snapshot even if unavailable.
                        break
                try:
                    future_quotes = read_futures_quotes(reader, portfolio, clock, previous_futures)
                except (BrokerReadError, TypeError, ValueError):
                    pass
                if previous_specs is not None:
                    if optional_budget is None:
                        reader._deadline = max(reader._deadline, clock.monotonic() + 22)
                    derivative_specs = read_derivative_specs(reader, portfolio, previous_specs, archive, clock)
                if previous_schedules is not None:
                    # Each long bond can require two requests. Allow a full pass
                    # over a larger account while keeping the broker pacing.
                    if optional_budget is None:
                        reader._deadline = max(reader._deadline, clock.monotonic() + 125)
                    try:
                        payout_schedules = read_payout_schedules(reader, portfolio, previous_schedules, clock)
                    except (ArithmeticError, KeyError, TypeError, ValueError):
                        payout_schedules = previous_schedules
    except BrokerReadError as error:
        code=safe_diagnostic(getattr(reader,'diagnostic_stage','setup'),error)
    except Exception:code='setup:unknown'
    finally:
        if remote is not None:
            rate=controller.state() if controller is not None else None
            pipe.send(('paced_segment',dict(windows=windows,state=state,diagnostic=diagnostic,code=code,
                                           holdings=holdings,rate=rate,evening_closes=evening_closes,
                                           future_quotes=future_quotes,payout_schedules=payout_schedules,
                                           derivative_specs=derivative_specs)))
        elif code is not None:
            pipe.send(('paced_error',dict(code=code,rate=controller.state() if controller is not None else None)))
        if reader is not None:reader._token=None
        token=None;pipe.close()

def real_worker(pipe,token,remote,*,pem,crls,route=None,**kwargs):
    from .tinvest_candidate_transport import CandidateTransport
    try:
        transport=CandidateTransport(pem,crls,route=route)
        if token is None:
            pipe.send(('preflight_ok' if transport.preflight() else 'error',None));pipe.close()
        else:segment_worker(pipe,token,remote,transport=transport,**kwargs)
    except Exception:
        try:pipe.send(('error','setup:unknown'))
        finally:pipe.close()
