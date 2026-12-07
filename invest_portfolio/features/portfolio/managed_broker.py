"""Account enrolment and bounded, durable read-only broker refreshes."""
from contextlib import closing
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from hashlib import sha256
import json
from pathlib import Path
import sqlite3
import ssl
from threading import Lock
from time import monotonic, sleep
from uuid import uuid4
from urllib.error import URLError

from runtime.secrets import SecretProtectionError, protect_bytes, unprotect_bytes
from ._cash40.paced_broker_worker import segment_worker
from ._cash40.tinvest_candidate_transport import CandidateTransport
from ._cash40.tinvest_direct_route import DirectRoute
from ._cash40.tinvest_readonly import BrokerReadError, TInvestReader, safe_diagnostic
from ._cash40.tinvest_sync import Store, SyncError, checked_directory, stamp


class BrokerSetupError(ValueError):
    pass


class BrokerRefreshError(BrokerSetupError):
    MESSAGES = {
        'timeout': 'Т-Банк не ответил вовремя. Проверьте доступ к API по выбранному сетевому маршруту.',
        'network': 'Нет соединения с API Т-Банка по выбранному сетевому маршруту.',
        'tls': 'Сертификат API Т-Банка не прошёл проверку.',
        'access': 'Т-Банк не подтвердил доступ к счёту.',
    }

    def __init__(self, code):
        reason = (code or '').rsplit(':', 1)[-1]
        super().__init__(self.MESSAGES.get(reason, 'Загрузка прервана. Последний сохранённый снимок доступен.'))


@dataclass(frozen=True)
class RefreshProgress:
    stage: str
    account: str | None = None
    accounts: tuple[tuple[str, str], ...] = ()


def market_day_changes(last_prices, close_prices, instrument_ids, observed_at, *, levels=False):
    from .bank_view import MOSCOW_TIME, quantity

    today = observed_at.astimezone(MOSCOW_TIME).date()

    def dated_price(row, price_key, time_key):
        try:
            at = datetime.fromisoformat(row[time_key])
            price = quantity(row[price_key])
            if at.utcoffset() is not None and at <= observed_at and price and price.is_finite() and price > 0:
                return at.astimezone(MOSCOW_TIME), price
        except (KeyError, TypeError, ValueError, ArithmeticError):
            pass
        return None

    closes = {}
    for row in close_prices:
        if not isinstance(row, dict):
            continue
        uid = row.get('instrumentUid')
        if uid not in instrument_ids:
            continue
        candidates = [dated_price(row, 'eveningSessionPrice', 'eveningSessionPriceTime'),
                      dated_price(row, 'price', 'time')]
        prior = [candidate for candidate in candidates if candidate and 1 <= (today - candidate[0].date()).days <= 7]
        if prior:
            closes[uid] = max(prior, key=lambda item: item[0])
    changes = {}
    for row in last_prices:
        if not isinstance(row, dict):
            continue
        uid = row.get('instrumentUid')
        if uid not in instrument_ids:
            continue
        latest = dated_price(row, 'price', 'time')
        if latest is None or latest[0].date() != today:
            continue
        at, price = latest
        close = closes.get(uid)
        if levels:
            changes[uid] = (at, price, close[1] if close else None, close[0].date() if close else None)
        elif close:
            changes[uid] = ((price - close[1]) / close[1] * 100, at)
    return changes


def account_name(text):
    return ' '.join(''.join(ch for ch in str(text or '') if ch.isprintable()).split())[:100]


def checked_transport(root, direct):
    trust = Path(root) / 'broker-valuation-module-20261116/trust'
    try:
        with (trust / 'russian_trusted_root_ca.candidate.pem').open('rb') as pem, (trust / 'chain-crls.pem').open('rb') as crls:
            root_cert, revocations = pem.read(8193), crls.read(16385)
    except OSError:
        raise BrokerSetupError('Файлы проверки сертификата Т-Банка недоступны.') from None
    try:
        return CandidateTransport(root_cert, revocations, route=DirectRoute(16, '192.168.1.144') if direct else None,
                                  market_quotes=True)
    except OSError:
        raise BrokerSetupError('Прямой маршрут к Т-Банку недоступен.' if direct else
                               'Не удалось подготовить защищённое соединение.') from None
    except ValueError:
        raise BrokerSetupError('Файлы проверки сертификата Т-Банка не прошли проверку.') from None


