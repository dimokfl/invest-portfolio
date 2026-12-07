"""Read-only report projections. Financial metrics come from existing contracts."""
from collections import defaultdict
from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal
from functools import lru_cache
from pathlib import Path
import json,re,hashlib
from .read_model import KINDS, aggregate, number
from .dossier import full_type, position_metrics
from .bank_view import (CLASSES as BANK_CLASSES, EVENT_TYPES, FUNDING, LEDGER_KINDS, MARGIN_TYPES, PAYOUTS,
                        bank_money, position_valuation, quantity)
from .security_reference import DIVIDEND_NONE, DIVIDEND_UNCHECKED, coupon_type_labels, dividend_status
from .compact import lifetime_result, operation_metrics, scoped_payments
from features.issuer_directory import bundled_lookup

ZERO=Decimal(0)
CASH_CLASS = 'Деньги на счёте'
POSITION_REPORTS = frozenset(('assets', 'currency', 'accounts', 'concentration', 'dividends',
                              'bondtype', 'coupon', 'amortization', 'offers'))
# Exact public issue cards for positions absent from the saved instrument directory.
VERIFIED_BOND_ISSUES = {
    'SIBN6P3': ('Газпром нефть 006Р-03', 'USD', 'https://spbexchange.ru/about/news/955eb3a4-aa57-4572-bd64-103925e53742/'),
    'RU000A10B3Q2': ('Биннофарм Групп 001Р-05', 'RUB', 'https://e-disclosure.azipi.ru/messages/4587669/'),
    'RU000A10GDN2': ('Софтлайн 002Р-03', 'RUB', 'https://www.moex.com/ru/listing/securities-cards.aspx?code=RU000A10GDN2'),
    'RU000A10FX26': ('Фабрика ПО 001Р-02', 'RUB', 'https://www.moex.com/ru/listing/securities-cards.aspx?code=RU000A10FX26'),
}
BANK_FACT_REPORTS = {
    'funding': {key: label for key, label in EVENT_TYPES.items() if label in FUNDING},
    'margin': MARGIN_TYPES,
    'planfact': {key: label for key, label in EVENT_TYPES.items() if label in PAYOUTS},
    'dividends': {key: label for key, label in EVENT_TYPES.items() if label == 'Дивиденд'},
    'fees': {
        'OPERATION_TYPE_BROKER_FEE': 'Торговые комиссии',
        'OPERATION_TYPE_SERVICE_FEE': 'Обслуживание',
        'OPERATION_TYPE_MARGIN_FEE': 'Маржинальное финансирование',
        'OPERATION_TYPE_SUCCESS_FEE': 'Вознаграждение за результат',
        'OPERATION_TYPE_TRACK_MFEE': 'Комиссия за автоследование',
        'OPERATION_TYPE_TRACK_PFEE': 'Вознаграждение за результат автоследования',
        'OPERATION_TYPE_ADVICE_FEE': 'Инвестиционные рекомендации',
        'OPERATION_TYPE_CASH_FEE': 'Денежные операции',
        'OPERATION_TYPE_OUT_FEE': 'Вывод валюты',
        'OPERATION_TYPE_OUTPUT_PENALTY': 'Вывод средств',
        'OPERATION_TYPE_OVER_COM': 'Комиссия овернайта',
        'OPERATION_TYPE_OUT_STAMP_DUTY': 'Гербовый сбор',
        'OPERATION_TYPE_OTHER_FEE': 'Прочие комиссии',
    },
    'taxes': {
        'OPERATION_TYPE_' + code: label
        for codes, label in (
            (('TAX', 'TAX_PROGRESSIVE'), 'Налог'),
            (('BOND_TAX', 'BOND_TAX_PROGRESSIVE'), 'Налог на купоны'),
            (('DIVIDEND_TAX', 'DIVIDEND_TAX_PROGRESSIVE'), 'Налог на дивиденды'),
            (('BENEFIT_TAX', 'BENEFIT_TAX_PROGRESSIVE'), 'Налог на материальную выгоду'),
            (('TAX_CORRECTION', 'TAX_CORRECTION_PROGRESSIVE', 'TAX_CORRECTION_COUPON'), 'Корректировка налога'),
            (('TAX_REPO', 'TAX_REPO_PROGRESSIVE', 'TAX_REPO_HOLD', 'TAX_REPO_HOLD_PROGRESSIVE'), 'Налог по РЕПО'),
            (('TAX_REPO_REFUND', 'TAX_REPO_REFUND_PROGRESSIVE'), 'Возврат налога по РЕПО'),
        )
        for code in codes
    },
}
CATALOG=(
 ('assets','Структура · распределение по активам'),
 ('currency','Структура · распределение по валютам'),
 ('accounts','Структура · распределение по счетам'),
 ('amortization','Облигации · амортизация'),
 ('offers','Облигации · оферты'),
 ('coupon','Облигации · тип купона'),
 ('bondtype','Облигации · тип облигации'),
 ('dividends','Акции · дивиденды'),
 ('result','Результат · инструменты и компоненты'),
 ('best','Торговля · лучшие результаты'),
 ('worst','Торговля · худшие результаты'),
 ('archive','Торговля · архивные бумаги'),
 ('growth','История · динамика портфеля'),
 ('concentration','Концентрация · эмитенты и отрасли'),
 ('planfact','Доход · план и факт поступлений'),
 ('funding','Деньги · пополнения и выводы'),
 ('margin','Фьючерсы · вариационная маржа'),
 ('fees','Расходы · комиссии'),
 ('taxes','Расходы · фактические налоги'),
)
SLICES={
 'assets':('Классы активов','Подробно','Укрупнённо','Общее','Бумаги'),
 'bondtype':('Распределение','Эмитенты','Выпуски','Счета'),
 'dividends':('Распределение','Выплаты за период'),
 'result':('Результат операций',),
 'margin':('Общий итог','По инструментам'),
 'archive':('Бумаги','Закрытые циклы'),
 'concentration':('Эмитенты','Группы компаний · контроль','Группы компаний · связи','Отрасли'),
 'growth':('Стоимость покупки остатка','Пополнения и выводы'),
 'planfact':('По периодам','По инструментам'),
}

@dataclass
class Entry:
    group: str
    name: str
    account: str
    amount: Decimal|None
    unit: str='RUB'
    day: str=''
    source: str=''
    note: str=''
    identity: tuple|None=None
    detail_amount: Decimal|None=None
    detail_label: str=''
    change: Decimal|None=None
    cost_basis: Decimal|None=None
    count: Decimal|None=None
    ticker: str=''
    event_kind: str=''
    asset_kind: str=''
    next_event: str=''

