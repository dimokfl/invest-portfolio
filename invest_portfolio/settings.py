"""Единая система настроек приложения."""
import json
from copy import deepcopy
from runtime.bindings import BoundProxy
from runtime.secrets import protect_settings, unprotect_settings
from pathlib import Path
from typing import Any, Dict
from PyQt6.QtCore import QObject, pyqtSignal


SETTINGS_PATH = Path(__file__).parent / "data" / "settings.json"


DEFAULTS: Dict[str, Any] = {
    # API
    'alor_token': '',
    'enable_moex': True,
    'enable_spbex': True,
    'api_timeout_sec': 10,
    'api_cache_ttl_min': 60,
    'save_api_cache': True,
    'prefer_manual_override': True,

    # Налоги
    'tax_rate': 0.13,
    'iis_tax_free': True,

    # Обновление цен
    'auto_refresh_on_startup': True,
    'auto_refresh_interval_min': 60,
    '_auto_refresh_migration_version': 1,
    'last_market_refresh_attempt_at': None,
    'last_market_refresh_success_at': None,

    # Логика архивации
    'auto_archive_on_zero': True,
    'show_archived_by_default': False,
    'archived_opacity': 0.5,

    # Отображение
    'theme': 'classic',   # classic | modern | minimal | dark
    'last_used_account_id': None,   # последний счёт для новых операций
    'currency_symbol': '₽',
    'date_format': 'dd.MM.yyyy',

    # Цвета
    'color_positive': '#10B981',
    'color_negative': '#EF4444',

    # ─── Шрифты ─── (7 областей по номерам блоков)
    'font_family': 'Segoe UI',
    'font_sidebar_size': 12,     # Блок 1 — Боковое меню
    'font_value_size': 11,       # Блок 2 — Основное заполняемое поле (таблицы)
    'font_result_size': 11,      # Блок 3 — Правый блок с результатом (счётчик)
    'font_topbar_size': 10,      # Блок 4 — Верхний блок с тремя виджетами
    'font_button_size': 11,      # Блок 5 — Блок кнопок
    'font_header_size': 10,      # Блок 6 — Название таблиц (заголовки столбцов)
    'font_info_size': 11,        # Блок 7 — Правый блок с доп. информацией

    # Разное
    'floater_distinct_font': False,
    'show_row_numbers_with_zeros': True,
    'auto_column_width': True,
    'column_widths': {},   # {table_key: {header_text: width}}
    'column_resize_mode': 'accordion',   # 'accordion' | 'right_fixed'

    # Запоминание галочек
    'bonds_show_archived': False,
    'stocks_show_archived': False,
    'stocks_include_dividends': False,
    'options_show_archived': False,
    'futures_show_archived': False,

    # Уведомления
    'show_coupon_alerts': True,
    'coupon_alert_days_ahead': 7,
    'enable_tooltips': True,
    'confirm_before_delete': True,

    # Обслуживание
    'last_import_path': '',
    'last_export_path': '',
    'backup_on_startup': True,
    'backup_keep_count': 10,

    # Счета
    'accounts': [
        {'key': 'ОСН', 'label': 'Основной', 'iis': False,
         'style': {'italic': False, 'bold': False,
                   'text_color': '', 'bg_color': ''}},
        {'key': 'ИИС', 'label': 'ИИС', 'iis': True,
         'style': {'italic': True, 'bold': False,
                   'text_color': '', 'bg_color': ''}},
    ],

    # Столбцы облигаций
    'visible_bond_columns': [
        'num', 'name', 'ticker', 'issue_date', 'maturity_date',
        'years_left', 'amortization', 'offer',
        'coupon_type', 'bond_type', 'rating', 'currency',
        'nominal',                                     # ← добавили
        'coupon_rub', 'coupon_pct', 'price_avg', 'price_current',
        'sum_buy', 'share', 'sum_current', 'delta_rub', 'delta_pct',
        'source', 'reg_number'
    ],

    # Столбцы акций
    'visible_stock_columns': [
        'num', 'name', 'ticker', 'price_avg', 'price_current',
        'sum_buy', 'share', 'sum_current', 'delta_rub', 'delta_pct',
        'qty', 'total_result', 'dividends', 'source'
    ],
    
    # ── Столбцы фондов ──
    'visible_fund_columns': [
        'num', 'name', 'ticker', 'price_avg', 'price_current',
        'sum_buy', 'sum_current', 'delta_rub', 'delta_pct',
        'qty', 'total_result', 'source'
    ],
    
        # ─── Кнопка доп. обновления в Облигациях ───
    'bonds_show_extra_button': True,
    'bonds_extra_coupons': True,
    'bonds_extra_offers': True,
    'bonds_extra_amortizations': True,
}