def check_connection(transport, direct):
    try:
        if transport.preflight():
            return
    except (URLError, OSError) as error:
        reason = getattr(error, 'reason', error)
        if isinstance(reason, ssl.SSLCertVerificationError):
            message = ('Срок списка отзыва сертификатов истёк. Требуется проверенное обновление модуля.'
                       if getattr(reason, 'verify_code', None) == 12 else 'Сертификат Т-Банка не прошёл проверку.')
        elif isinstance(reason, TimeoutError):
            message = ('Т-Банк не ответил через прямой маршрут.' if direct else
                       'Т-Банк не ответил через системный маршрут. Выберите «Прямо к Т-Банку».')
        else:
            message = 'Не удалось установить соединение с Т-Банком по выбранному маршруту.'
        raise BrokerSetupError(message) from None
    raise BrokerSetupError('Т-Банк вернул неожиданный ответ при проверке соединения. Токен не отправлен.')


class SegmentReply:
    def send(self, value):
        self.value = value

    def close(self):
        pass


class ManagedBroker:
    def __init__(self, profile, transport_factory, *, protect=protect_bytes, unprotect=unprotect_bytes,
                 store_factory=Store, sleep_for=sleep):
        self.directory = Path(profile) / 'broker-accounts'
        checked_directory(self.directory)
        self.database = self.directory / 'connections.sqlite'
        self.transport_factory = transport_factory
        self.protect = protect
        self.unprotect = unprotect
        self.store_factory = store_factory
        self.sleep = sleep_for
        self.refresh_lock = Lock()
        self.last_refresh_results = {}
        self.historical_status = ''
        self.refresh_failure_status = ''
        self.directory.mkdir(exist_ok=True)
        with closing(self.connect()) as db, db:
            db.execute("""
                CREATE TABLE IF NOT EXISTS connections (
                    id TEXT PRIMARY KEY,
                    fingerprint TEXT NOT NULL UNIQUE,
                    name TEXT NOT NULL,
                    credentials BLOB NOT NULL
                )
            """)
            db.execute('CREATE TABLE IF NOT EXISTS cooldown (id TEXT PRIMARY KEY, until REAL NOT NULL)')

    def connect(self):
        db = sqlite3.connect(self.database)
        db.row_factory = sqlite3.Row
        db.execute('PRAGMA trusted_schema=OFF')
        return db

    def accounts(self):
        with closing(self.connect()) as db:
            return [dict(row) for row in db.execute('SELECT id, name FROM connections ORDER BY name, id')]

    def read_market_changes(self, instrument_ids, *, levels=False):
        instruments = sorted(set(instrument_ids))
        if not instruments:
            return {}

        def read(reader):
            changes = {}
            for start in range(0, len(instruments), 100):
                batch = instruments[start:start + 100]
                prices = reader._read('MarketDataService/GetLastPrices',
                                      {'instrumentId': batch, 'lastPriceType': 'LAST_PRICE_EXCHANGE'})
                closes = reader._read('MarketDataService/GetClosePrices',
                                      {'instruments': [{'instrumentId': uid} for uid in batch]})
                changes.update(market_day_changes(prices['lastPrices'], closes['closePrices'],
                                                  set(batch), datetime.now(timezone.utc), levels=levels))
            return changes

        return self._read_market_data(read)

    def read_position_marks(self, instrument_ids):
        return self.read_market_changes(instrument_ids, levels=True)

    def read_heatmap_futures(self, instrument_ids):
        from ._cash40.paced_broker_worker import Clock, read_futures_quotes

        portfolio = {'positions': [{'instrumentUid': uid, 'instrumentType': 'futures'}
                                   for uid in dict.fromkeys(instrument_ids)]}
        return self._read_market_data(lambda reader: read_futures_quotes(reader, portfolio, Clock()))

    def read_heatmap_comparisons(self, instrument_ids, cutoff, zone):
        from .heatmap_market import market_comparisons

        instruments = tuple(dict.fromkeys(instrument_ids))
        return self._read_market_data(lambda reader: market_comparisons(reader, instruments, cutoff, zone))

    def security_reference(self):
        from .security_reference import load

        return load(self.directory)

    def refresh_security_reference(self, positions, today, *, name_uids=()):
        from .security_reference import collect, pending_names, publish, reference_jobs, register

        if not positions and not name_uids:
            return {}
        saved = self.security_reference()
        registered = register(positions, saved, today)
        publish(self.directory, registered)
        saved.update(registered)
        names = pending_names((*name_uids, *(uid for uid, _ in positions)), saved, today)
        if not names and not reference_jobs(positions, saved, today):
            return registered
        entries = self._read_market_data(lambda reader: collect(reader, positions, saved, today, name_uids=names))
        publish(self.directory, entries)
        return {**registered, **entries}

    def read_instrument_names(self, instrument_ids):
        instruments = tuple(dict.fromkeys(instrument_ids))[:30]
        if not instruments:
            return {}

        def read(reader):
            names = {}
            for uid in instruments:
                try:
                    result = reader._read('InstrumentsService/GetInstrumentBy', {
                        'idType': 'INSTRUMENT_ID_TYPE_UID', 'id': uid,
                    }).get('instrument')
                except BrokerReadError as error:
                    if getattr(error, 'status', None) != 404:
                        break
                    continue
                if not isinstance(result, dict) or result.get('uid') != uid:
                    continue
                raw_name = result.get('name')
                if isinstance(raw_name, str):
                    name = ' '.join(raw_name.split())
                    ticker = result.get('ticker')
                    if (name and len(name) <= 160 and name.isprintable()
                            and name.casefold() not in {str(ticker).casefold(), uid.casefold()}):
                        names[uid] = name
            return names

        return self._read_market_data(read)

    def _read_market_data(self, read):
        with closing(self.connect()) as db:
            links = db.execute(
                'SELECT fingerprint, credentials FROM connections LEFT JOIN cooldown USING(id) '
                'WHERE cooldown.until IS NULL OR cooldown.until <= ? ORDER BY connections.id LIMIT 2',
                (datetime.now(timezone.utc).timestamp(),),
            ).fetchall()
        if not links:
            raise BrokerSetupError('Нет доступного подключения для запроса котировок Т-Банка.')
        deadline = monotonic() + 25
        for link in links:
            reader = None
            try:
                credential = json.loads(self.unprotect(link['credentials']))
                if sha256(credential['remote'].encode()).hexdigest() != link['fingerprint']:
                    continue
                transport = self.transport_factory(credential['direct'])
                reader = TInvestReader(credential['token'], single_account=True, opener=transport, market_quotes=True)
                reader._deadline = deadline
                reader._remaining_bytes = 8 * 1024 * 1024
                return read(reader)
            except BrokerReadError as error:
                if getattr(error, 'status', None) == 429:
                    raise BrokerSetupError('Т-Банк ограничил запросы котировок. Следующая проверка через 5 минут.') from None
            except (BrokerSetupError, SecretProtectionError, OSError, KeyError, TypeError, ValueError, ArithmeticError):
                pass
            finally:
                if reader is not None:
                    reader._token = None
        raise BrokerSetupError('Не удалось получить котировки через API Т-Банка.')

    def discover(self, token, direct):
        token = token.strip()
        if not token or len(token) > 4096 or not token.isascii() or any(not 33 <= ord(ch) <= 126 for ch in token):
            raise BrokerSetupError('Проверьте формат токена.')
        transport = self.transport_factory(direct)
        check_connection(transport, direct)
        reader = TInvestReader(token, single_account=True, opener=transport)
        try:
            try:
                row, = reader.accounts()
            except BrokerReadError as error:
                reason = safe_diagnostic('accounts', error).split(':')[1]
                message = {
                    'access': 'Т-Банк отклонил токен или его права. Нужен действующий токен «Только чтение».',
                    'scope': 'Токен должен открывать ровно один действующий счёт Т-Банка.',
                    'throttled': 'Т-Банк ограничил частоту запросов. Повторите попытку позже.',
                    'timeout': 'Соединение проверено, но Т-Банк не успел ответить на запрос счёта.',
                    'network': 'Соединение прервалось во время поиска счёта.',
                    'tls': 'Сертификат Т-Банка не прошёл проверку при поиске счёта.',
                    'unavailable': 'Т-Банк временно не смог обработать запрос счёта.',
                }.get(reason, 'Т-Банк вернул неожиданный ответ на запрос счёта.')
                raise BrokerSetupError(message) from None
            remote = row['id']
            try:
                opened = stamp(row.get('openedDate'))
                if datetime.fromisoformat(opened) >= datetime.now(timezone.utc):
                    raise ValueError()
            except (TypeError, ValueError):
                raise BrokerSetupError('Т-Банк не предоставил подтверждённую дату открытия счёта.') from None
            name = account_name(row.get('name')) or 'Счёт Т-Инвестиций'
            try:
                sealed = self.protect(json.dumps({'token': token, 'remote': remote, 'opened': opened, 'direct': direct}).encode())
            except SecretProtectionError:
                raise BrokerSetupError('Windows не смогла зашифровать токен. Счёт не добавлен.') from None
            return {'name': name, 'last4': remote[-4:], 'fingerprint': sha256(remote.encode()).hexdigest(),
                    'credentials': sealed}
        finally:
            reader._token = None

    def existing(self, draft):
        with closing(self.connect()) as db:
            row = db.execute('SELECT id, name FROM connections WHERE fingerprint=?', (draft['fingerprint'],)).fetchone()
            return dict(row) if row else None

    def save(self, draft, name, *, replace=False):
        name = account_name(name)
        if not name:
            raise BrokerSetupError('Укажите название счёта.')
        local = uuid4().hex
        try:
            with closing(self.connect()) as db, db:
                if replace:
                    changed = db.execute('UPDATE connections SET name=?, credentials=? WHERE fingerprint=? RETURNING id',
                                         (name, draft['credentials'], draft['fingerprint'])).fetchone()
                    if changed is None:
                        raise BrokerSetupError('Счёт больше не подключён. Добавьте его заново.')
                    local = changed['id']
                else:
                    db.execute('INSERT INTO connections VALUES (?,?,?,?)',
                               (local, draft['fingerprint'], name, draft['credentials']))
        except sqlite3.IntegrityError:
            raise BrokerSetupError('Этот счёт Т-Банка уже добавлен.') from None
        return local

    def projection(self, local):
        path = self.directory / local
        if not path.exists():
            return None
        store = self.store_factory(path, environment='real', read_only=True)
        try:
            store.db.execute('BEGIN')
            bound = store.bound_account()
            with closing(self.connect()) as db:
                link = db.execute('SELECT fingerprint FROM connections WHERE id=?', (local,)).fetchone()
            if bound and link and sha256(bound['id'].encode()).hexdigest() == link['fingerprint'] and store.checkpoint(bound['id']):
                result = store.projection(bound['id'])
                result['portfolio_observations'] = store.portfolio_observations(bound['id'])
                return result
            return None
        finally:
            store.close()

    def refresh_with_progress(self, progress, on_update, *, account_id=None):
        return self.refresh(progress, on_update=on_update, account_id=account_id)

    def refresh(self, progress, *, on_update=None, account_id=None):
        def report(stage, account=None, *, accounts=()):
            if on_update is not None:
                on_update(RefreshProgress(stage, account, accounts))

        if not self.refresh_lock.acquire(blocking=False):
            raise BrokerSetupError('Обновление уже идёт.')
        try:
            self.historical_status = ''
            self.refresh_failure_status = ''
            failures = {}
            with closing(sqlite3.connect(self.directory / 'refresh.sqlite', timeout=0)) as lease, lease:
                try:
                    lease.execute('BEGIN IMMEDIATE')
                except sqlite3.OperationalError:
                    raise BrokerSetupError('Обновление уже идёт в другом окне.') from None
                with closing(self.connect()) as db:
                    query = 'SELECT id, name, fingerprint, credentials FROM connections'
                    accounts = (list(db.execute(query + ' ORDER BY name, id')) if account_id is None
                                else list(db.execute(query + ' WHERE id = ?', (account_id,))))
                if account_id is not None and not accounts:
                    raise BrokerSetupError('Счёт больше не подключён.')
                report('accounts', accounts=tuple((item['id'], item['name']) for item in accounts))
                results = []
                refresh_results = {}
                history_accounts = []
                for index, item in enumerate(accounts, 1):
                    progress(f'{item["name"]} · {index} из {len(accounts)}')
                    report('downloading', item['id'])
                    try:
                        history_changed = self.refresh_account(item)
                    except Exception as error:
                        # Earlier published data remains readable. Worker exceptions may include sensitive details.
                        if isinstance(error, BrokerRefreshError):
                            failures.setdefault(str(error), []).append(item['name'])
                        results.append((item['name'], False))
                        refresh_results[item['id']] = False
                        report('failed', item['id'])
                    else:
                        results.append((item['name'], True))
                        refresh_results[item['id']] = True
                        if history_changed is not False:
                            history_accounts.append(item['id'])
                        report('downloaded', item['id'])
                self.last_refresh_results = (refresh_results if account_id is None
                                             else {**self.last_refresh_results, **refresh_results})
                self.refresh_failure_status = ' '.join(
                    message if len(names) == len(accounts) else f'{", ".join(names)}: {message}'
                    for message, names in failures.items())
                if history_accounts:
                    progress('Пересчитываем помесячную стоимость…')
                    report('history_running')
                    quotes = False
                    try:
                        from .bank_history_replay import rebuild_published_history

                        if account_id is not None:
                            rebuilt, quotes = rebuild_published_history(self, account_id=account_id)
                        elif len(history_accounts) == len(accounts):
                            rebuilt, quotes = rebuild_published_history(self)
                        else:
                            reports = [rebuild_published_history(self, account_id=key) for key in history_accounts]
                            rebuilt = all(ok for ok, _ in reports)
                            quotes = all(current for _, current in reports)
                        if rebuilt:
                            self.historical_status = ('История пересчитана.' if quotes else
                                                      'История пересчитана по сохранённым котировкам.')
                    except Exception:
                        # A history failure must not hide a published broker snapshot.
                        pass
                    if not self.historical_status:
                        self.historical_status = 'Сохранённая история доступна. Пересчёт не завершён.'
                        report('history_failed')
                    else:
                        report('history_done' if quotes else 'history_cached')
                else:
                    report('history_skipped')
                    if any(ok for _, ok in results):
                        self.historical_status = 'Сохранённые оценки закрытых месяцев актуальны.'
                return results
        finally:
            self.refresh_lock.release()

    def read_historical_bond_quotes(self, local, dates):
        from .bank_history_replay import historical_bond_quote

        with closing(self.connect()) as db:
            link = db.execute('SELECT fingerprint, credentials FROM connections WHERE id=?', (local,)).fetchone()
            pause = db.execute('SELECT until FROM cooldown WHERE id=?', (local,)).fetchone()
        if link is None or pause and pause['until'] > datetime.now(timezone.utc).timestamp():
            return []
        credential = json.loads(self.unprotect(link['credentials']))
        if sha256(credential['remote'].encode()).hexdigest() != link['fingerprint']:
            return []
        transport = self.transport_factory(credential['direct'])
        check_connection(transport, credential['direct'])
        reader = TInvestReader(credential['token'], single_account=True, opener=transport, market_quotes=True)
        try:
            quotes = []
            for day in dates:
                try:
                    quote = historical_bond_quote(reader, day)
                except BrokerReadError:
                    break
                if quote is not None:
                    quotes.append(quote)
            return quotes
        finally:
            reader._token = None

    def read_historical_share_quotes(self, local, instruments):
        from .bank_history_replay import historical_share_quotes

        with closing(self.connect()) as db:
            link = db.execute('SELECT fingerprint, credentials FROM connections WHERE id=?', (local,)).fetchone()
            pause = db.execute('SELECT until FROM cooldown WHERE id=?', (local,)).fetchone()
        if link is None or pause and pause['until'] > datetime.now(timezone.utc).timestamp():
            return []
        credential = json.loads(self.unprotect(link['credentials']))
        if sha256(credential['remote'].encode()).hexdigest() != link['fingerprint']:
            return []
        transport = self.transport_factory(credential['direct'])
        check_connection(transport, credential['direct'])
        reader = TInvestReader(credential['token'], single_account=True, opener=transport, market_quotes=True)
        reader._deadline = monotonic() + 24
        reader._remaining_bytes = 8 * 1024 * 1024
        try:
            results = []
            for uid, ticker, dates in instruments[:20]:
                if monotonic() >= reader._deadline:
                    break
                try:
                    results.extend(historical_share_quotes(reader, uid, ticker, dates))
                except BrokerReadError as error:
                    if getattr(error, 'status', None) not in (400, 404):
                        break
                except (ValueError, KeyError, TypeError, ArithmeticError):
                    continue
            return results
        finally:
            reader._token = None

    def refresh_account(self, item):
        now = datetime.now(timezone.utc)
        with closing(self.connect()) as db:
            cooldown = db.execute('SELECT until FROM cooldown WHERE id=?', (item['id'],)).fetchone()
        if cooldown and cooldown['until'] > now.timestamp():
            raise BrokerSetupError('Действует пауза, запрошенная Т-Банком.')
        credential = json.loads(self.unprotect(item['credentials']))
        remote, opened = credential['remote'], credential['opened']
        if sha256(remote.encode()).hexdigest() != item['fingerprint']:
            raise BrokerSetupError('Привязка счёта не подтверждена.')
        transport = self.transport_factory(credential['direct'])
        store = self.store_factory(self.directory / item['id'], environment='real')
        try:
            cutoff = stamp(datetime.now(timezone.utc))
            run = store.resume(remote)
            if run is not None and datetime.fromisoformat(store._run(run)[3]) < datetime.now(timezone.utc) - timedelta(days=1):
                store.cancel(run)
                run = None
            if run is None:
                run = store.begin(remote, opened, cutoff, incremental=True)
            target = store._run(run)[3]
            epoch = uuid4().hex
            rate = None
            from .bank_view import event_asset_kind
            previous = store.projection(remote) if store.checkpoint(remote) else {}
            archive = {}
            for event in reversed(previous.get('operations', ())):
                uid, kind = event.get('instrumentUid'), event_asset_kind(event)
                if uid and kind in ('option', 'futures'):
                    archive[uid] = kind
                if len(archive) >= 32:
                    break
            for _ in range(24):
                jobs = store.pending(run)
                reply = SegmentReply()
                segment_worker(reply, credential['token'], remote, jobs=jobs, opened=opened, run=run,
                               epoch=epoch, target=target, transport=transport, rate_state=rate,
                               include_withdrawal=True, include_evening_closes=True,
                               previous_schedules=previous.get('payout_schedules', {}),
                               previous_futures=previous.get('future_quotes', {}),
                               previous_specs=previous.get('derivative_specs', {}), archive=tuple(archive.items()),
                               optional_budget=5 if previous else None)
                kind, result = reply.value
                if kind != 'paced_segment':
                    raise BrokerSetupError('Этап загрузки не подтверждён.')
                for (window, payload), expected in zip(result['windows'], jobs, strict=False):
                    if tuple(window) != tuple(expected):
                        raise BrokerSetupError('Получен ответ за другой период.')
                    store.stage_history(run, window, payload, epoch=epoch)
                if result['state'] == 'complete':
                    store.stage_finalization(run, result['holdings'], epoch=epoch,
                                             evening_closes=result.get('evening_closes'),
                                             future_quotes=result.get('future_quotes'),
                                             payout_schedules=result.get('payout_schedules'),
                                             derivative_specs=result.get('derivative_specs'))
                    try:
                        store.publish(run, preserve_executed=True)
                    except SyncError as error:
                        if str(error) == 'executed_history_changed':
                            store.cancel(run)
                            raise BrokerSetupError('Ранее сохранённые операции не совпали с ответом Т-Банка. '
                                                   'Сохранённый снимок доступен.') from None
                        raise
                    rate = result['rate']
                    if rate and (rate['blocked'] or rate['attempt']):
                        with closing(self.connect()) as db, db:
                            db.execute('INSERT OR REPLACE INTO cooldown VALUES (?,?)',
                                       (item['id'], datetime.now(timezone.utc).timestamp() + rate['delay_seconds']))
                    return self._closed_months_changed(store, remote, previous, target)
                rate = result['rate']
                if rate and (rate['blocked'] or (result['code'] or '').endswith(':throttled')):
                    delay = 86400 if rate['blocked'] else max(1, rate['delay_seconds'])
                    with closing(self.connect()) as db, db:
                        db.execute('INSERT OR REPLACE INTO cooldown VALUES (?,?)',
                                   (item['id'], datetime.now(timezone.utc).timestamp() + delay))
                    raise BrokerSetupError('Т-Банк запросил паузу.')
                if result['code'] == 'operations:limit' and not result['windows'] and jobs:
                    store.split_pending(run, jobs[0])
                elif result['code'] or not result['windows']:
                    raise BrokerRefreshError(result['code'])
                if rate:
                    self.sleep(rate['delay_seconds'])
                    rate = dict(rate, delay_seconds=0)
            raise BrokerSetupError('Загрузка сохранена промежуточно. Нажмите «Обновить» для продолжения.')
        finally:
            store.close()

    def _closed_months_changed(self, store, remote, previous, target):
        from .api_portfolio_history import FILENAME
        from .bank_history_replay import market_day
        if not previous or not (self.directory.parent / FILENAME).is_file():
            return True
        prior = previous.get('history_coverage', {}).get('target')
        end = market_day(target).replace(day=1)
        if not prior or market_day(prior).replace(day=1) != end:
            return True

        def closed_months(payload):
            return {event['id']: event for event in payload.get('operations', ())
                    if event.get('id') and event.get('date') and market_day(event['date']) < end}

        return closed_months(previous) != closed_months(store.projection(remote))