@dataclass
class Report:
    entries: list=field(default_factory=list)
    note: str=''
    chart: str='donut'
    selection: str=''
    distinct_instruments: bool = False
    source_incomplete: bool = False
    shares_supported: bool = True
    include_unconverted_in_rub: bool = False
    purchase_result: bool = False

    def groups(self,unit):
        groups={}
        for entry in self.entries:
            in_currency = entry.unit == unit
            if not in_currency and not (unit == 'RUB' and self.include_unconverted_in_rub):
                continue
            key = entry.identity if self.distinct_instruments and entry.identity is not None else entry.group
            item=groups.setdefault(key,dict(name=entry.group,amount=None,unknown=0,entries=[]))
            item['entries'].append(entry)
            if entry.amount is None or not in_currency:item['unknown']+=1
            else:item['amount']=(item['amount'] if item['amount'] is not None else ZERO)+entry.amount
        result=list(groups.values())
        if self.selection:
            for item in result:
                if item['unknown']:
                    item['partial_amount']=item['amount'];item['amount']=None
                    item['name']+=' · результат неполный'
        if self.selection=='positive':result=[g for g in result if g['unknown'] or g['amount'] is None or g['amount']>0]
        elif self.selection=='negative':result=[g for g in result if g['unknown'] or g['amount'] is None or g['amount']<0]
        return result


@dataclass(frozen=True)
class SavedCashFact:
    day: date
    name: str
    account: str
    amount: Decimal
    currency: str | None
    source_ref: str
    note: str


def saved_cash_facts(snapshot, category):
    """Read recorded cache facts with the old journal's sign convention."""
    accounts = dict(snapshot.account_catalog)
    sources = [
        (run['account_id'], run['path'], row, -1 if category == 'tax' else 1)
        for run in snapshot.statement_sources
        for row in run['records'].get(category, ())
    ]
    sources.extend(
        (account, 'Т-Инвестиции API', row, 1)
        for account, key, row in getattr(snapshot, 'api_cash', ()) if key == category
    )
    facts = []
    for account, source, row, sign in sources:
        value = number(row.get('amount'))
        try:
            day = date.fromisoformat(row.get('day', ''))
        except (TypeError, ValueError):
            continue
        if account in accounts and value is not None and value != ZERO and day <= snapshot.today:
            facts.append(SavedCashFact(
                day, row.get('isin') or '', accounts[account], value * sign,
                row.get('currency') or None, f"{source} · {row.get('evidence', '')}",
                row.get('operation') or '',
            ))
    return tuple(facts)

def in_period(day,year):
    if year is None:return True
    try:return date.fromisoformat(str(day)[:10]).year==year
    except ValueError:return False

def reference(raw):
    return bundled_lookup(str(raw.get('ticker') or raw.get('isin') or '')) or {}

def issuer(raw):
    return str(raw.get('issuer') or raw.get('issuer_name') or reference(raw).get('title') or 'Эмитент не подтверждён')

@lru_cache(maxsize=8)
def saved_classification(directory):
    """Recover approved labels only, never the old snapshot's monetary values."""
    if not directory:return {}
    folder=Path(directory)/'report-library';path=folder/'concentration-owner.html'
    try:
        data=path.read_bytes()
        if len(data)>5_000_000:return {}
        manifest=json.loads((folder/'manifest.json').read_text(encoding='utf-8'))
        proof=next(r for r in manifest['files'] if r['name']==path.name)
        if hashlib.sha256(data).hexdigest()!=proof['sha256']:return {}
        html=data.decode('utf-8-sig')
        def block(name):
            match=re.search(r'<script[^>]*data-'+name+r'[^>]*>(.*?)</script>',html,re.S)
            return json.loads(match.group(1)) if match else []
        refs=block('references');positions=block('positions')
        if not isinstance(refs,list) or not isinstance(positions,list):return {}
        by_name={};by_position={}
        for ref in refs:
            for key in ('source_full_name','display_name'):
                name=ref.get(key)
                if name:
                    if name in by_name and by_name[name]!=ref:by_name[name]=None
                    else:by_name[name]=ref
        for position in positions:
            name=position.get('name');ref=by_name.get(position.get('issuer'))
            if not name or not ref:continue
            if name in by_position and by_position[name]!=ref:by_position[name]=None
            else:by_position[name]=ref
        return dict(issuers=by_name,positions=by_position)
    except (OSError,ValueError,KeyError,TypeError,StopIteration):return {}

def classification(model,row,raw):
    path=getattr(model,'path',None)
    saved=saved_classification(str(Path(path).parent) if path else '')
    return saved.get('positions',{}).get(row['name']) or saved.get('issuers',{}).get(issuer(raw)) or {}

def truth(value):
    if value is True or value==1 or str(value).strip().casefold() in ('да','yes','true','1'):return 'Есть'
    if value is False or value==0 or str(value).strip().casefold() in ('нет','no','false','0'):return 'Нет'
    return 'Нет данных'


def bond_offer_status(reference, candidates):
    if reference.get('call'):
        return 'С офертой'
    explicit = {truth(raw['offer']) for raw in candidates if raw.get('offer') not in (None, '')}
    if explicit == {'Есть'}:
        return 'С офертой'
    if explicit == {'Нет'}:
        return 'Без оферты'
    if reference.get('bond_checked'):
        return 'Без даты оферты'
    return 'Оферта не проверена'


BANK_SECTORS = {
    'energy': 'Энергетика', 'financial': 'Финансы', 'it': 'Информационные технологии',
    'materials': 'Сырьё и материалы', 'industrials': 'Промышленность',
    'consumer': 'Потребительский сектор', 'health_care': 'Здравоохранение',
    'telecom': 'Телекоммуникации', 'utilities': 'Коммунальные услуги',
    'real_estate': 'Недвижимость', 'government': 'Государственный сектор',
    'oil_and_gas': 'Нефть и газ', 'transport': 'Транспорт',
}

def parts(model,kind,account,state='all'):
    for row in model.select(kind,account,state,''):
        for leg in row['legs']:
            part={**row,**aggregate([leg]),'legs':[leg],'detail_legs':[leg],
                  'account_scope':leg['account_id'],'raw_records':[leg['raw']]}
            yield part,leg

def native_currency(row,leg):
    raw=leg['raw']
    return str(raw.get('currency_type') or raw.get('currency') or leg.get('unit') or 'Валюта не указана')


def asset_bond_group(slice_name, unit, raw):
    code = (unit or '').strip().upper()
    code = 'RUB' if code in ('SUR', 'RUR') else code
    label = 'Облигации' + (' ' + code if len(code) == 3 and code.isascii() and code.isalpha() else '')
    if slice_name == 'Подробно':
        kind = full_type('bond_type', raw.get('bond_type'))
        suffix = {'Корпоративный': 'корп.', 'Государственный': 'гос.', 'Муниципальный': 'мун.'}.get(kind)
        if suffix:
            label += ' · ' + suffix
    return label


