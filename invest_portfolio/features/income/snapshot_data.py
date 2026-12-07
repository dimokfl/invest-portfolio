"""Read-only legacy snapshot view. No migration, network, settings or live DB writes."""
from calendar import monthrange
from collections import Counter,defaultdict
from contextlib import closing,nullcontext
from dataclasses import dataclass, replace
from datetime import date, timedelta
from decimal import Decimal,localcontext
from pathlib import Path
import sqlite3

@dataclass(frozen=True)
class SnapshotRow:
    day:date
    name:str
    kind:str
    account:str
    status:str
    amount:Decimal | None
    source_ref:str
    note:str
    account_id:int | str | None = None
    unit_amount:Decimal | None = None
    asset_type:str | None = None
    asset_id:int | str | None = None
    payment_id:int | str | None = None
    currency:str | None = 'RUB'
    bank_instrument:str | None = None
    scheduled_day:date | None = None
    eligible_quantity:Decimal | None = None


PAYOUT_MATCH_DAYS = 14


def reconcile_payouts(scheduled, operations, today):
    """Resolve a calendar occurrence only against an unambiguous broker operation."""
    by_instrument = defaultdict(list)
    for index, row in enumerate(operations):
        if row.bank_instrument:
            by_instrument[row.account_id, row.bank_instrument, row.kind].append((index, row))
    plans, claims = {}, defaultdict(list)
    for index, row in enumerate(scheduled):
        if not row.scheduled_day or not row.bank_instrument:
            continue
        matches = []
        for op_index, operation in by_instrument[row.account_id, row.bank_instrument, row.kind]:
            if operation.day not in (row.day, row.scheduled_day) and not 0 <= (operation.day - row.day).days <= PAYOUT_MATCH_DAYS:
                continue
            same_amount = (row.amount is not None and row.currency == operation.currency
                           and row.amount == operation.amount)
            matches.append(((not same_amount, operation.day not in (row.day, row.scheduled_day)),
                            op_index, operation))
        if matches:
            best = min(rank for rank, _, _ in matches)
            choices = [(op_index, operation) for rank, op_index, operation in matches if rank == best]
            for op_index, _ in choices:
                claims[op_index].append(index)
            if len(choices) == 1:
                plans[index] = choices[0][0]
    result = list(operations)
    for index, row in enumerate(scheduled):
        if index in plans and claims[plans[index]] == [index]:
            continue
        status = 'waiting' if row.scheduled_day and row.day <= today else row.status
        note = row.note
        if status == 'waiting':
            note += ' Срок по графику наступил. Зачисление ещё не подтверждено.'
        result.append(replace(row, status=status, note=note))
    return result


def _date(value):
    try:return date.fromisoformat(str(value)[:10])
    except (ValueError,TypeError):return None


def _decimal(value):
    try:
        number=Decimal(str(value))
        return number if number.is_finite() else None
    except Exception:return None


def _account(value):
    text=str(value or '').strip()
    return text or 'Без связи со счётом'


def _shift(day,months):
    index=day.year*12+day.month-1+months
    year,month=index//12,index%12+1
    return date(year,month,min(day.day,monthrange(year,month)[1]))


