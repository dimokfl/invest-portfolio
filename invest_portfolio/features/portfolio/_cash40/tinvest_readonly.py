"""Read-only T-Invest REST transport. Responses remain broker source data."""
from datetime import datetime, timezone
import json
import ssl
import math
import re
from .tinvest_reconciliation import operation_signature
from .tinvest_price import isolate_operation_prices, has_unverified_metric
from .tinvest_identity import anonymous_occurrence, mark_child_identity, is_identity_unverified
from time import monotonic
from urllib.error import HTTPError, URLError
from urllib.request import HTTPRedirectHandler, HTTPSHandler, ProxyHandler, Request, build_opener


BASE_URL = 'https://invest-public-api.tbank.ru/rest/tinkoff.public.invest.api.contract.v1.'
MARKET_READS = frozenset(('MarketDataService/GetClosePrices', 'MarketDataService/GetLastPrices',
                          'MarketDataService/GetCandles', 'InstrumentsService/GetAccruedInterests',
                          'InstrumentsService/GetInstrumentBy', 'InstrumentsService/Bonds', 'InstrumentsService/BondBy',
                          'InstrumentsService/GetFuturesMargin', 'InstrumentsService/GetBondCoupons',
                          'InstrumentsService/GetBondEvents',
                          'InstrumentsService/GetDividends', 'InstrumentsService/OptionBy',
                          'InstrumentsService/FutureBy'))
READ_ONLY = 'ACCOUNT_ACCESS_LEVEL_READ_ONLY'
MAX_RESPONSE_BYTES = 16 * 1024 * 1024
MAX_OPERATIONS_PER_SNAPSHOT = 10000
MAX_CHILDREN_PER_PARENT = 1000
MAX_CHILDREN_PER_SNAPSHOT = 10000


DIAGNOSTIC_STAGES = frozenset({'setup', 'accounts', 'portfolio', 'positions', 'operations','withdrawal'})
DIAGNOSTIC_REASONS = frozenset({
    'unknown', 'network', 'timeout', 'tls', 'access', 'scope', 'http',
    'throttled', 'unavailable', 'json', 'envelope', 'field', 'number',
    'type', 'identity', 'pagination', 'limit', 'incomplete', 'timestamp',
    'conflict', 'child_operations', 'number_shape', 'number_units', 'number_nano',
    'number_sign', 'number_currency', 'number_integer',
    'identity_operation_entry_type', 'identity_operation_id_type',
    'identity_child_uid_type', 'identity_child_uid_missing',
})
DIAGNOSTIC_FIELDS = frozenset({
    'totalAmountPortfolio', 'totalAmountShares', 'totalAmountBonds', 'totalAmountEtf',
    'totalAmountCurrencies', 'totalAmountFutures', 'totalAmountOptions', 'totalAmountSp',
    'totalAmountDfa', 'totalVarMargin', 'totalVarMarginSettled', 'dailyYield',
    'dailyYieldRelative', 'expectedYield', 'expectedYieldFifo', 'averagePositionPricePt',
    'quantity', 'quantityLots', 'blockedLots', 'averagePositionPrice', 'averagePositionPriceFifo',
    'currentPrice', 'currentNkd', 'varMargin', 'varMarginSettled', 'balance', 'blocked',
    'payment', 'price', 'commission', 'yield', 'yieldRelative', 'accruedInt',
    'quantityDone', 'quantityRest', 'money',
})


# Fixed location/shape categories only. Never include source currency, index,
# operation type, identifier, amount, or exception text in diagnostics.
PRICE_CURRENCY_FIELDS = frozenset(
    location + '_' + shape
    for location in ('operationPrice', 'fillPrice')
    for shape in ('missing_zero', 'missing_nonzero', 'empty_zero',
                  'empty_nonzero', 'invalid_type', 'invalid_code', 'unit_percent',
                  'unit_pt', 'unit_points', 'format_whitespace', 'format_ascii_alpha',
                  'format_ascii_digits', 'format_ascii_other', 'format_unicode',
                  'format_oversized')
)
DIAGNOSTIC_FIELDS |= PRICE_CURRENCY_FIELDS