def bank_fact_report(dataset, model, key, *, account, kind, year, slice_name, as_of=None):
    labels = BANK_FACT_REPORTS[key]
    complete = dataset.complete_history(account)
    by_contract = key == 'margin' and slice_name == 'По инструментам'
    by_payout_paper = key == 'planfact' and slice_name == 'По инструментам'
    report = Report(chart='bars', shares_supported=False, source_incomplete=not complete,
                    distinct_instruments=by_contract or by_payout_paper)
    report.note = 'Исполненные операции Т-Банка. Суммы показаны в валюте проводки.'
    if not complete:
        report.note += ' Доступна часть истории.'
    if key == 'planfact':
        report.note += ' Доступен факт выплат. Архива прошлых планов в этом источнике нет.'
    tickers = dataset.position_tickers(account)
    payout_type = {'bond': 'Купон', 'stock': 'Дивиденд'}.get(kind) if key == 'planfact' else None
    categories = (payout_type,) if payout_type else set(labels.values())
    operations = [row for row in dataset.event_records(
        account, categories, date(year, 1, 1) if year else None, event_types=labels)
        if (not year or row[0].year == year) and (not as_of or row[0] <= as_of)]
    payout_aliases = defaultdict(set)
    if by_payout_paper:
        for snapshot in getattr(dataset, 'snapshots', {}).values():
            for section in (snapshot.get('operations', ()), snapshot.get('portfolio', {}).get('positions', ())):
                for row in section:
                    if row.get('figi') and row.get('instrumentUid'):
                        payout_aliases[row['figi']].add(row['instrumentUid'])
        for *_, event in operations:
            if event.get('figi') and event.get('instrumentUid'):
                payout_aliases[event['figi']].add(event['instrumentUid'])
        report.note += ' Доля бумаги считается в валюте выплаты по всем бумагам выбранного счёта, периода и вида выплат.'
    references = getattr(dataset, 'security_reference', {})
    for day, account_row, category, unit, value, event in operations:
        if key == 'margin' and value is not None:
            children = [(child, *bank_money(child.get('payment'))) for child in event.get('childOperations') or ()]
            if (children and all(child.get('instrumentUid') and currency == unit and payment is not None
                                 for child, currency, payment in children)
                    and sum((payment for _, _, payment in children), ZERO) == value):
                for child, _, payment in children:
                    uid = child['instrumentUid']
                    spec = dataset.snapshots[account_row['id']].get('derivative_specs', {}).get(uid, {})
                    ticker = spec.get('ticker') or tickers.get(uid) or child.get('ticker') or ''
                    name = spec.get('name') or ticker or 'Фьючерс без названия'
                    report.entries.append(Entry(name if by_contract else category, name, account_row['name'],
                                                payment, unit or 'Валюта не указана', day.isoformat(), 'Операции Т-Банка',
                                                note='Разбивка клиринговой проводки по контрактам.',
                                                identity=('future', uid), ticker=ticker, event_kind=category))
                continue
        figi, uid = event.get('figi'), event.get('instrumentUid')
        if by_payout_paper and not uid and len(payout_aliases[figi]) == 1:
            uid = next(iter(payout_aliases[figi]))
        reference = references.get(uid, {}) if by_payout_paper else {}
        ticker = reference.get('ticker') or event.get('ticker') or tickers.get(uid)
        name = reference.get('name') or (
            dataset.instrument_name(ticker, figi, getattr(model, 'groups', ())) if ticker or figi else category)
        identity = None
        if by_payout_paper:
            identity = ('uid', uid) if uid else ('figi', figi) if figi and not payout_aliases[figi] else None
            if identity is None:
                name = 'Без привязки к бумаге'
        if key == 'margin':
            spec = dataset.snapshots[account_row['id']].get('derivative_specs', {}).get(uid, {})
            ticker = spec.get('ticker') or ticker or ''
            name = spec.get('name') or (name if ticker or figi else 'Без привязки к контракту')
            identity = ('future', uid or figi or ticker or 'unassigned')
        group = (payout_group(day.isoformat(), year, slice_name, name) if key == 'planfact'
                 else name if key == 'dividends' or by_contract else category)
        if by_payout_paper and identity and ticker and ticker.casefold() != name.casefold():
            group = f'{name} · {ticker}'
        report.entries.append(Entry(group, name, account_row['name'], value,
                                    unit or 'Валюта не указана', day.isoformat(), 'Операции Т-Банка',
                                    note=category, identity=identity, ticker=ticker or '', event_kind=category))
    return report


def payout_share_basis(entries):
    """Use observed cash receipts only, with an independent basis per currency."""
    totals = defaultdict(lambda: ZERO)
    incomplete = set()
    for entry in entries:
        if len(entry.unit) != 3 or entry.identity is None or entry.amount is None or entry.amount < ZERO:
            incomplete.add(entry.unit)
        else:
            totals[entry.unit] += entry.amount
    return {unit: amount for unit, amount in totals.items() if amount > ZERO and unit not in incomplete}


