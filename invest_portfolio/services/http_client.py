"""Bounded HTTP requests with per-source cooldown and explicit offline mode."""
from contextlib import contextmanager
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
from threading import local
from urllib.parse import urlsplit
import math

import requests
from requests.adapters import HTTPAdapter
from urllib3.util.retry import Retry

from services.http_policy import (
    RefreshCancelled, SourceUnavailable, source_circuit,
)


class OfflineModeError(RuntimeError):
    pass


_network_enabled = True
_default_timeout = (3.0, 10.0)
_session_state = local()


def set_network_enabled(enabled: bool):
    global _network_enabled
    _network_enabled = bool(enabled)


def configure_http_client(*, timeout_sec=10):
    """Existing API timeout setting; invalid persisted values use a safe default."""
    global _default_timeout
    try:
        value = float(timeout_sec)
        if not math.isfinite(value) or not 1 <= value <= 60:
            raise ValueError('Invalid timeout')
    except (TypeError, ValueError):
        value = 10.0
    _default_timeout = (min(3.0, value), value)


@contextmanager
def request_scope(*, cancelled):
    previous = getattr(_session_state, 'cancelled', None)
    previous_sources = getattr(_session_state, 'sources', None)
    sources = set()
    _session_state.cancelled = cancelled
    _session_state.sources = sources
    try:
        yield sources
    finally:
        _session_state.cancelled = previous
        _session_state.sources = previous_sources


def _check_access():
    if not _network_enabled:
        raise OfflineModeError('Сетевые запросы отключены для этого запуска')
    cancelled = getattr(_session_state, 'cancelled', None)
    if cancelled is not None and cancelled():
        raise RefreshCancelled('Обновление остановлено')


def _source(url):
    parsed = urlsplit(url)
    if parsed.scheme not in ('https', 'http') or not parsed.hostname:
        raise ValueError('An HTTP(S) source is required')
    return parsed.hostname.lower()


def _retry_after(response):
    value = response.headers.get('Retry-After', '')
    try:
        return max(0, float(value)) if math.isfinite(float(value)) else 0
    except (TypeError, ValueError):
        try:
            date = parsedate_to_datetime(value)
            if date.tzinfo is None:
                date = date.replace(tzinfo=timezone.utc)
            return max(0, (date - datetime.now(timezone.utc)).total_seconds())
        except (TypeError, ValueError, OverflowError):
            return 0


def _make_session() -> requests.Session:
    session = requests.Session()
    # Recovery belongs to the shared circuit/scheduler, not to each asset request.
    retry = Retry(total=0, connect=0, read=0, status=0)
    adapter = HTTPAdapter(max_retries=retry)
    session.mount('http://', adapter)
    session.mount('https://', adapter)
    session.max_redirects = 5
    session.headers.update({
        'User-Agent': ('Mozilla/5.0 (Windows NT 10.0; Win64; x64) '
                       'AppleWebKit/537.36 Chrome/122.0 Safari/537.36'),
        'Accept': 'application/json, text/plain, */*',
    })
    return session


def _get_session() -> requests.Session:
    session = getattr(_session_state, 'session', None)
    if session is None:
        session = _make_session()
        _session_state.session = session
    return session


def get(url: str, params: dict = None, timeout=None,
        *, _confirm_response=True, **kwargs) -> requests.Response:
    _check_access()  # Before acquiring a circuit slot or creating a network session.
    source = _source(url)
    sources = getattr(_session_state, 'sources', None)
    if sources is not None:
        sources.add(source)
    generation = source_circuit.acquire(source)
    try:
        try:
            response = _get_session().get(
                url, params=params,
                timeout=_default_timeout if timeout is None else timeout,
                verify=True, **kwargs,
            )
        except requests.RequestException as exc:
            source_circuit.failure(source, generation)
            reason = 'timeout' if isinstance(exc, requests.Timeout) else 'connection_error'
            raise SourceUnavailable(source, reason) from None
        response._investments_source_generation = generation
        if response.status_code == 429 or response.status_code >= 500:
            source_circuit.failure(source, generation, retry_after=_retry_after(response))
        elif _confirm_response or not response.ok:
            # A bad instrument (404) does not mean its host is offline.
            source_circuit.success(source, generation)
        _check_access()
        return response
    except BaseException:
        source_circuit.release_probe(source, generation)
        raise


def get_json(url: str, params: dict = None, timeout=None,
             *, raise_on_error=False) -> dict | None:
    """Legacy optional response or strict, sanitized provider failure.

    Destructive metadata updates must use strict mode. A missing/failed response
    must never masquerade as a confirmed empty schedule.
    """
    response = None
    try:
        response = get(url, params=params, timeout=timeout, _confirm_response=False)
        if not response.ok:
            raise SourceUnavailable(_source(url), f'http_{response.status_code}')
        try:
            data = response.json()
        except ValueError:
            source_circuit.failure(_source(url), response._investments_source_generation)
            raise SourceUnavailable(_source(url), 'invalid_json') from None
        if not isinstance(data, dict):
            source_circuit.failure(_source(url), response._investments_source_generation)
            raise SourceUnavailable(_source(url), 'invalid_json_shape')
        source_circuit.success(_source(url), response._investments_source_generation)
        _check_access()
        return data
    except (OfflineModeError, RefreshCancelled):
        raise
    except SourceUnavailable:
        if raise_on_error:
            raise
        return None
    finally:
        if response is not None:
            source_circuit.release_probe(_source(url), response._investments_source_generation)