class BrokerReadError(RuntimeError):
    def __init__(self, message='', *, code='unknown', field=None):
        super().__init__(message)
        self.diagnostic_reason = code if code in DIAGNOSTIC_REASONS else 'unknown'
        self.diagnostic_field = field if type(field) is str and field in DIAGNOSTIC_FIELDS else None


def safe_diagnostic(stage, error):
    if type(stage) is not str or stage not in DIAGNOSTIC_STAGES:
        stage = 'setup'
    reason = getattr(error, 'diagnostic_reason', 'unknown')
    if type(reason) is not str or reason not in DIAGNOSTIC_REASONS:
        reason = 'unknown'
    if isinstance(error, BrokerTLSVerificationError):
        reason = 'tls'
    elif isinstance(error, BrokerAccessError):
        reason = 'access'
    elif isinstance(error, BrokerScopeError):
        reason = 'scope'
    elif isinstance(error, BrokerHTTPError) and type(error.status) is int:
        reason = ('access' if error.status in (401, 403) else
                  'throttled' if error.status == 429 else
                  'unavailable' if 500 <= error.status <= 599 else 'http')
    code = stage + ':' + reason
    field = getattr(error, 'diagnostic_field', None)
    if reason.startswith('number_') and type(field) is str and field in DIAGNOSTIC_FIELDS:
        code += ':' + field
    return code


SAFE_DIAGNOSTICS = frozenset(stage + ':' + reason
                             for stage in DIAGNOSTIC_STAGES for reason in DIAGNOSTIC_REASONS)
SAFE_DIAGNOSTICS |= frozenset(stage + ':' + reason + ':' + field
                              for stage in DIAGNOSTIC_STAGES
                              for reason in DIAGNOSTIC_REASONS if reason.startswith('number_')
                              for field in DIAGNOSTIC_FIELDS)


class BrokerScopeError(BrokerReadError):
    pass


class BrokerResponseError(BrokerReadError):
    pass


class BrokerHTTPError(BrokerReadError):
    def __init__(self, status):
        self.status = status
        super().__init__(f'Broker returned HTTP {status}')


class BrokerTLSVerificationError(BrokerReadError):
    pass


class BrokerAccessError(BrokerReadError):
    pass


def check_json_depth(raw, limit=48):
    depth = 0
    quoted = escaped = False
    for byte in raw:
        if quoted:
            if escaped:
                escaped = False
            elif byte == 92:
                escaped = True
            elif byte == 34:
                quoted = False
        elif byte == 34:
            quoted = True
        elif byte in (91, 123):
            depth += 1
            if depth > limit:
                raise BrokerResponseError('Broker response is too deeply nested', code='limit')
        elif byte in (93, 125):
            depth -= 1