def bank_asset_report(dataset, model, *, account, kind, pricing, slice_name, report_key='assets'):
    """Use only amounts and identities supported by the published bank snapshots."""
    papers = report_key == 'assets' and slice_name == 'Бумаги'
    class_totals = report_key == 'assets' and not papers and slice_name in ('Классы активов', 'Общее') and pricing == 'value'
    selected = dataset.selected(account)
    snapshots = {entry['id']: snapshot for entry, snapshot in dataset.observed(account)}
    report = Report(distinct_instruments=papers, source_incomplete=len(selected) != len(snapshots),
                    shares_supported=not (class_totals and kind == 'all'), include_unconverted_in_rub=True,
                    purchase_result=pricing == 'cost')
    report.note = dataset.snapshot_label(account) + '. Оценки в других валютах доступны в деталях и по фильтру валюты.'
    if pricing == 'cost':
        report.note += ' Стоимость покупки относится к открытому остатку.'
    if papers:
        report.note += ' Фьючерсная экспозиция указана отдельно и не входит в оценку бумаг.'
    elif class_totals:
        report.note += ' Оценки классов приведены как в снимке банка. Показатели срочных классов имеют собственную методику.'

    bank_kind = LEDGER_KINDS.get(kind)
    if report_key in ('bondtype', 'coupon', 'amortization', 'offers'):
        bank_kind = 'bond'
    elif report_key == 'dividends':
        bank_kind = 'share'
    evidence_ids = set()
    dividend_dates_by_uid = defaultdict(set)
    dividend_dates_by_figi = defaultdict(set)
    if report_key in ('amortization', 'dividends'):
        for snapshot in snapshots.values():
            for event in snapshot.get('operations', ()):
                if event.get('state') != 'OPERATION_STATE_EXECUTED':
                    continue
                event_type = event.get('type')
                uid, figi = event.get('instrumentUid'), event.get('figi')
                if report_key == 'amortization' and event_type == 'OPERATION_TYPE_BOND_REPAYMENT':
                    evidence_ids.update(identity for identity in (uid, figi) if identity)
                elif report_key == 'dividends' and event_type in ('OPERATION_TYPE_DIVIDEND', 'OPERATION_TYPE_DIV_EXT'):
                    day = str(event.get('date', ''))[:10]
                    if day and uid:
                        dividend_dates_by_uid[uid].add(day)
                    if day and figi:
                        dividend_dates_by_figi[figi].add(day)
    references = getattr(dataset, 'security_reference', {})
    as_of = date.today()
    ledger_groups = getattr(model, 'groups', ())
    if class_totals and kind != 'cash':
        for bank_account in selected:
            data = snapshots.get(bank_account['id'], {})
            portfolio = data.get('portfolio', {})
            present_types = {position.get('instrumentType') for position in portfolio.get('positions', ())
                             if quantity(position.get('quantity')) != ZERO}
            for instrument_type, (label, field_name) in BANK_CLASSES.items():
                if instrument_type == 'currency' or (bank_kind and bank_kind != instrument_type):
                    continue
                if field_name not in portfolio and instrument_type not in present_types:
                    continue
                unit, value = bank_money(portfolio.get(field_name))
                if value == ZERO and instrument_type not in present_types:
                    continue
                report.entries.append(Entry(label, label, bank_account['name'], value, unit or 'RUB',
                                            day=str(data.get('fetched_at') or ''), source='Снимок Т-Банка'))
    elif kind != 'cash':
        tickers = dataset.position_tickers(account)
        bonds_by_id = defaultdict(list)
        for group in ledger_groups:
            if group['kind'] == 'bond':
                for raw in group['raw_records']:
                    for field in ('ticker', 'isin', 'figi', 'instrument_uid'):
                        if raw.get(field):
                            bonds_by_id[str(raw[field]).upper()].append(raw)
        for index, (bank_account, position) in enumerate(dataset.position_records(account, bank_kind)):
            instrument_type = position.get('instrumentType')
            if instrument_type == 'currency' or quantity(position.get('quantity')) == ZERO:
                continue
            uid, figi = position.get('instrumentUid'), position.get('figi')
            ticker = position.get('ticker') or tickers.get(uid) or figi
            name = dataset.instrument_name(ticker, figi or uid, ledger_groups)
            snapshot = snapshots[bank_account['id']]
            spec = snapshot.get('derivative_specs', {}).get(uid, {})
            reference_info = references.get(uid, {})
            name = spec.get('name') or reference_info.get('name') or name
            count = quantity(position.get('quantity'))
            ids = {str(value).upper() for value in (ticker, figi, uid) if value}
            candidates = [raw for identity in ids for raw in bonds_by_id.get(identity, ())]
            verified = next((VERIFIED_BOND_ISSUES[identity] for identity in sorted(ids)
                             if identity in VERIFIED_BOND_ISSUES), None) if instrument_type == 'bond' else None
            directory = next((row for identity in (reference_info.get('isin'), ticker, figi)
                              if identity and (row := bundled_lookup(identity))), {})
            issuer_title = ('ПАО «Газпром нефть»' if {'SIBN6P3', 'RU000A10CLW5'} & ids
                            else directory.get('title') or (issuer(candidates[0]) if candidates else ''))
            nominal_unit = reference_info.get('nominal_unit') or (verified[1] if verified else None)
            is_federal = (any(re.fullmatch(r'SU\d{5}RMFS\w*', identity)
                              for identity in (*ids, str(reference_info.get('ticker', '')).upper()))
                          or issuer_title.casefold().strip() in (
                              'министерство финансов российской федерации', 'минфин россии'))
            bond_type_hint = ('Государственный' if is_federal
                              else 'Корпоративный' if verified or re.search(
                                  r'(^|\s)(ПАО|АО|ООО|ПУБЛИЧНОЕ АКЦИОНЕРНОЕ ОБЩЕСТВО|АКЦИОНЕРНОЕ ОБЩЕСТВО|ОБЩЕСТВО С ОГРАНИЧЕННОЙ ОТВЕТСТВЕННОСТЬЮ)(\s|$)',
                                  issuer_title, re.I) else None)
            if instrument_type in ('share', 'etf') and not issuer_title:
                issuer_title = name if name.upper() not in ids else ''
            if verified and name in ids:
                name = verified[0]
            if directory.get('name') and str(name).upper() in ids:
                name = directory['name']
            mark = 'averagePositionPrice' if pricing == 'cost' else 'currentPrice'
            unit, _ = bank_money(position.get(mark))
            current, cost, change, _ = position_valuation(position)
            value = cost if pricing == 'cost' else current
            notes = f'Карточка выпуска: {verified[2]}' if verified else ''
            detail_amount, detail_label = None, ''
            next_event = ''
            if instrument_type == 'futures':
                value = None
                points, entry_points, current_exposure, entry_exposure, _ = dataset.futures_quote(bank_account['id'], position)
                exposure = entry_exposure if pricing == 'cost' else current_exposure
                if exposure is not None:
                    count = quantity(position.get('quantity'))
                    detail_amount = exposure if count > ZERO else -exposure
                    detail_label = 'Экспозиция при входе' if pricing == 'cost' else 'Экспозиция'
                    unit = 'RUB'
                    notes = 'Экспозиция рассчитана по котировке, стоимости шага и числу контрактов Т-Банка.'
                elif (entry_points if pricing == 'cost' else points) is not None:
                    notes = 'Цена в пунктах сохранена. Для оценки в рублях не хватает стоимости шага этого контракта.'
            elif instrument_type == 'option':
                if value is not None:
                    detail_amount = value
                    detail_label = 'Премия при покупке' if pricing == 'cost' else 'Оценка премии'
                    notes = 'Показана оценка премии позиции без включения в доли активов.'
                value = None
            label = BANK_CLASSES.get(instrument_type, ('Класс не указан',))[0]
            identity = (instrument_type, uid or figi or (bank_account['id'], index))
            if papers:
                label = name
            elif instrument_type == 'bond' and slice_name in ('Подробно', 'Укрупнённо'):
                bond_types = {full_type('bond_type', raw['bond_type']) for raw in candidates if raw.get('bond_type')}
                currencies = {str(raw['currency_type']).upper() for raw in candidates if raw.get('currency_type')}
                nominal = next(iter(currencies)) if len(currencies) == 1 else nominal_unit if not currencies else None
                bond_type = next(iter(bond_types)) if len(bond_types) == 1 else bond_type_hint
                label = asset_bond_group(slice_name, nominal, {'bond_type': bond_type})
            if report_key == 'accounts':
                label = bank_account['name']
            elif report_key == 'currency':
                currencies = {str(raw['currency_type']).upper() for raw in candidates if raw.get('currency_type')}
                label = next(iter(currencies)) if len(currencies) == 1 else (nominal_unit or 'Валюта номинала не подтверждена') if instrument_type == 'bond' else unit or 'Валюта не указана'
                if instrument_type == 'futures' and unit is None:
                    label = 'Фьючерсы без подтверждённой валютной оценки'
            elif report_key == 'concentration':
                if slice_name == 'Эмитенты':
                    label = issuer_title or 'Эмитент не подтверждён'
                elif slice_name == 'Отрасли':
                    sector = str(reference_info.get('sector') or directory.get('sector') or '').casefold()
                    label = BANK_SECTORS.get(sector, 'Нет подтверждённой классификации')
                else:
                    label = 'Нет подтверждённой классификации'
            elif report_key == 'bondtype':
                if slice_name == 'Счета':
                    label = bank_account['name']
                elif slice_name == 'Выпуски':
                    label = name
                elif slice_name == 'Эмитенты':
                    label = issuer_title or 'Эмитент не подтверждён'
                else:
                    values = {full_type('bond_type', raw['bond_type']) for raw in candidates if raw.get('bond_type')}
                    label = next(iter(values)) if len(values) == 1 else bond_type_hint or 'Тип не подтверждён'
            elif report_key == 'amortization':
                amortization = reference_info.get('amortization')
                principal = snapshot.get('payout_schedules', {}).get(uid, {}).get('principal_events', ())
                upcoming = [event[0] for event in principal if len(event) >= 2
                            and event[1] == 'Амортизация' and event[0] >= as_of.isoformat()]
                next_event = min(upcoming, default='')
                label = ('С амортизацией' if upcoming or amortization is True or uid in evidence_ids or figi in evidence_ids
                         else 'Без амортизации' if amortization is False else 'Условия амортизации не загружены')
            elif report_key == 'dividends':
                dates = set(reference_info.get('dividends', ()))
                dates.update(dividend_dates_by_uid.get(uid, ()))
                dates.update(dividend_dates_by_figi.get(figi, ()))
                covered = bool(reference_info.get('dividend_checked')) and reference_info.get('dividend_history_complete', True)
                label = dividend_status(dates, as_of, covered=covered)
            elif report_key in ('offers', 'coupon'):
                if report_key == 'offers':
                    label = bond_offer_status(reference_info, candidates)
                    call = reference_info.get('call') or ''
                    next_event = call if call >= as_of.isoformat() else ''
                else:
                    field = 'coupon_type'
                    values = {str(raw[field]) for raw in candidates if raw.get(field) not in (None, '')}
                    label = coupon_type_labels(reference_info) or (
                        full_type(field, next(iter(values))) if len(values) == 1
                        else 'Тип купона не опубликован' if reference_info.get('coupon_checked')
                        else 'Тип купона не загружен')
            report.entries.append(Entry(label, name, bank_account['name'], value, unit or 'RUB',
                                        day=str(snapshot.get('fetched_at') or ''), source='Снимок Т-Банка',
                                        note=notes, identity=identity, detail_amount=detail_amount,
                                        detail_label=detail_label,
                                        change=change if instrument_type in ('bond', 'share', 'etf') else None,
                                        cost_basis=cost, count=count, ticker=str(ticker or ''), next_event=next_event,
                                        asset_kind=next((kind for kind, broker_kind in LEDGER_KINDS.items()
                                                         if broker_kind == instrument_type), '')))
    if report_key in ('assets', 'accounts', 'currency') and kind in ('all', 'cash') and pricing != 'cost':
        for bank_account in selected:
            snapshot = snapshots.get(bank_account['id'], {})
            cash = snapshot.get('cash_availability', {})
            balances = {}
            for raw in snapshot.get('positions', {}).get('money', ()):
                unit, reported = bank_money(raw)
                if unit:
                    balances[unit] = (reported, None)
            for row in cash.get('currencies', ()):
                unit = row.get('currency') or 'RUB'
                _, available = bank_money(row.get('net_available'))
                _, reported = bank_money(row.get('reported_balance'))
                if reported is None:
                    reported = balances.get(unit, (None, None))[0]
                balances[unit] = reported, available
            for unit, (reported, available) in sorted((balances or {'RUB': (None, None)}).items()):
                note = ('Свободный остаток не подтверждён.' if available is None else
                        f'Свободный остаток: {available:,.2f} {unit}.')
                label = f'{CASH_CLASS} · {unit}' if papers else CASH_CLASS
                group = bank_account['name'] if report_key == 'accounts' else unit if report_key == 'currency' else label
                report.entries.append(Entry(group, label, bank_account['name'], reported, unit,
                                            day=str(cash.get('observed_at') or snapshot.get('fetched_at') or ''),
                                            source='Т-Банк · денежный остаток', note=note,
                                            identity=('cash', unit) if papers else None))
        report.note += ' Деньги показаны по валютам. Остаток на счёте может включать заблокированные средства.'
    if report_key == 'dividends':
        report.note += (' «Платят» — была выплата за последние 2 года. «Пауза» — последняя выплата раньше. '
                        '«Недивидендные» — выплат в загруженной истории нет.')
        if report.entries and not any(entry.group in (DIVIDEND_NONE, DIVIDEND_UNCHECKED)
                                      for entry in report.entries):
            report.note += ' Недивидендные в выборке: 0.'
    if report_key == 'offers' and any(entry.group == 'Без даты оферты' for entry in report.entries):
        report.note += ' «Без даты оферты» — брокер не указал дату, наличие оферты не подтверждено.'
    return report