class SnapshotData:
    def __init__(self,path,today,coupon_cache_path=None,*,allow_application_db=False,fx_book=None,paid_references=(),receipt_sources=(),history_cache_path=None,history_only=False,connection=None):
        self.allow_application_db=allow_application_db;self.receipt_problem_kinds=set();self.unmatched_positions=[]
        self.fx_book=fx_book;self.paid_references=list(paid_references)
        self.path=Path(path).resolve();self.today=today;self.issues=Counter();self._cache={}
        if self.path.parent.name.lower()=='data' and not allow_application_db:
            raise ValueError('Use an explicitly isolated snapshot, not the application data folder')
        if connection is not None:
            main=next((r[2] for r in connection.execute('PRAGMA database_list') if r[1]=='main'),None)
            if main is None or Path(main).resolve()!=self.path or connection.execute('PRAGMA query_only').fetchone()[0]!=1:raise ValueError('Shared receipt read needs same read-only database')
        with (nullcontext(connection) if connection is not None else closing(sqlite3.connect(self.path.as_uri()+'?mode=ro',uri=True))) as conn:
            conn.row_factory=sqlite3.Row;conn.execute('PRAGMA query_only=ON')
            self.assets={}
            for kind,table in (('bond','bonds'),('stock','stocks'),('fund','funds')):
                for row in conn.execute('SELECT * FROM '+table):self.assets[(kind,row['id'])]=dict(row)
            from features.portfolio.recovery import read_facts
            for key,proof in read_facts(conn)['currency'].items():
                if key in self.assets:self.assets[key]['_verified_isin']=proof.get('isin')
            self.account_catalog=tuple((r['id'],str(r['name'])) for r in conn.execute('SELECT id,name FROM accounts'))
            names=dict(self.account_catalog);self.account_ids={name:identity for identity,name in self.account_catalog}
            self.operations=defaultdict(list)
            for kind,table,key in (('bond','bond_operations','bond_id'),('stock','stock_operations','stock_id'),('fund','fund_operations','fund_id')):
                raw_ops=[dict(r) for r in conn.execute('SELECT * FROM '+table+' ORDER BY operation_date,id')]
                if kind=='bond':
                    from features.portfolio.bond_redemptions import read_redemptions
                    try:raw_ops+=read_redemptions(conn)
                    except (ValueError,KeyError,TypeError):
                        self.issues['Погашение облигации: подтверждение источника требует сверки']+=1;self.receipt_problem_kinds.add('bond')
                for item in raw_ops:
                    row=dict(item);asset=self.assets.get((kind,row[key]),{})
                    account=names.get(row.get('account_id'),asset.get('account') if asset.get('account') in self.account_ids else 'Без связи со счётом')
                    day=_date(row.get('operation_date'));quantity=_decimal(row.get('quantity'))
                    if day is not None and quantity is not None:self.operations[(kind,row[key],account)].append((day,quantity))
                    else:self.issues['Операции с некорректными датами или количеством']+=1
            raw=[dict(r) for r in conn.execute('SELECT * FROM payments ORDER BY payment_date,id')]
            from .statement_overlay import read_sources
            self.statement_sources=read_sources(conn)
            from .published_coupons import read_coupon_cache
            self.published_coupon_cache=read_coupon_cache(conn)
        if coupon_cache_path and Path(coupon_cache_path).exists():
            with closing(sqlite3.connect(Path(coupon_cache_path).resolve().as_uri()+'?mode=ro',uri=True)) as cache_conn:
                newer=read_coupon_cache(cache_conn)
                for code,item in newer.items():
                    previous=self.published_coupon_cache.get(code)
                    if previous is None or item['fetched_at']>previous['fetched_at']:self.published_coupon_cache[code]=item
        from .history_cache import load_history_sources
        try:
            external=load_history_sources(history_cache_path,self.account_catalog,self.statement_sources)
        except (OSError,sqlite3.Error,ValueError,KeyError,TypeError):
            external=[];self.receipt_problem_kinds.update(('bond','stock','fund'));self.issues['Кеш истории не прочитан: проверьте источник и привязку счетов']+=1
        self.receipt_sources=[*external,*receipt_sources]
        for run in [*self.statement_sources,*self.receipt_sources]:
            for item in run['records']['income']:
                if item['kind']=='coupon':self.paid_references.append(dict(code=item['isin'],day=item['day'],unit=item['unit'],currency=item['currency'],source=run['path']+' · '+item['evidence']))
        self.position_snapshots={}
        self.history=[];self.history_by_asset=defaultdict(list);self.history_by_instrument=defaultdict(list)
        for row in raw:
            day=_date(row['payment_date']);amount=_decimal(row['amount'])
            if day is None or amount is None:
                self.receipt_problem_kinds.add(row.get('asset_type'));self.issues['Записи выплат с некорректными данными']+=1;continue
            if day>today:
                self.issues['Будущие записи старого учёта не считаются полученными']+=1;continue
            key=(row['asset_type'],row['asset_id']);asset=self.assets.get(key,{})
            kind='Дивиденд' if str(row.get('payment_type','')).lower().startswith('див') else 'Купон' if 'купон' in str(row.get('payment_type','')).lower() else 'Прочее'
            legacy_account=_account(row.get('account') or asset.get('account'))
            account=legacy_account if legacy_account in self.account_ids else None
            mapping_note=''
            if account is None:
                candidates={op_key[2] for op_key in self.operations if op_key[:2]==key
                    and op_key[2] in self.account_ids and self.quantity_on(op_key,day)>0
                    and not (legacy_account.upper()=='ОСН' and op_key[2].upper()=='ИИС')}
                if len(candidates)==1:
                    account=next(iter(candidates))
                    mapping_note=' Счёт в представлении предложен по единственному положительному остатку этого актива на дату выплаты; связь не подтверждена брокером.'
                    self.issues['Счёт предложен по операциям; требуется подтверждение источником']+=1
                else:
                    account='Без связи со счётом'
                    self.issues['Исторические выплаты без однозначной связи со счётом']+=1
            name=asset.get('name') or row.get('issuer_name') or asset.get('ticker') or 'Актив без названия'
            item=SnapshotRow(day,name,kind,account,'received',amount,'legacy:payments:'+str(row['id']),
                'Запись старого учёта, не сверена с брокером. Рублёвая сумма показана как в старом приложении; валюта отдельно не хранилась. amount_after_tax не используется как фактический налог.'+mapping_note,self.account_ids.get(account),asset_type=key[0],asset_id=key[1],payment_id=row['id'])
            self.history.append(item);self.history_by_asset[(*key,account)].append(item);self.history_by_instrument[key].append(item)
        from .statement_overlay import apply_sources
        apply_sources(self,SnapshotRow,update_positions=not history_only)
        if self.receipt_sources:
            internal=self.statement_sources;self.statement_sources=self.receipt_sources
            apply_sources(self,SnapshotRow,update_positions=False)
            self.statement_sources=[*internal,*self.receipt_sources]
        self.forecastable=[];self.forecast_exclusions={};self.published_unknown=[]
        if history_only:
            self.accounts=tuple(name for _,name in self.account_catalog);return
        for key,ops in self.operations.items():
            quantity=self.quantity_on(key,today)
            closed_entitlements=False
            if quantity<=0:
                from .published_coupons import published_for_asset
                closed_asset=self.assets.get(key[:2],{})
                schedule=published_for_asset(self,closed_asset) if key[0]=='bond' else None
                closed_entitlements=bool(schedule and any(_date(p['day'])>today and _date(p.get('record_date')) is not None and _date(p['record_date'])<=today and self.quantity_on(key,_date(p['record_date']))>0 for p in schedule['rows']))
                if not closed_entitlements:continue
            before=self.issues.copy()
            try:
                kind,identity,account=key;asset=self.assets.get((kind,identity),{})
                if account not in self.account_ids:
                    self.issues['Операции без зарегистрированного счёта: прогноз исключён']+=1;continue
                if asset.get('is_archived') and not closed_entitlements:
                    self.issues['Остаток есть у архивного актива: требуется сверка']+=1;continue
                history=self.history_by_asset.get(key,())
                if kind=='bond':
                    from .published_coupons import published_for_asset
                    from .coupon_projection import last_paid_reference,project_coupon,floating,offer_reference
                    reference=last_paid_reference(self.paid_references,asset.get('ticker'),today)
                    published=published_for_asset(self,asset)
                    if published:
                        # MOEX explicitly links its SECID to ISIN. Never match by display name.
                        aliases={str(row.get('isin') or '').upper() for row in published['rows'] if str(row.get('secid') or '').upper()==str(asset.get('ticker') or '').upper()}
                        aliases.discard('')
                        if len(aliases)==1:
                            alias=next(iter(aliases));linked=[dict(row,code=asset['ticker']) for row in self.paid_references if str(row['code']).upper()==alias]
                            reference=last_paid_reference([*self.paid_references,*linked],asset.get('ticker'),today)
                    maturity=_date(asset.get('maturity_date'))
                    future=[r for r in published['rows'] if _date(r['day'])>today and (maturity is None or _date(r['day'])<=maturity)] if published else []
                    if published and reference is None and not floating(asset):reference=offer_reference(asset,published['rows'],published['url'])
                    if closed_entitlements:future=[p for p in future if _date(p.get('record_date')) is not None and _date(p['record_date'])<=today and self.quantity_on(key,_date(p['record_date']))>0]
                    if closed_entitlements and not future:continue
                    if future:
                        known=[]
                        nearest_day=min(payment['day'] for payment in future)
                        for payment in future:
                            reason=None
                            from .coupon_certainty import coupon_certainty
                            certainty,explanation=coupon_certainty(asset,payment,nearest_day)
                            if payment.get('date_estimated'):
                                certainty='estimated';explanation+=' Дата продолжена по периоду купона; это сценарий, не опубликованная выплата.'
                            candidate={**payment,'certainty':certainty,'certainty_note':explanation}
                            # Far floating values in a cached schedule are placeholders for a scenario.
                            if floating(asset) and payment['day']!=nearest_day:candidate['unit']=None
                            entitlement=quantity
                            record=_date(payment.get('record_date'))
                            if record is not None and record<=today:
                                entitlement=self.quantity_on(key,record)
                                if entitlement<=0:reason='Нет положительного остатка на дату реестра: право на выплату не подтверждено'
                                candidate['certainty']='estimated'
                                candidate['certainty_note']+=f' Реестр {record.isoformat()} прошёл. Расчётное количество на дату реестра: {entitlement}; по сохранённым операциям и допущению неизменности после последнего отчёта. Право на выплату требует подтверждения брокером.'
                            projection=project_coupon(asset,candidate,entitlement,reference,self.fx_book)
                            if projection is None:reason='Нужны известная сумма купона на бумагу и/или курс валюты'
                            if reason:
                                self.published_unknown.append({'key':key,'name':asset.get('name') or asset.get('ticker') or 'Актив','day':_date(payment['day']),'account':account,'reason':reason,'source':published['url'],'fetched_at':published['fetched_at']})
                            else:
                                known.append({**candidate,'projection':projection,'certainty':projection['certainty'],'certainty_note':projection['note']})
                        if known:self.forecastable.append(('published',key,asset,quantity,tuple(known),published))
                        if len(known)<len(future):self.issues['Опубликованные даты с неизвестной суммой или неподтверждённым правом']+=len(future)-len(known)
                        continue
                    coupon=_decimal(asset.get('coupon_rub'));frequency=_decimal(asset.get('coupon_frequency'))
                    maturity=_date(asset.get('maturity_date'));coupon_type=str(asset.get('coupon_type') or '').lower()
                    if floating(asset):
                        if reference is None:
                            self.issues['Плавающий купон: нет последней фактической выплаты на бумагу']+=1;continue
                        coupon=Decimal(reference['unit'])
                    elif not any(word in coupon_type for word in ('фикс','пост')):
                        self.issues['Неизвестный тип купона: нужны условия']+=1;continue
                    currency=str(asset.get('currency_type') or '').upper()
                    if not floating(asset) and currency not in ('RUB','SUR'):
                        native=_decimal(asset.get('coupon_currency'))
                        if native is not None and native>0:coupon=native
                        else:
                            self.issues['Валютный купон: нет исходной суммы в валюте']+=1;continue
                    payment_currency=reference['currency'] if floating(asset) else currency
                    if payment_currency not in ('RUB','SUR') and (self.fx_book is None or self.fx_book.convert(Decimal(1),payment_currency) is None):
                        self.issues['Валютный купон: нет сохранённого курса']+=1;continue
                    if coupon is None or coupon<=0 or frequency is None or frequency<=0 or frequency!=frequency.to_integral_value() or 12%int(frequency)!=0:
                        self.issues['Купоны: нет суммы или поддерживаемой частоты']+=1;continue
                    anchors=[r for r in self.history_by_instrument[(kind,identity)] if r.kind=='Купон']
                    if reference is not None and floating(asset):
                        anchors=[SnapshotRow(_date(reference['day']),asset.get('name') or '', 'Купон',account,'received',Decimal(reference['unit']),reference['source'],'Опорная фактическая выплата на бумагу',self.account_ids.get(account),Decimal(reference['unit']))]
                    if not anchors or maturity is None:
                        self.issues['Купоны: нет истории даты, срока погашения или связи счёта']+=1;continue
                    if maturity<=today:
                        self.issues['Срок погашения прошёл, положительный остаток требует сверки']+=1;continue
                    self.forecastable.append(('bond',key,asset,quantity,anchors[-1],int(frequency),maturity,coupon,payment_currency,reference))
                elif kind=='stock':
                    previous_year=_shift(today,-12)
                    dividends=[r for r in history if r.kind=='Дивиденд' and previous_year<r.day<=today]
                    if not dividends:
                        self.issues['Дивиденды: нет связанной истории за последние 12 месяцев']+=1
                        continue
                    valid=[]
                    for payment in dividends:
                        historical=payment.amount/payment.unit_amount if payment.unit_amount else self.quantity_on(key,payment.day)
                        if historical>0:valid.append((payment,historical))
                        else:self.issues['Дивиденды: не определено количество в исторических операциях']+=1
                    if valid:self.forecastable.append(('stock',key,asset,quantity,valid))
                else:self.issues['Фонды: нет опубликованных условий денежных выплат']+=1
            finally:
                reasons=[reason for reason,count in self.issues.items() if count>before[reason]]
                if reasons:self.forecast_exclusions[key]='; '.join(reasons)
        self.accounts=tuple(name for _,name in self.account_catalog)+(('Без связи со счётом',) if any(r.account not in self.account_ids for r in self.history) else ())

    def quantity_on(self,key,day):
        snapshot=self.position_snapshots.get(key[2]) if hasattr(self,'position_snapshots') else None
        if snapshot and day>=snapshot[0]:return snapshot[1].get(key,Decimal(0))
        return sum((quantity for op_day,quantity in self.operations.get(key,()) if op_day<=day),Decimal(0))

    def bank_forecast_quantities(self, bank, account):
        """Match the saved schedule to one instrument in a verified bank account."""
        return {key: match[1] for key, match in self.bank_forecast_matches(bank, account).items()}

    def bank_forecast_matches(self, bank, account):
        from features.portfolio.bank_view import LEDGER_KINDS, quantity
        scope = {entry['id'] for entry in bank.selected(account)}
        claims = defaultdict(list)
        for _, key, asset, old_quantity, *_ in self.forecastable:
            kind, _, name = key
            local = self.account_ids.get(name)
            remote = bank.ledger_key(local)
            if local is None or remote not in scope or old_quantity <= 0:
                continue
            codes = {str(asset.get(field) or '').strip().upper()
                     for field in ('ticker', 'isin', '_verified_isin', 'figi', 'instrument_uid')} - {''}
            candidates = [
                position for _, position in bank.position_records(remote, LEDGER_KINDS[kind])
                if codes.intersection(str(position.get(field) or '').strip().upper()
                                      for field in ('ticker', 'figi', 'instrumentUid'))
            ]
            if len(candidates) != 1:
                continue
            position = candidates[0]
            identity = position.get('instrumentUid') or position.get('figi') or position.get('ticker')
            count = quantity(position.get('quantity'))
            if identity and count is not None and count > 0:
                claims[(remote, identity)].append((key, (identity, count)))
        return dict(entries[0] for entries in claims.values() if len(entries) == 1)

    def bank_outlook(self, bank, account, year, groups, *, as_of=None, include_due=False):
        from features.portfolio.bank_view import quantity
        from features.portfolio.instrument_terms import scheduled_coupons

        today = as_of or self.today
        holdings = {}
        for entry, position in bank.position_records(account, None):
            uid = position.get('instrumentUid')
            if uid:
                holdings[entry['id'], uid] = (entry['name'], position)
        confirmed = {}
        for (remote, uid), (account_name, position) in holdings.items():
            schedule = bank.snapshots[remote].get('payout_schedules', {}).get(uid, {})
            count = quantity(position.get('quantity'))
            if count is None or count <= 0 or position.get('instrumentType') not in ('bond', 'share', 'etf'):
                continue
            payout = 'Купон' if position.get('instrumentType') == 'bond' else 'Дивиденд'
            name = bank.instrument_name(position.get('ticker'), position.get('figi'), groups)
            reference = getattr(bank, 'security_reference', {}).get(uid, {})
            events = scheduled_coupons(schedule, reference) if payout == 'Купон' else schedule.get('events', ())
            for payment, currency, one, fix in events:
                day = date.fromisoformat(payment)
                if day.year != year or (day < today and not include_due):
                    continue
                per_unit = Decimal(one) if one is not None else None
                record_day = date.fromisoformat(fix) if fix else None
                paid_count = (bank.payout_record_quantity(remote, position, record_day)
                              if record_day and record_day <= today else count)
                if paid_count == 0:
                    continue
                amount = per_unit * paid_count if per_unit is not None and paid_count is not None else None
                basis = ('Количество на дату реестра подтверждено движениями счёта.' if record_day and record_day <= today
                         else 'Текущий остаток × сумма на бумагу.')
                if paid_count is None:
                    basis = 'Количество на дату реестра не подтверждено. Сумма указана только на одну бумагу.'
                if per_unit is None:
                    basis = 'Т-Банк пока не сообщил сумму выплаты.'
                confirmed[remote, uid, day, payout] = SnapshotRow(
                    day, name, payout, account_name, 'announced', amount, 'График выплат Т-Банка',
                    f'{basis} Дата реестра {fix or "не указана"}.',
                    remote, per_unit, currency=currency, bank_instrument=uid, scheduled_day=day,
                    eligible_quantity=paid_count)
        return list(confirmed.values())

    def bank_principal_outlook(self, bank, account, year, groups):
        from features.portfolio.bank_view import quantity

        rows = {}
        for entry, position in bank.position_records(account, 'bond'):
            uid = position.get('instrumentUid')
            count = quantity(position.get('quantity'))
            if not uid or count is None or count <= 0:
                continue
            remote = entry['id']
            schedule = bank.snapshots[remote].get('payout_schedules', {}).get(uid, {})
            name = bank.instrument_name(position.get('ticker'), position.get('figi'), groups)
            for payment, kind, currency, one, fix in schedule.get('principal_events', ()):
                day = date.fromisoformat(payment)
                if day.year != year or day < self.today:
                    continue
                record = date.fromisoformat(fix) if fix else None
                eligible = (bank.payout_record_quantity(remote, position, record)
                            if record and record <= self.today else count)
                if eligible == 0:
                    continue
                per_unit = Decimal(one) if one is not None else None
                total = per_unit * eligible if per_unit is not None and eligible is not None else None
                rows[remote, uid, day, kind] = SnapshotRow(
                    day, name, kind, entry['name'], 'principal', total, 'События по облигациям Т-Банка',
                    'Дата выплаты из графика Т-Банка. Сумма зависит от количества бумаг на дату реестра.',
                    remote, per_unit, currency=currency, bank_instrument=uid, scheduled_day=day,
                    eligible_quantity=eligible)
        return list(rows.values())

    def bank_payment_timeline(self, bank, account, year, groups, *, as_of=None):
        from features.portfolio.bank_view import PAYOUTS

        today = as_of or self.today
        aliases = defaultdict(set)
        for _, snap in bank.observed(account):
            for row in (*snap.get('portfolio', {}).get('positions', ()), *snap.get('operations', ())):
                if row.get('figi') and row.get('instrumentUid'):
                    aliases[row['figi']].add(row['instrumentUid'])
        tickers = bank.position_tickers(account)
        operations = []
        end = date(year + 1, 1, 1) + timedelta(days=PAYOUT_MATCH_DAYS)
        for day, entry, kind, currency, value, event in bank.event_records(
                account, PAYOUTS, date(year, 1, 1) - timedelta(days=PAYOUT_MATCH_DAYS),
                states=('OPERATION_STATE_EXECUTED', 'OPERATION_STATE_PROGRESS')):
            if day > end:
                continue
            figi, uid = event.get('figi'), event.get('instrumentUid')
            equivalents = aliases.get(figi, ())
            identity = uid or (next(iter(equivalents)) if len(equivalents) == 1 else figi)
            ticker = event.get('ticker') or tickers.get(identity)
            status = 'received' if event['state'] == 'OPERATION_STATE_EXECUTED' else 'waiting'
            note = 'Сумма зачисления по операции Т-Банка.' if status == 'received' else 'Брокер ещё исполняет операцию.'
            if event.get('type') == 'OPERATION_TYPE_DIV_EXT':
                note += ' Дивиденды перечисляются на карту.'
            operations.append(SnapshotRow(
                day, bank.instrument_name(ticker, figi, groups), kind, entry['name'], status,
                value, 'Т-Банк', note, entry['id'], payment_id=event.get('id'),
                currency=currency, bank_instrument=identity))
        scheduled = [row for requested in (year - 1, year, year + 1)
                     for row in self.bank_outlook(bank, account, requested, groups, as_of=today, include_due=True)
                     if date(year, 1, 1) - timedelta(days=PAYOUT_MATCH_DAYS) <= row.day <= end]
        return [row for row in reconcile_payouts(scheduled, operations, today) if row.day.year == year]

    def rows_for_year(self,year,*,quantities=None):
        if quantities is None and year in self._cache:return self._cache[year]
        rows=[r for r in self.history if r.day.year==year] if quantities is None else []
        for entry in self.forecastable:
            asset_kind,key,asset,quantity=entry[:4];account=key[2]
            if quantities is not None:
                quantity=quantities.get(key)
                if quantity is None:continue
            name=asset.get('name') or asset.get('ticker') or 'Актив'
            if asset_kind=='published':
                for payment in entry[4]:
                    day=_date(payment['day'])
                    if day.year!=year:continue
                    projection=payment['projection'];unit=projection['unit'];source=entry[5]
                    amount=projection['amount'];certainty=payment['certainty']
                    if quantities is not None:
                        record = _date(payment.get('record_date'))
                        if record is not None and record <= self.today:
                            # Today's holdings cannot establish the right at a past record date.
                            continue
                        amount=amount/entry[3]*quantity
                    rows.append(SnapshotRow(day,name,'Купон',account,certainty,amount,
                        source['url']+'; получено '+source['fetched_at'],
                        payment['certainty_note']+' Источник графика: '+source.get('provider','MOEX')+'. Сумма на бумагу × расчётное количество. Дата по графику, фактическое зачисление может быть позже. Состав портфеля предполагается неизменным до реестра. Дата реестра: '+(payment.get('record_date') or 'не опубликована')+'. Налог не вычтен.',self.account_ids.get(account),unit,asset_type=key[0],asset_id=key[1]))
            elif asset_kind=='bond':
                anchor,frequency,maturity,coupon,currency,reference=entry[4:]
                months=12//frequency
                first=max(1,((year-anchor.day.year)*12-anchor.day.month+1)//months-1)
                for count in range(first,first+12//months+5):
                    day=_shift(anchor.day,count*months)
                    if day.year!=year or day<=self.today or day>maturity:continue
                    from .coupon_certainty import coupon_certainty
                    from .coupon_projection import project_coupon,floating
                    _,boundary_note=coupon_certainty(asset,{'day':day.isoformat(),'unit':str(coupon)},day.isoformat())
                    projected=project_coupon(asset,dict(day=day.isoformat(),unit=None if floating(asset) else str(coupon),currency=currency,certainty='estimated',certainty_note=boundary_note),quantity,reference,self.fx_book)
                    if projected is None:continue
                    amount=projected['amount']
                    rows.append(SnapshotRow(day,name,'Купон',account,'estimated',amount,
                        f'legacy:bonds:{key[1]};'+anchor.source_ref,
                        projected['note']+' Оценка купона × последний доступный остаток. Дата продолжает ритм последней записи; это не опубликованный график. Купон и состав портфеля считаются неизменными, прогноз ограничен сроком погашения. Налог неизвестен.',self.account_ids.get(account),asset_type=key[0],asset_id=key[1]))
            else:
                for payment,historical in entry[4]:
                    if payment.amount<=0:continue
                    day=date(year,payment.day.month,min(payment.day.day,monthrange(year,payment.day.month)[1]))
                    if day<=self.today:continue
                    with localcontext() as context:
                        context.prec=34;amount=payment.amount/historical*quantity
                    rows.append(SnapshotRow(day,name,'Дивиденд',account,'estimated',amount,payment.source_ref,
                        'Оценка по выплате прошлого года на одну бумагу × текущий остаток. При наличии отчёта используется выплата на бумагу из отчёта; иначе количество на дату выплаты из старого учёта. Будущие размер и день не подтверждены. Без роста дивиденда; налог неизвестен.',self.account_ids.get(account),asset_type=key[0],asset_id=key[1]))
        result=tuple(sorted(rows,key=lambda r:r.day))
        if quantities is None:self._cache[year]=result
        return result

    def coverage_text(self):
        last=max((r.day for r in self.history),default=None)
        lines=['Последняя запись выплаты в базе: '+(last.strftime('%d.%m.%Y') if last else 'нет записей')+'. Это дата записи, не подтверждённая граница полного покрытия.', 'Расчёт по сохранённой базе и локальным справочникам. Остатки не означают успешную онлайн-синхронизацию с брокером.',
            'Выплаты с источником XLSX подтверждены отчётом; оставшаяся история старого учёта не сверена. Валюта старых выплат отдельно не хранилась.',
            'Прогноз частичный: даты и суммы оценочные, состав активов и купоны считаются неизменными.',
            'Процент выплат опирается на стоимость выбранных счетов на последнюю успешную синхронизацию. Пока нет согласованного среза позиций, денег, цен и валют. Налоговые операции отчётов сохранены отдельно, но ещё не распределены по выплатам; итог после налога не рассчитан.']
        if self.fx_book:
            lines.insert(0,'Валютные прогнозы: курс ЦБ на '+self.fx_book.effective_date.isoformat()+'. Рублёвая сумма будущей выплаты оценочная; полученные рублёвые суммы не пересчитываются.')
        if self.paid_references:
            lines.insert(0,'Плавающие купоны: последний фактически выплаченный купон на бумагу по точному коду × текущий остаток. Даты без опубликованного графика продолжают ритм выплат и являются оценкой.')
        if self.statement_sources:
            end=max(date.fromisoformat(r['end']) for r in self.statement_sources)
            lines.insert(0,'Фактические выплаты и остатки загружены из брокерских отчётов по '+end.strftime('%d.%m.%Y')+'. Привязка папки «Облигационный счет» к существующему счёту «Основной» в этом снимке предварительная и требует проверки владельцем. После этой даты состав портфеля условно неизменен. Налоги сохранены отдельно; погашение номинала не включено в доход. Неизвестные условия будущих выплат не выдумываются.')
        if self.published_coupon_cache:
            fetched=max(item['fetched_at'] for item in self.published_coupon_cache.values())
            providers=', '.join(sorted({item.get('provider','MOEX') for item in self.published_coupon_cache.values()}))
            lines.insert(0,'Публичные графики и сценарии ('+providers+') сохранены в снимке. Последняя загрузка: '+fetched+'. Неизвестные суммы не входят в итог дохода. Известные суммы применены к сценарию неизменного состава портфеля, а не гарантированному праву на получение.')
        for missing in self.unmatched_positions:lines.insert(0,'В отчёте есть позиция без связи с портфелем: '+missing['name']+' · '+missing['quantity']+' бумаг на '+missing['through']+'. Оценка всего портфеля требует сверки.')
        if getattr(self,'valuation_bases',None):
            lines=[line for line in lines if not line.startswith('Процент выплат опирается')]
            lines.insert(0,'Процент выплат — оценочный: доход периода до налога / сохранённая оценка всего портфеля выбранных счетов и денежных остатков. Не общая инвестиционная доходность; без годового пересчёта. Даты котировок и денег различаются и указаны в пояснении к проценту.')
        lines.extend(f'{reason}: {count}' for reason,count in sorted(self.issues.items()))
        return '\n\n'.join(lines)