def unique_object(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError('Duplicate JSON field')
        result[key] = value
    return result


def finite_float(value):
    result = float(value)
    if not math.isfinite(result):
        raise ValueError('Non-finite JSON number')
    return result


def invalid_constant(_):
    raise ValueError('Non-finite JSON number')


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


class TInvestReader:
    def __init__(self, token, *, opener=None, single_account=False, collect_diagnostics=False,
                 clock=None, request_controller=None, market_quotes=False):
        if not token or any(not 33 <= ord(ch) <= 126 for ch in token):
            raise ValueError('Invalid broker token format')
        self.diagnostic_stage = 'setup'
        self.collect_diagnostics=bool(collect_diagnostics and single_account)
        self._diagnostic_collector=None
        self._token = token
        self.single_account = single_account
        self._remote_account = None
        self._deadline = None
        self._remaining_bytes = 0
        self._clock = clock
        self._request_controller = request_controller
        self._market_quotes = market_quotes
        if request_controller is not None and clock is not request_controller.clock:
            raise ValueError('Request clock must match controller')
        if opener is None and single_account:
            tls = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
            tls.load_default_certs()
            tls.minimum_version = ssl.TLSVersion.TLSv1_2
            opener = build_opener(ProxyHandler({}), NoRedirect(), HTTPSHandler(context=tls))
        self._opener = opener if opener is not None else build_opener(NoRedirect())

    def _now(self):
        return self._clock.monotonic() if self._clock is not None else monotonic()

    def _read(self, method, body):
        if method not in {'UsersService/GetAccounts', 'OperationsService/GetPortfolio',
                          'OperationsService/GetPositions', 'OperationsService/GetOperationsByCursor',
                          'OperationsService/GetWithdrawLimits'} and not (
                              self._market_quotes and method in MARKET_READS):
            raise BrokerScopeError('Broker method is outside read-only scope')
        if self._request_controller is not None:
            from .tinvest_rate import RatePause
            try:
                self._request_controller.before_request(method, deadline=self._deadline)
            except RatePause as error:
                reason = ('limit' if error.reason == 'budget' else
                          'incomplete' if error.reason == 'cancelled' else 'throttled')
                raise BrokerReadError('Request deferred', code=reason) from None
        timeout = min(12, self._deadline-self._now()) if self._deadline is not None else 12
        if timeout <= 0:
            raise BrokerReadError('Broker refresh deadline exceeded', code='timeout')
        limit = min(MAX_RESPONSE_BYTES, self._remaining_bytes) if self._deadline is not None else MAX_RESPONSE_BYTES
        if limit<=0:raise BrokerReadError('Broker byte budget exhausted',code='limit')
        request = Request(
            BASE_URL + method, json.dumps(body).encode(), method='POST',
            headers={'Authorization': 'Bearer ' + self._token, 'Content-Type': 'application/json'},
        )
        try:
            with self._opener.open(request, timeout=timeout) as response:
                raw = response.read(limit + 1)
            if len(raw) > limit:
                raise BrokerReadError('Broker response too large', code='limit')
            if self._deadline is not None:
                self._remaining_bytes -= len(raw)
                if self._now() >= self._deadline:
                    raise BrokerReadError('Broker refresh deadline exceeded', code='timeout')
            if self.single_account:
                check_json_depth(raw)
            data = json.loads(raw, object_pairs_hook=unique_object, parse_constant=invalid_constant, parse_float=finite_float)
        except HTTPError as exc:
            status = exc.code
            try:
                if status == 429 and self._request_controller is not None:
                    from .tinvest_rate import retry_after
                    try:
                        header = exc.headers.get('Retry-After') if exc.headers is not None else None
                    except Exception:
                        header = None
                    self._request_controller.throttled(
                        retry_after(header, self._clock.utcnow()),
                        attempt=self._request_controller.attempt)
            finally:
                exc.close()
            raise BrokerHTTPError(status) from None
        except (URLError, OSError) as exc:
            cause = getattr(exc, 'reason', exc)
            if isinstance(cause, ssl.SSLCertVerificationError):
                raise BrokerTLSVerificationError('Broker TLS certificate verification failed') from None
            reason = 'timeout' if isinstance(cause, TimeoutError) else 'network'
            raise BrokerReadError('Broker request failed', code=reason) from None
        except (ValueError, RecursionError):
            raise BrokerReadError('Broker returned invalid JSON', code='json') from None
        if not isinstance(data, dict):
            raise BrokerResponseError('Invalid broker response', code='envelope')
        result=normalize_aliases(data)
        if self._diagnostic_collector is not None:self._diagnostic_collector.decoded(self.diagnostic_stage)
        return result

    def accounts(self):
        self.diagnostic_stage = 'accounts'
        data = self._read('UsersService/GetAccounts', {'status': 'ACCOUNT_STATUS_OPEN'})
        accounts = data.get('accounts', [])
        if not isinstance(accounts, list) or any(
            not isinstance(account, dict) or not isinstance(account.get('id'), str)
            or not account['id'] for account in accounts
        ):
            raise BrokerReadError('Invalid broker account list', code='envelope')
        if any(account.get('accessLevel') != READ_ONLY for account in accounts):
            raise BrokerAccessError('A read-only token is required')
        if len({account['id'] for account in accounts}) != len(accounts):
            raise BrokerReadError('Duplicate broker account identifier', code='identity')
        if self.single_account:
            if len(accounts) != 1 or (self._remote_account is not None and accounts[0]['id'] != self._remote_account):
                raise BrokerScopeError('The pilot requires exactly one linked read-only account')
            self._remote_account = accounts[0]['id']
        return tuple(accounts)

    def withdrawal_limits(self,account_id):
        if not self.single_account or self._remote_account is None or account_id!=self._remote_account:
            raise BrokerScopeError('Linked read-only account proof required')
        self.diagnostic_stage='withdrawal'
        value=self._read('OperationsService/GetWithdrawLimits',dict(accountId=account_id))
        from .tinvest_withdrawal import validate_withdrawal_limits
        validate_withdrawal_limits(value)
        return value

    def snapshot(self, account_id, start, end):
        if self.single_account:
            self._deadline = self._now() + 60
            self._remaining_bytes = 32 * 1024 * 1024
        try:
            return self._snapshot(account_id, start, end)
        finally:
            self._deadline = None

    def _snapshot(self, account_id, start, end):
        if any(value.utcoffset() is None for value in (start, end)) or end <= start:
            raise ValueError('A valid timezone-aware operations interval is required')
        if self.collect_diagnostics:
            from .tinvest_diagnostics import collect_snapshot
            return collect_snapshot(self,account_id,start,end,__import__(__name__,fromlist=['TInvestReader']))
        if account_id not in {account['id'] for account in self.accounts()}:
            raise BrokerScopeError('The linked account is unavailable')
        body = {'accountId': account_id}
        self.diagnostic_stage = 'portfolio'
        portfolio = self._read('OperationsService/GetPortfolio', {**body, 'currency': 'RUB'})
        if portfolio.get('accountId', account_id) != account_id:
            raise BrokerScopeError('Broker response belongs to another account')
        if self.single_account:
            validate_balances(portfolio, {})
        self.diagnostic_stage = 'positions'
        positions = self._read('OperationsService/GetPositions', body)
        if positions.get('accountId', account_id) != account_id:
            raise BrokerScopeError('Broker response belongs to another account')
        if self.single_account:
            validate_balances({}, positions)
        return self._operations(account_id, start, end, portfolio, positions)

    def _operations(self, account_id, start, end, portfolio, positions):
        """Strict page/row collector; scope and holdings are caller responsibilities."""
        body = {'accountId': account_id}
        self.diagnostic_stage = 'operations'
        query = {
            **body, 'from': start.astimezone(timezone.utc).isoformat(),
            'to': end.astimezone(timezone.utc).isoformat(), 'limit': 1000,
        }
        operations = {}
        source_occurrences = []
        quarantine = []
        received_count = 0
        cursors = set()
        child_count = 0
        for page_index in range(100):
            page = self._read('OperationsService/GetOperationsByCursor', query)
            if not page.keys() <= {'items', 'hasNext', 'nextCursor'}:
                raise BrokerResponseError('Unexpected operations response fields', code='field')
            items = page.get('items', [])
            if not isinstance(items, list) or type(page.get('hasNext', False)) is not bool:
                raise BrokerReadError('Invalid broker operations page', code='type')
            for row_index,item in enumerate(items,1):
                received_count += 1
                if received_count > MAX_OPERATIONS_PER_SNAPSHOT:
                    raise BrokerResponseError('Operation limit exceeded', code='limit')
                if not isinstance(item,dict):
                    raise BrokerReadError('Invalid operation object',code='identity_operation_entry_type')
                if 'id' in item and not isinstance(item['id'],str):
                    raise BrokerReadError('Invalid operation ID type',code='identity_operation_id_type')
                anonymous = not item.get('id')
                if anonymous and not self.single_account:
                    raise BrokerReadError('Broker operation has no identifier',code='identity')
                source = item
                if item.get('brokerAccountId', account_id) != account_id:
                    raise BrokerScopeError('Operation belongs to another account')
                if self.single_account:
                    validate_operation(item, quarantine_price_units=True, quarantine_identity=True)
                    try:
                        date = datetime.fromisoformat(item['date'])
                        if date.utcoffset() is None or not start <= date <= end:
                            raise ValueError()
                    except (KeyError, TypeError, ValueError):
                        raise BrokerResponseError('Operation timestamp is outside the requested interval', code='timestamp') from None
                if self.single_account:
                    item = mark_child_identity(isolate_operation_prices(item))
                    if anonymous or item['id'] not in operations:
                        child_count += len(item.get('childOperations') or ())
                    if child_count > MAX_CHILDREN_PER_SNAPSHOT:
                        raise BrokerResponseError('Child limit exceeded',code='limit')
                if anonymous:
                    from .tinvest_semantic_profile import Profile
                    profile=Profile();profile.observe(source)
                    source_occurrences.append(dict(page=page_index+1,row=row_index,operation=item,metric_profile=profile.report()))
                    quarantine.append(anonymous_occurrence(source,item,page_index+1,row_index))
                    continue
                from .tinvest_semantic_profile import Profile
                profile=Profile();profile.observe(source)
                source_occurrences.append(dict(page=page_index+1,row=row_index,operation=item,metric_profile=profile.report()))
                previous = operations.setdefault(item['id'], item)
                if previous != item and operation_signature(previous) != operation_signature(item):
                    raise BrokerReadError('Conflicting versions of the same broker operation', code='conflict')
            if not page.get('hasNext', False):
                return dict(account_id=account_id, portfolio=portfolio, positions=positions,
                            operations=tuple(operations.values()),source_occurrences=tuple(source_occurrences), fetched_at=datetime.now(timezone.utc),
                            identity_quarantine=tuple(quarantine),received_operation_rows=received_count,
                            partial_snapshot=bool(quarantine) or any(has_unverified_metric(op) or is_identity_unverified(op) for op in operations.values()),
                            full_financial_acceptance=False)
            if not items:
                raise BrokerResponseError('Empty non-terminal operations page', code='pagination')
            cursor = page.get('nextCursor')
            if not isinstance(cursor, str) or not cursor or cursor in cursors:
                raise BrokerReadError('Broker operations pagination stopped advancing', code='pagination')
            cursors.add(cursor)
            query['cursor'] = cursor
        raise BrokerReadError('Too many operations pages for one refresh', code='pagination')



def validate_balances(portfolio, positions, *, allow_valuation_markers=False):
    # An empty repeated field and false flags may be absent in ProtoJSON.
    portfolio_fields = {'accountId', 'positions', 'virtualPositions', 'expectedYield',
                        'dailyYield', 'dailyYieldRelative', 'totalAmountPortfolio',
                        'totalAmountShares', 'totalAmountBonds', 'totalAmountEtf',
                        'totalAmountCurrencies', 'totalAmountFutures', 'totalAmountOptions', 'totalAmountSp',
                        'totalAmountDfa', 'totalVarMargin', 'totalVarMarginSettled'}
    position_fields = {'accountId', 'money', 'blocked', 'securities', 'futures',
                       'options', 'limitsLoadingInProgress'}
    for response, fields, arrays in (
        (portfolio, portfolio_fields, ('positions', 'virtualPositions')),
        (positions, position_fields, ('money', 'blocked', 'securities', 'futures', 'options')),
    ):
        if not response.keys() <= fields:
            raise BrokerResponseError('Unexpected position response fields', code='field')
        for key, value in response.items():
            if key.startswith(('totalAmount', 'totalVarMargin')) or key in ('dailyYield', 'expectedYield', 'dailyYieldRelative'):
                validate_decimal(value, money=key.startswith(('totalAmount', 'totalVarMargin')) or key == 'dailyYield',
                                 allow_zero_currency=True, field=key)
        for key in arrays:
            rows = response.get(key, [])
            if not isinstance(rows, list) or any(not isinstance(row, dict) for row in rows):
                raise BrokerResponseError('Invalid broker position list', code='type')
            for row in rows:
                if key in ('money', 'blocked'):
                    validate_decimal(row, money=True, field=key)
                else:
                    validate_position(row, portfolio=(key == 'positions'), valuation=(key in ('positions', 'virtualPositions')),
                                      allow_valuation_markers=allow_valuation_markers)
    if positions.get('limitsLoadingInProgress', False) is not False:
        raise BrokerResponseError('Broker positions are incomplete', code='incomplete')



def validate_int(value, low=-(2**63), high=2**63-1, *, field=None, code='number_integer'):
    if isinstance(value, str) and re.fullmatch(r'-?[0-9]{1,19}', value):
        value = int(value)
    if type(value) is not int or not low <= value <= high:
        raise BrokerResponseError('Invalid broker integer', code=code, field=field)
    return value


def validate_decimal(value, *, money=False, allow_zero_currency=False, field=None, price_location=None, allow_unverified_price=False):
    if value is None:
        return
    keys = {'units', 'nano', 'currency'} if money else {'units', 'nano'}
    if not isinstance(value, dict) or not value.keys() <= keys:
        raise BrokerResponseError('Invalid broker monetary or quotation value', code='number_shape', field=field)
    units = validate_int(value.get('units', 0), field=field, code='number_units')
    nano = validate_int(value.get('nano', 0), -999999999, 999999999, field=field, code='number_nano')
    if units*nano < 0:
        raise BrokerResponseError('Inconsistent broker decimal sign', code='number_sign', field=field)
    if money:
        currency = value.get('currency', '')
        # Proto3 can omit a default currency string in a zero-valued message.
        # This allowance is restricted to valuations; never assume a currency.
        if allow_zero_currency and units == 0 and nano == 0 and currency == '':
            return
        if not isinstance(currency, str) or not re.fullmatch(r'[A-Za-z]{3}', currency):
            # A price unit can be quarantined, never accepted as money.
            if (allow_unverified_price and field in ('price','yield')
                    and (field == 'yield' or price_location in ('operationPrice','fillPrice'))
                    and isinstance(currency,str) and len(currency) <= 32
                    and all(33 <= ord(c) <= 126 for c in currency)):
                return
            diagnostic_field = field
            if field == 'price' and price_location in ('operationPrice', 'fillPrice'):
                if 'currency' not in value:
                    shape = 'missing_zero' if units == 0 and nano == 0 else 'missing_nonzero'
                elif not isinstance(currency, str):
                    shape = 'invalid_type'
                elif currency == '':
                    shape = 'empty_zero' if units == 0 and nano == 0 else 'empty_nonzero'
                elif len(currency) > 64:
                    shape = 'format_oversized'
                elif currency != currency.strip():
                    shape = 'format_whitespace'
                elif currency == '%':
                    shape = 'unit_percent'
                elif currency.casefold() == 'pt':
                    shape = 'unit_pt'
                elif currency.casefold() == 'points':
                    shape = 'unit_points'
                elif not currency.isascii():
                    shape = 'format_unicode'
                elif currency.isalpha():
                    shape = 'format_ascii_alpha'
                elif currency.isdigit():
                    shape = 'format_ascii_digits'
                else:
                    shape = 'format_ascii_other'
                diagnostic_field = price_location + '_' + shape
            raise BrokerResponseError('Invalid broker currency', code='number_currency', field=diagnostic_field)


def normalize_aliases(value):
    if isinstance(value, list):
        return [normalize_aliases(item) for item in value]
    if not isinstance(value, dict):
        return value
    result = {}
    for key, item in value.items():
        canonical = re.sub(r'_([a-z])', lambda match: match[1].upper(), key)
        if canonical in result:
            raise BrokerResponseError('Conflicting broker field aliases', code='field')
        result[canonical] = normalize_aliases(item)
    return result


POSITION_TEXT = {'figi', 'instrumentType', 'instrumentUid', 'positionUid', 'ticker',
                 'classCode', 'assetUid', 'expirationDate'}
POSITION_QUOTES = {'quantity', 'quantityLots', 'expectedYield', 'expectedYieldFifo',
                   'dailyYieldRelative', 'averagePositionPricePt'}
POSITION_MONEY = {'averagePositionPrice', 'averagePositionPriceFifo', 'currentPrice',
                  'currentNkd', 'dailyYield', 'varMargin', 'varMarginSettled'}
VIRTUAL_POSITION_MONEY = {'averagePositionPrice', 'averagePositionPriceFifo', 'currentPrice', 'dailyYield'}
POSITION_INTS = {'balance', 'blocked'}
POSITION_FLAGS = {'exchangeBlocked', 'blockedByPosition'}


def validate_position(row, *, portfolio=False, valuation=False,allow_valuation_markers=False):
    # PortfolioPosition.blocked is bool; Positions*.blocked is an int64.
    # blockedLots belongs only to PortfolioPosition and is a Quotation.
    integers = set() if portfolio else POSITION_INTS
    flags = POSITION_FLAGS | {'blocked'} if portfolio else POSITION_FLAGS
    quotes = POSITION_QUOTES | {'blockedLots'} if portfolio else POSITION_QUOTES
    zero_currency_fields = POSITION_MONEY if portfolio else VIRTUAL_POSITION_MONEY
    if not row.keys() <= POSITION_TEXT | quotes | POSITION_MONEY | integers | flags:
        raise BrokerResponseError('Unsupported broker position field', code='field')
    if not any(isinstance(row.get(field), str) and row[field] for field in ('instrumentUid', 'figi', 'positionUid')):
        raise BrokerResponseError('Missing broker position identity', code='identity')
    for field in sorted(row):
        value=row[field]
        if field in quotes | POSITION_MONEY:
            from .tinvest_valuation import safe_valuation_marker
            if allow_valuation_markers is True and valuation and safe_valuation_marker(value,field):
                continue # Explicit nonnumeric unknown; never a validated MoneyValue.
            validate_decimal(value, money=field in POSITION_MONEY, allow_zero_currency=valuation and field in zero_currency_fields, field=field)
        elif field in integers:
            validate_int(value, field=field)
        elif field in flags and type(value) is not bool:
            raise BrokerResponseError('Invalid broker position flag', code='type')
        elif field in POSITION_TEXT and not isinstance(value, str):
            raise BrokerResponseError('Invalid broker position metadata', code='type')


OPERATION_STATES = {'OPERATION_STATE_UNSPECIFIED', 'OPERATION_STATE_EXECUTED',
                    'OPERATION_STATE_CANCELED', 'OPERATION_STATE_PROGRESS'}
OPERATION_TEXT = {'id', 'cursor', 'brokerAccountId', 'parentOperationId', 'name', 'date',
                  'type', 'state', 'instrumentUid', 'figi', 'instrumentType', 'instrumentKind',
                  'positionUid', 'ticker', 'classCode', 'cancelDateTime', 'cancelReason',
                  'assetUid', 'description'}
OPERATION_MONEY_ORDER = ('payment','commission','accruedInt','price','yield')
OPERATION_MONEY = frozenset(OPERATION_MONEY_ORDER)
OPERATION_COUNTS = {'quantity', 'quantityDone', 'quantityRest'}


def validate_operation(row, *, quarantine_price_units=False, quarantine_identity=False):
    if not row.keys() <= OPERATION_TEXT | OPERATION_MONEY | OPERATION_COUNTS | {'yieldRelative', 'tradesInfo', 'childOperations'}:
        raise BrokerResponseError('Unsupported broker operation field', code='field')
    for field in OPERATION_MONEY_ORDER:
        validate_decimal(row.get(field), money=True, field=field, price_location='operationPrice' if field == 'price' else None, allow_unverified_price=quarantine_price_units and field in ('price','yield'))
    validate_decimal(row.get('yieldRelative'), field='yieldRelative')
    for field in sorted(OPERATION_COUNTS):
        if field in row:
            validate_int(row[field], 0, field=field)
    for field in sorted(OPERATION_TEXT):
        if field in row and not isinstance(row[field], str):
            raise BrokerResponseError('Invalid broker operation metadata', code='type')
    if 'state' in row and row['state'] not in OPERATION_STATES:
        raise BrokerResponseError('Unsupported broker operation state', code='type')
    if 'type' in row and not re.fullmatch(r'OPERATION_TYPE_[A-Z0-9_]+', row['type']):
        raise BrokerResponseError('Invalid broker operation type', code='type')
    validate_children(row.get('childOperations'),quarantine_identity=quarantine_identity)
    trades_info = row.get('tradesInfo')
    if trades_info is not None:
        if not isinstance(trades_info, dict) or not trades_info.keys() <= {'trades'}:
            raise BrokerResponseError('Invalid broker executions', code='type')
        trades = trades_info.get('trades', [])
        if not isinstance(trades, list):
            raise BrokerResponseError('Invalid broker executions', code='type')
        for trade in trades:
            if not isinstance(trade, dict) or not trade.keys() <= {'num', 'date', 'quantity', 'price', 'yield', 'yieldRelative'}:
                raise BrokerResponseError('Unsupported broker execution field', code='field')
            if any(field in trade and not isinstance(trade[field], str) for field in ('num', 'date')):
                raise BrokerResponseError('Invalid broker execution metadata', code='type')
            if 'quantity' in trade:
                validate_int(trade['quantity'], 0, field='quantity')
            for field in ('price', 'yield'):
                validate_decimal(trade.get(field), money=True, field=field, price_location='fillPrice' if field == 'price' else None, allow_unverified_price=quarantine_price_units and field in ('price','yield'))
            validate_decimal(trade.get('yieldRelative'), field='yieldRelative')


def validate_children(children, *, quarantine_identity=False):
    # Current ChildOperationItem has exactly instrumentUid and payment.
    # Its payment is retained as detail, without assuming additivity.
    if children is None:
        return
    if not isinstance(children, list):
        raise BrokerResponseError('Invalid broker child operations', code='child_operations')
    if len(children) > MAX_CHILDREN_PER_PARENT:
        raise BrokerResponseError('Broker child operation limit exceeded', code='limit')
    for child in children:
        if isinstance(child,dict) and 'instrumentUid' not in child and quarantine_identity:
            raise BrokerResponseError('Missing child UID',code='identity_child_uid_missing')
        if not isinstance(child, dict) or not {'instrumentUid', 'payment'} <= child.keys():
            raise BrokerResponseError('Incomplete broker child operation', code='child_operations')
        if not child.keys() <= {'instrumentUid', 'payment'}:
            raise BrokerResponseError('Unsupported broker child operation field', code='field')
        if not isinstance(child['instrumentUid'],str):
            raise BrokerResponseError('Invalid child UID type',code='identity_child_uid_type' if quarantine_identity else 'identity')
        if not child['instrumentUid'].strip() and quarantine_identity and len(child['instrumentUid'])>256:
            raise BrokerResponseError('Blank child UID too large',code='limit')
        if not child['instrumentUid'].strip() and not quarantine_identity:
            raise BrokerResponseError('Missing broker child instrument identity',code='identity')
        if not isinstance(child['payment'], dict):
            raise BrokerResponseError('Missing broker child payment', code='child_operations')
        validate_decimal(child['payment'], money=True, field='payment')