def part_payments(row,leg,model):
    if getattr(model,'receipt_rows',None) is not None:
        payments=[p for p in model.receipt_rows if p.get('asset_type')==row['kind'] and str(p.get('asset_id'))==str(leg['raw']['id']) and p.get('account_id')==leg.get('account_id')]
        return payments,False
    payments,unknown=scoped_payments(row,model.accounts)
    identity=str(leg.get('raw',{}).get('id'))
    payments=[p for p in payments if str(p.get('asset_id'))==identity]
    if leg.get('account_id') is None:
        aliases={'осн':'Основной','акции':'Акционный','иис':'ИИС'}
        names={str(a['name']).casefold() for a in model.accounts}
        payments=[p for p in payments if aliases.get(str(p.get('account') or '').casefold(),str(p.get('account') or '')).casefold() not in names]
        unknown=bool(payments)
    return payments,unknown

def payout_group(day, year, slice_name, name):
    if slice_name == 'По инструментам':
        return name
    try:
        paid = date.fromisoformat(day[:10])
    except ValueError:
        return 'Дата не указана'
    return paid.strftime('%Y-%m' if year is not None else '%Y')


def cash_entries(model,key,kind,account,year,slice_name):
    canonical=getattr(model,'receipt_rows',None)
    if canonical is None:
        canonical=[];seen=set()
        for row,leg in parts(model,kind,account):
            for payment in part_payments(row,leg,model)[0]:
                identity=(row['kind'],str(payment.get('id')),str(payment.get('asset_id')))
                if identity in seen:continue
                seen.add(identity);canonical.append(dict(payment,asset_type=row['kind'],account_id=leg['account_id']))
    names={(row['kind'],str(raw['id'])):row['name'] for row in getattr(model,'groups',[]) for raw in row['raw_records']}
    accounts={a['id']:a['name'] for a in model.accounts};result=[]
    for payment in canonical:
        if key!='planfact' and kind!='all' and payment.get('asset_type')!=kind:continue
        if account is not None and payment.get('account_id')!=account:continue
        ptype=str(payment.get('payment_type') or '').casefold()
        dividend=ptype in ('дивиденд','дивиденды','дивидент','dividend')
        coupon=ptype in ('купон','купоны','coupon')
        if not (dividend or coupon) or (key=='dividends' and not dividend):continue
        if key=='planfact' and (kind=='bond' and not coupon or kind=='stock' and not dividend):continue
        day=str(payment.get('payment_date') or '')[:10]
        if not in_period(day,year):continue
        name=names.get((payment.get('asset_type'),str(payment.get('asset_id')))) or str(payment.get('issuer_name') or 'Бумага не сопоставлена')
        label = (('Дивиденды' if dividend else 'Купоны') if key == 'result'
                 else payout_group(day, year, slice_name, name) if key == 'planfact'
                 else name if slice_name == 'По инструментам' else day[:7] or 'Дата не указана')
        identity = None
        if key == 'planfact' and slice_name == 'По инструментам' and payment.get('asset_type') and payment.get('asset_id'):
            identity = (payment['asset_type'], str(payment['asset_id']))
        result.append(Entry(label,name,accounts.get(payment.get('account_id')) or str(payment.get('account') or 'Счёт не указан'),number(payment.get('amount')),unit=str(payment.get('currency') or 'RUB'),day=day,source=str(payment.get('source_ref') or 'Сохранённые выплаты'),note=str(payment.get('source_note') or '')+' Факт выплаты из сверенного слоя учёта; расчётный налог не подставляется.', identity=identity, event_kind='Дивиденд' if dividend else 'Купон'))
    return result