class Settings(QObject):
    """Синглтон настроек с сигналом об изменении."""
    changed = pyqtSignal(str, object)

    def _persist(self, data):
        if self.read_only:
            raise PermissionError('Настройки открыты без записи')
        # Serialize before opening files. Neither state nor disk changes on failure.
        payload = json.dumps(protect_settings(data), ensure_ascii=False, indent=2, allow_nan=False)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        from tempfile import NamedTemporaryFile
        import os
        temporary = None
        try:
            with NamedTemporaryFile(mode='w', encoding='utf-8', dir=self.path.parent,
                                    prefix='settings-', suffix='.tmp', delete=False) as stream:
                temporary = Path(stream.name)
                stream.write(payload)
                stream.flush()
                os.fsync(stream.fileno())
            temporary.replace(self.path)
        finally:
            if temporary is not None:
                temporary.unlink(missing_ok=True)

    def update(self, values):
        """Persist one coherent batch, then publish detached change notifications.

        Settings is owned by the GUI/runtime context. This is not a multi-process
        conflict resolver. Read-only sessions may preview in-memory display changes.
        """
        from collections.abc import Mapping
        if not isinstance(values, Mapping) or any(not isinstance(k, str) for k in values):
            raise TypeError('Settings update requires a mapping with string keys')
        incoming = deepcopy(dict(values))
        changed = {key: value for key, value in incoming.items()
                   if key not in self._data or self._data[key] != value}
        if not changed:
            return ()
        candidate = deepcopy(self._data)
        candidate.update(changed)
        if not self.read_only:
            self._persist(candidate)
        else:
            json.dumps(candidate, allow_nan=False)
        self._data = candidate
        for key, value in changed.items():
            self.changed.emit(key, deepcopy(value))
        return tuple(changed)

    def __init__(self, path: Path = SETTINGS_PATH, *, autoload=False, read_only=False):
        super().__init__()
        self.path = Path(path)
        self.read_only = read_only
        self._data = deepcopy(DEFAULTS)
        self._overrides = {}
        if autoload:
            self.load()

    def load(self):
        candidate = deepcopy(DEFAULTS)
        if not self.path.exists():
            self._data = candidate
            return
        try:
            with self.path.open('r', encoding='utf-8-sig') as stream:
                stored = json.load(stream)
            if not isinstance(stored, dict):
                raise ValueError('Settings must be an object')
            # Reject non-finite numeric values before publishing a reload.
            json.dumps(stored, allow_nan=False)
        except (ValueError, OSError) as exc:
            raise ValueError(f'Не удалось прочитать настройки: {self.path}') from exc
        stored = unprotect_settings(stored)
        candidate.update(stored)
        try:
            version = int(stored.get('_auto_refresh_migration_version', 0) or 0)
        except (TypeError, ValueError):
            version = 0
        if version < 1:
            candidate.update(auto_refresh_on_startup=True,
                             auto_refresh_interval_min=60,
                             _auto_refresh_migration_version=1)
        self._data = candidate

    def set_runtime_overrides(self, values):
        self._overrides = deepcopy(dict(values))

    def save(self):
        self._persist(self._data)

    def get(self, key: str, default: Any = None) -> Any:
        if key in self._overrides:
            value = self._overrides[key]
        elif key in self._data:
            value = self._data[key]
        elif default is not None:
            value = default
        else:
            value = DEFAULTS.get(key)
        return deepcopy(value)

    def set(self, key: str, value: Any):
        self.update({key: value})

    def all(self) -> Dict[str, Any]:
        return deepcopy({**self._data, **self._overrides})

    def reset(self, key: str = None):
        if key and key in DEFAULTS:
            self.set(key, DEFAULTS[key])
        else:
            candidate = deepcopy(DEFAULTS)
            if not self.read_only:
                self._persist(candidate)
            self._data = candidate

    # ── Столбцы облигаций ──
    def is_bond_column_visible(self, key: str) -> bool:
        return key in self.get('visible_bond_columns', [])

    def set_bond_column_visible(self, key: str, visible: bool):
        current = list(self.get('visible_bond_columns', []))
        if visible and key not in current:
            current.append(key)
        elif not visible and key in current:
            current.remove(key)
        self.set('visible_bond_columns', current)

    # ── Столбцы акций ──
    def is_stock_column_visible(self, key: str) -> bool:
        return key in self.get('visible_stock_columns', [])

    def set_stock_column_visible(self, key: str, visible: bool):
        current = list(self.get('visible_stock_columns', []))
        if visible and key not in current:
            current.append(key)
        elif not visible and key in current:
            current.remove(key)
        self.set('visible_stock_columns', current)
        
    # ── Столбцы фондов ──
    def is_fund_column_visible(self, key: str) -> bool:
        return key in self.get('visible_fund_columns', [])

    def set_fund_column_visible(self, key: str, visible: bool):
        current = list(self.get('visible_fund_columns', []))
        if visible and key not in current:
            current.append(key)
        elif not visible and key in current:
            current.remove(key)
        self.set('visible_fund_columns', current)        
        
    # ── Ширины столбцов ──
    def get_column_width(self, table_key: str, header: str,
                         default: int = None) -> int:
        all_w = self.get('column_widths', {})
        return all_w.get(table_key, {}).get(header, default)

    def get_column_widths(self, table_key: str) -> dict:
        return dict(self.get('column_widths', {}).get(table_key, {}))

    def set_column_width(self, table_key: str, header: str, width: int):
        all_w = {k: dict(v) for k, v in self.get('column_widths', {}).items()}
        if table_key not in all_w:
            all_w[table_key] = {}
        all_w[table_key][header] = width
        self.set('column_widths', all_w)

    def reset_column_widths(self, table_key: str = None):
        if table_key:
            all_w = dict(self.get('column_widths', {}))
            all_w.pop(table_key, None)
            self.set('column_widths', all_w)
        else:
            self.set('column_widths', {})

    # ── Счета ──
    def get_accounts(self) -> list:
        return self.get('accounts', [])

    def get_account_by_key(self, key: str) -> dict:
        for acc in self.get_accounts():
            if acc['key'] == key:
                return acc
        return {}

    def add_account(self, key: str, label: str, iis: bool = False):
        accounts = self.get_accounts()
        if any(a['key'] == key for a in accounts):
            return
        accounts.append({
            'key': key, 'label': label, 'iis': iis,
            'style': {'italic': False, 'bold': False,
                      'text_color': '', 'bg_color': ''}})
        self.set('accounts', accounts)

    def remove_account(self, key: str):
        accounts = [a for a in self.get_accounts() if a['key'] != key]
        self.set('accounts', accounts)

    def update_account(self, key: str, **kwargs):
        accounts = self.get_accounts()
        for a in accounts:
            if a['key'] == key:
                a.update(kwargs)
        self.set('accounts', accounts)


# Глобальный экземпляр
settings = BoundProxy("Settings")

def bind_settings(instance: Settings):
    settings.bind(instance)