def result_value(row,leg,model,full=False):
    payments,unknown=part_payments(row,leg,model)
    result=lifetime_result(row,payments)
    unit=leg.get('result_unit') or leg.get('unit')
    key='before_tax' if full else 'trade'
    value=result[key] if unit=='RUB' and not (full and unknown) else None
    note=result['reason']
    if full and row.get('open'):
        delta=position_metrics(row)['delta'] if leg.get('unit')=='RUB' else None
        value=value+delta if value is not None and delta is not None else None
        note+=' Для открытого остатка добавлена переоценка только при известной рублёвой оценке; при её отсутствии полный результат недоступен.'
    return value,note

def periodic_trade(row,leg,model,year):
    if year is None:return result_value(row,leg,model)
    if row['kind'] in ('future','option'):
        return None,'Периодическая декомпозиция производных не подтверждена. Денежные проводки доступны отдельно.'
    before=[op for op in leg['operations'] if str(op.get('operation_date') or '')[:10]<f'{year}-01-01']
    through=[op for op in leg['operations'] if str(op.get('operation_date') or '')[:10]<f'{year+1}-01-01']
    a=operation_metrics(before)['realized'];b=operation_metrics(through)['realized']
    value=b-a if a is not None and b is not None and leg.get('unit')=='RUB' else None
    return value,'Результат года — разница накопленного реализованного результата с переносом входящей себестоимости; торговые комиссии учтены.'

def build_report(model,key,*,kind='all',account=None,pricing='value',slice_name='',state='all',year=None,flows=None,taxes=None,financing=None,as_of=None):
    report=Report()
    report.distinct_instruments = key == 'assets' and slice_name == 'Бумаги'
    report.purchase_result = key == 'assets' and pricing == 'cost'
    if key in ('assets','currency','accounts','amortization','offers','coupon','bondtype','concentration') or (key=='dividends' and slice_name=='Распределение'):
        use_kind='bond' if key in ('amortization','offers','coupon','bondtype') else 'stock' if key=='dividends' else kind
        if kind!='all' and use_kind not in (kind,'all'):
            report.note='Выбранный класс не относится к этому отчёту.';return report
        if key=='concentration' and (slice_name.startswith('Группы компаний') or slice_name=='Отрасли'):
            field_name='issuer_group' if slice_name.startswith('Группы компаний') else 'sector'
        else:field_name=None
        for row,leg in parts(model,use_kind,account,'current'):
            if leg['qty']==0:continue
            raw=leg['raw'];metrics=position_metrics(row);metric=metrics[pricing]
            # All weights use RUB valuation; instrument currency remains a grouping attribute.
            value=metric if leg.get('unit')=='RUB' else None
            label={
                'assets':row['name'] if report.distinct_instruments else KINDS[row['kind']],
                'currency':native_currency(row,leg),'accounts':leg['account_name'],
                'amortization':truth(raw.get('amortization')),'offers':truth(raw.get('offer')),
                'coupon':full_type('coupon_type', str(raw.get('coupon_type') or 'Нет данных')),
                'bondtype':full_type('bond_type', str(raw.get('bond_type') or 'Нет данных')),
                'dividends':truth(raw.get('has_dividends')),
                'concentration':str(raw.get(field_name) or 'Нет подтверждённой классификации') if field_name else issuer(raw),
            }[key]
            if key == 'concentration' and not field_name and row['kind'] == 'fund' and label == 'Эмитент не подтверждён':
                label = 'Фонд · ' + row['name']
            if key=='assets' and slice_name in ('Подробно','Укрупнённо') and row['kind']=='bond':
                label=asset_bond_group(slice_name, native_currency(row,leg), raw)
            archived_ref=classification(model,row,raw) if key in ('concentration','bondtype') else {}
            if key=='concentration' and archived_ref:
                if slice_name=='Отрасли':label=str(archived_ref.get('sector') or 'Нет подтверждённой классификации')
                elif slice_name.startswith('Группы компаний'):
                    field='related_root' if slice_name.endswith('связи') else 'control_root'
                    label=str(archived_ref.get(field) or 'Группа не подтверждена')
                else:label=str(archived_ref.get('display_name') or label)
            if key=='bondtype':
                if slice_name=='Эмитенты':label=str(archived_ref.get('display_name') or issuer(raw))
                elif slice_name=='Выпуски':label=row['name']+' · '+row['ticker']
                elif slice_name=='Счета':label=leg['account_name']
            report.entries.append(Entry(label,row['name'],leg['account_name'],value,day=str(leg.get('quote_date') or ''),
                source=str(leg.get('quote_source') or 'Сохранённая оценка')+(' · сохранённый справочник эмитентов' if archived_ref else ''),note='Номинальная стоимость производных не подставляется вместо оценки позиции.'+(' Классификация отрасли '+('предварительная' if archived_ref.get('sector_status')=='provisional_mapping' else 'по виду деятельности')+'. Связи и контроль — по сохранённому справочнику, не текущая реестровая проверка. Сведения на '+str(archived_ref.get('parent_ownership_as_of') or 'дату сохранённого варианта') if archived_ref else ''),
                identity=(row.get('key') or (row['kind'], row.get('ticker'), raw.get('id'))) if report.distinct_instruments else None,
                change=metrics['delta'] if leg.get('unit')=='RUB' else None,
                cost_basis=metrics['cost'] if leg.get('unit')=='RUB' else None,
                count=leg['qty'], ticker=str(row.get('ticker') or '')))
        report.note=('Стоимость покупки текущего остатка.' if pricing=='cost' else 'Текущий остаток по сохранённым ценам.')+' Суммы в RUB; неизвестная оценка отмечена отдельно. Свободные деньги не включены. Это не полный капитал счёта.'
        if key=='currency':report.note+=' Группировка по валюте инструмента; веса — рублёвая оценка, валюты не складываются напрямую.'
        if key=='concentration':report.note+=' Названия и классификация восстановлены из сохранённого согласованного справочника по точному имени бумаги/эмитента; суммы читаются заново из текущей копии. Актуальность справочника не проверена; связи не означают контроль. Без точного сопоставления категория неизвестна.'
        return report

    if key in ('best','worst','archive') or (key=='result' and slice_name!='Компоненты результата'):
        report.chart='bars'
        ranked = key in ('result', 'best', 'worst')
        report.distinct_instruments = ranked
        for row,leg in parts(model,kind,account,state):
            ticker = str(row.get('ticker') or '')
            identity = row.get('key') or (row['kind'], ticker or leg['raw'].get('id'))
            label = row['name'] if ranked else row['name'] + ' · ' + str(ticker or KINDS[row['kind']])
            if key=='archive' and slice_name!='Закрытые циклы' and leg['qty']!=0:continue
            if not leg.get('history'):continue
            if key=='archive' and slice_name=='Закрытые циклы':
                if row['kind'] in ('future','option'):
                    report.entries.append(Entry(row['name'],row['name'],leg['account_name'],None,note='Клиринговые проводки производных не распределяются между циклами без подтверждения.'))
                    continue
                cycle=[];quantity=ZERO;index=0
                for op in sorted(leg['operations'],key=lambda op:(str(op.get('operation_date') or ''),str(op.get('id') or ''))):
                    q=number(op.get('quantity'))
                    if q is None:cycle=[];break
                    if quantity and quantity+q and (quantity>0)!=(quantity+q>0):
                        report.entries.append(Entry(row['name']+' · смена направления',row['name'],leg['account_name'],None,note='Смена знака внутри сделки: для циклов нужно подтверждённое распределение комиссии.'))
                        cycle=[];break
                    cycle.append(op);quantity+=q
                    if quantity==0:
                        index+=1;metrics=operation_metrics(cycle)
                        day=str(op.get('operation_date') or '')[:10]
                        if in_period(day,year):
                            value=metrics['realized'] if leg.get('unit')=='RUB' else None
                            report.entries.append(Entry(row['name']+f' · цикл {index}',row['name'],leg['account_name'],value,day=day,source='Сохранённые сделки',note='Полностью закрытый цикл. Операции со сменой знака требуют отдельного распределения.'))
                        cycle=[]
                continue
            if year is not None:
                # Difference of cumulative results preserves opening basis from prior years.
                if row['kind'] in ('future','option') or slice_name=='Полный доступный результат':
                    value=None;note='Периодическая декомпозиция производных/полного результата не подтверждена. Выберите всю историю; денежные проводки доступны в отдельных срезах.'
                else:
                    before=[op for op in leg['operations'] if str(op.get('operation_date') or '')[:10]<f'{year}-01-01']
                    through=[op for op in leg['operations'] if str(op.get('operation_date') or '')[:10]<f'{year+1}-01-01']
                    a=operation_metrics(before)['realized'];b=operation_metrics(through)['realized']
                    value=b-a if a is not None and b is not None and leg.get('unit')=='RUB' else None
                    note='Реализованный результат года: разница накопленного результата; входящая себестоимость учтена по предшествующим сделкам.'
                report.entries.append(Entry(label,row['name'],leg['account_name'],value,source='Сохранённые операции',note=note,identity=identity,ticker=ticker,asset_kind=row['kind']));continue
            value,note=result_value(row,leg,model,full=slice_name=='Полный доступный результат')
            report.entries.append(Entry(label,row['name'],leg['account_name'],value,source='Сохранённые операции и подтверждения',note=note,identity=identity,ticker=ticker,asset_kind=row['kind']))
        if key=='best':report.selection='positive'
        elif key=='worst':report.selection='negative'
        report.note='Результат по существующему расчётному контракту, до налога. Комиссии сделки уже учтены в результате — повторно не вычитаются. Открытая переоценка не подменяет реализованный торговый результат.'
        return report

    if key=='growth' and slice_name!='Пополнения и выводы':
        report.chart='line'
        values=defaultdict(list)
        for row,leg in parts(model,kind,account):
            if row['kind'] in ('future','option') or leg.get('unit')!='RUB':continue
            operations=sorted((op for op in leg['operations'] if as_of is None or str(op.get('operation_date') or '')[:10]<=as_of.isoformat()),key=lambda op:str(op.get('operation_date') or ''))
            months=sorted({str(op.get('operation_date') or '')[:7] for op in operations if len(str(op.get('operation_date') or ''))>=10})
            for month in months:
                history=[op for op in operations if str(op.get('operation_date') or '')[:7]<=month]
                value=operation_metrics(history)['cost']
                values[month].append(Entry(month,row['name'],leg['account_name'],value,day=month,source='Сохранённая история сделок',note='Закупочная стоимость остатка, не историческая рыночная цена.',identity=(row['kind'],str(leg['raw']['id']),str(leg.get('account_id')))))
        # Carry each instrument's last known basis through every observed month.
        all_months=[month for month in sorted(values) if in_period(month+'-01',year)]
        by_position=defaultdict(dict)
        for month,entries in values.items():
            for e in entries:by_position[e.identity][month]=e
        for month in all_months:
            for history in by_position.values():
                previous=[m for m in history if m<=month]
                if previous:
                    e=history[max(previous)]
                    report.entries.append(Entry(month,e.name,e.account,e.amount,day=month,source=e.source,note=e.note,identity=e.identity))
        report.note='Сколько при покупке стоили бумаги, оставшиеся на конец месяца. Например, купили 10 бумаг по 100 ₽ и продали 2 — в отчёте останется 800 ₽. Расчёт по сохранённым сделкам в рублях.'
        return report

    if key=='funding' or (key=='growth' and slice_name=='Пополнения и выводы'):
        report.chart='bars' if key=='funding' else 'line'
        for r in (getattr(flows,'rows',()) if flows else ()):
            if account is not None and r['account_id']!=account:continue
            if not in_period(r['day'],year):continue
            value=r['amount'] if r['valid'] else None
            if r['kind']=='Вывод' and value is not None:value=-value
            label=r['day'][:7] if key=='growth' else r['kind']
            report.entries.append(Entry(label,r['kind'],r['account'],value,day=r['day'],source=r['source']))
        report.note='Денежные пополнения и выводы счёта, отдельно от прибыли. Нельзя распределять взносы между классами активов без источника.'
        if kind!='all':report.entries=[];report.note='Пополнения относятся к счёту. Выберите «Все активы»; условного распределения между классами нет.'
        return report

    if key=='taxes' or (key=='result' and slice_name=='Компоненты результата'):
        for tax in taxes or ():
            if not in_period(tax.day,year):continue
            names={a['id']:a['name'] for a in model.accounts}
            if account is not None and tax.account!=names.get(account):continue
            if kind!='all':continue # Unattributed account tax must not be assigned to an asset class.
            label='Возврат налога' if tax.amount is not None and tax.amount>0 else 'Удержанные налоги'
            report.entries.append(Entry(label,tax.name,tax.account,tax.amount,unit=tax.currency or 'Валюта не указана',day=tax.day.isoformat(),source=tax.source_ref,note=tax.note))
        if key=='taxes':
            report.chart='bars';report.note='Только найденные фактические удержания. Налог не рассчитывается по условной ставке и не распределяется по бумагам без источника.'
            return report

    if key in ('dividends','planfact','fees','margin','result'):
        report.chart='bars'
        report.distinct_instruments = key in ('margin', 'planfact') and slice_name == 'По инструментам'
        if key in ('dividends','planfact','result'):
            report.entries.extend(cash_entries(model,key,kind,account,year,slice_name))
        seen=set()
        if kind=='all' and key in ('fees','result'):
            for fee in financing or ():
                if not in_period(fee.day,year):continue
                names={a['id']:a['name'] for a in model.accounts}
                if account is not None and fee.account!=names.get(account):continue
                report.entries.append(Entry('Маржинальное финансирование',fee.name or 'Расход счёта',fee.account,fee.amount,unit=fee.currency or 'Валюта не указана',day=fee.day.isoformat(),source=fee.source_ref,note='Общесчётный расход. Не распределён по бумагам. '+fee.note))
        for row,leg in parts(model,kind,account):
            if key=='result' and slice_name=='Компоненты результата':
                value,note=periodic_trade(row,leg,model,year)
                report.entries.append(Entry('Результат сделок · комиссии учтены',row['name'],leg['account_name'],value,source='Сохранённые операции',note=note+' Комиссии и вармаржа также показаны справочно, повторно не складываются с этим результатом.'))
                if row['kind'] in ('bond','stock','fund') and row.get('open'):
                    value=position_metrics(row)['delta'] if year is None and leg.get('unit')=='RUB' else None
                    report.entries.append(Entry('Переоценка текущего остатка',row['name'],leg['account_name'],value,source=str(leg.get('quote_source') or 'Сохранённые цены'),note='Текущая оценка. Историческая переоценка за отдельный год без снимка не подставляется.'))
            if key=='fees' or (key=='result' and slice_name=='Компоненты результата'):
                for op in leg['operations']:
                    identity=(row['kind'],str(leg['raw']['id']),str(op.get('id')))
                    if identity in seen:continue
                    seen.add(identity);day=str(op.get('commission_day') or op.get('operation_date') or '')[:10]
                    if not in_period(day,year):continue
                    value=number(op.get('commission'))
                    value=-abs(value) if value is not None and (leg.get('result_unit') or leg.get('unit'))=='RUB' else None
                    report.entries.append(Entry('Торговые комиссии' if key=='result' else leg['account_name'],row['name'],leg['account_name'],value,day=day,source=str(op.get('source_ref') or 'Сохранённая сделка'),note='Торговая комиссия отдельно; уже учтена в результате сделок. Общесчётные расходы не назначаются бумаге.'))
            if key=='margin' or (key=='result' and slice_name=='Компоненты результата'):
                for e in leg['raw'].get('_derivative_audit',{}).get('margin',()):
                    if not in_period(e.get('day'),year):continue
                    value = number(e.get('amount'))
                    event_kind = 'Зачисление' if value is not None and value > ZERO else 'Списание' if value is not None and value < ZERO else 'Проводка'
                    ticker = str(row.get('ticker') or '')
                    label = 'Вариационная маржа' if key == 'result' else row['name'] if report.distinct_instruments else event_kind
                    report.entries.append(Entry(label,row['name'],leg['account_name'],value,unit=e.get('currency') or 'Валюта не указана',day=str(e.get('day') or ''),source=str(e.get('source_ref') or ''),note='Клиринговая проводка. Включена в результат фьючерса, повторно к нему не прибавляется.', identity=row.get('key') or ('future', ticker or leg['raw'].get('id')), ticker=ticker, event_kind=event_kind))
        if key=='planfact':report.note='Показан доступный факт поступлений. Сохранённых версий исторического плана в этом источнике нет: отклонение план/факт недоступно. Текущий прогноз не подставляется вместо прошлого плана.'
        elif key=='result':report.note='Компоненты показаны самостоятельно, это НЕ водопад полного результата: комиссии и вармаржа уже могут входить в торговый результат. Реализация/переоценка без совместимой периодической декомпозиции не подставлены. Не складывайте эти значения с итогом операций.'
        elif key=='fees':report.note='Фактически записанные торговые комиссии, отдельно от дохода. Общесчётное финансирование и обслуживание не распределяются по инструментам.'
        elif key=='margin':report.note='Сохранённые клиринговые зачисления и списания по фьючерсам. История может быть неполной; дата — из источника проводки.'
        else:report.note='Фактические дивиденды за выбранный период по сохранённым данным. Отсутствие строки не подтверждает отсутствие выплаты при неполном покрытии.'
        return report
    report.note='Для этого среза нет совместимого источника данных.'
    return report
