"""
База данных SQLite — Итерация 5.2.
Поддержка лонговых и шортовых операций.
"""
import sqlite3
from pathlib import Path
from contextlib import contextmanager
from collections import defaultdict

DB_PATH = Path(__file__).parent / "data" / "portfolio.db"

_NAME_NORMALIZE = str.maketrans({
    'А': 'A', 'В': 'B', 'С': 'C', 'Е': 'E', 'Н': 'H', 'К': 'K',
    'М': 'M', 'О': 'O', 'Р': 'P', 'Т': 'T', 'Х': 'X', 'У': 'Y',
    'а': 'a', 'в': 'b', 'с': 'c', 'е': 'e', 'н': 'h', 'к': 'k',
    'м': 'm', 'о': 'o', 'р': 'p', 'т': 't', 'х': 'x', 'у': 'y',
})


def _norm_name(s: str) -> str:
    if not s:
        return ''
    return s.translate(_NAME_NORMALIZE).strip().lower()


def calculate_position(operations: list, use_total_amount: bool = False) -> dict:
    """
    Обрабатывает операции хронологически.

    use_total_amount=True — использовать сохранённую сумму операции
    (для опционов и фьючерсов, где есть множитель контракта).
    use_total_amount=False — считать price × quantity (для акций/облигаций).
    """
    ops = sorted(operations, key=lambda x: x['operation_date'])

    def op_cash(op):
        """Абсолютная стоимость операции (без знака)."""
        if use_total_amount and op.get('total_amount') is not None:
            return abs(op['total_amount'])
        return abs(op['price'] * op['quantity']) + (op.get('commission') or 0)

    qty = 0
    cost_basis = 0.0
    total_result = 0.0
    blocks = []
    current = None
    block_num = 0

    def start_block(op, side):
        nonlocal block_num
        block_num += 1
        blk = {
            'num': block_num,
            'start_date': op['operation_date'],
            'end_date': None,
            'operations': [],
            'interim_results': [],
            'result': None,
            'is_active': True,
            'side': side,
        }
        blocks.append(blk)
        return blk

    def finish_block(blk, end_date):
        if not blk:
            return
        blk['end_date'] = end_date
        blk['result'] = round(sum(ir['result'] for ir in blk['interim_results']), 2)
        blk['is_active'] = False

    for op in ops:
        q = op['quantity']
        cash = op_cash(op)

        if qty == 0 and current is None:
            side = 'long' if q > 0 else 'short'
            current = start_block(op, side)

        if current is not None:
            current['operations'].append(op)

        if q > 0:
            # ── Покупка ──
            if qty >= 0:
                # Лонг — увеличиваем позицию
                cost_basis += cash
                qty += q
            else:
                # Шорт — закрываем часть
                close_qty = min(q, abs(qty))
                avg = cost_basis / abs(qty) if qty != 0 else 0
                unit = cash / q if q != 0 else 0    # цена покупки за единицу
                result_delta = (avg - unit) * close_qty
                cost_basis -= avg * close_qty
                qty += close_qty
                total_result += result_delta

                if current:
                    current['interim_results'].append({
                        'date': op['operation_date'],
                        'qty': close_qty,
                        'price': op['price'],
                        'avg_price': avg,
                        'result': result_delta,
                        'qty_after': qty,
                    })

                if qty == 0:
                    finish_block(current, op['operation_date'])
                    current = None

                if q > close_qty:
                    remain = q - close_qty
                    current = start_block(op, 'long')
                    current['operations'].append(op)
                    cost_basis = unit * remain
                    qty = remain
        else:
            # ── Продажа ──
            sell_qty = abs(q)
            if qty <= 0:
                # Шорт — увеличиваем позицию
                cost_basis += cash
                qty -= sell_qty
            else:
                # Лонг — закрываем часть
                close_qty = min(sell_qty, qty)
                avg = cost_basis / qty if qty > 0 else 0
                unit = cash / sell_qty if sell_qty != 0 else 0   # цена продажи за единицу
                result_delta = (unit - avg) * close_qty
                cost_basis -= avg * close_qty
                qty -= close_qty
                total_result += result_delta

                if current:
                    current['interim_results'].append({
                        'date': op['operation_date'],
                        'qty': close_qty,
                        'price': op['price'],
                        'avg_price': avg,
                        'result': result_delta,
                        'qty_after': qty,
                    })

                if qty == 0:
                    finish_block(current, op['operation_date'])
                    current = None

                if sell_qty > close_qty:
                    remain = sell_qty - close_qty
                    current = start_block(op, 'short')
                    current['operations'].append(op)
                    cost_basis = unit * remain
                    qty = -remain

    avg_price = cost_basis / abs(qty) if qty != 0 else None
    side = 'long' if qty > 0 else ('short' if qty < 0 else None)

    return {
        'qty': qty,
        'avg_price': avg_price,
        'total_result': round(total_result, 2),
        'blocks': blocks,
        'is_archived': qty == 0 and len(ops) > 0,
        'side': side,
    }
    
def calculate_positions_by_account(operations: list,
                                   accounts_map: dict = None) -> dict:
    """
    Группирует операции по account_id и строит блоки отдельно по каждому счёту.

    Возвращает:
    {
        'qty':         суммарное количество по всем счетам,
        'avg_price':   усреднённая цена по всем счетам (по блокам),
        'total_result': общий торговый результат,
        'blocks':      все блоки подряд (для совместимости),
        'is_archived': все счета = 0,
        'side':        None (у бумаги не может быть одного "направления"),
        'accounts': [
            {
                'account_id': 1,
                'account_name': 'Основной',
                'color': '#DBEAFE',
                'qty': ...,
                'avg_price': ...,
                'total_result': ...,
                'blocks': [...],
                'is_archived': bool,
                'side': 'long' | 'short' | None,
            },
            ...
        ]
    }

    accounts_map — опционально, {account_id: {'name':..., 'color':...}}
    """
    # 1. Группируем по account_id
    by_acc = defaultdict(list)
    for op in operations:
        by_acc[op.get('account_id')].append(op)

    accounts_map = accounts_map or {}

    total_qty = 0
    total_result = 0.0
    all_blocks = []
    accounts_data = []

    for acc_id, ops in by_acc.items():
        pos = calculate_position(ops, use_total_amount=False)
        info = accounts_map.get(acc_id, {})
        acc_name = info.get('name') or f"Счёт #{acc_id}"
        acc_color = info.get('color') or '#F1F5F9'

        total_qty += pos['qty']
        total_result += pos['total_result']
        all_blocks.extend(pos['blocks'])

        accounts_data.append({
            'account_id': acc_id,
            'account_name': acc_name,
            'color': acc_color,
            'qty': pos['qty'],
            'avg_price': pos['avg_price'],
            'total_result': pos['total_result'],
            'blocks': pos['blocks'],
            'is_archived': pos['is_archived'],
            'side': pos.get('side'),
        })

    # Сортируем счета по id
    accounts_data.sort(key=lambda a: a['account_id'] or 0)

    # Общая средняя по всем "открытым" счетам
    total_cost = 0.0
    total_open_qty = 0
    for a in accounts_data:
        if a['qty'] > 0 and a['avg_price']:
            total_cost += a['avg_price'] * a['qty']
            total_open_qty += a['qty']

    avg_price_all = (total_cost / total_open_qty) if total_open_qty > 0 else None

    return {
        'qty': total_qty,
        'avg_price': avg_price_all,
        'total_result': round(total_result, 2),
        'blocks': all_blocks,
        'is_archived': total_qty == 0 and len(operations) > 0,
        'side': None,
        'accounts': accounts_data,
    }    

class Database:
    def __init__(self, db_path: Path = DB_PATH, *, initialize=False, read_only=False):
        self.db_path = Path(db_path).resolve()
        self.read_only = read_only
        self._schema_connection = None
        if initialize:
            self.initialize_schema()

    def validate_schema(self):
        required = {'bonds', 'stocks', 'payments', 'bond_operations', 'stock_operations'}
        with self.connect() as conn:
            tables = {row[0] for row in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}
            if not required.issubset(tables):
                raise ValueError('Файл не содержит ожидаемую схему портфеля')
            if '_schema_migrations' in tables:
                from persistence.migrations import MigrationRunner
                if MigrationRunner([]).current_version(conn) > 1:
                    raise ValueError('Схема базы новее этой версии приложения')

    def initialize_schema(self):
        if self.read_only:
            raise PermissionError('База открыта без записи')
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        from persistence.migrations import Migration, MigrationRunner
        import hashlib
        conn = sqlite3.connect(self.db_path)
        conn.row_factory = sqlite3.Row
        try:
            tables = {row[0] for row in conn.execute("SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%'")}
            if tables:
                self.validate_schema()
            def legacy_schema(connection):
                self._schema_connection = connection
                try:
                    self._init_schema()
                    self._migrate()
                    self._migrate_accounts()
                finally:
                    self._schema_connection = None
            migration = Migration(1, 'legacy-schema-v1',
                                  hashlib.sha256(b'legacy-schema-v1').hexdigest(), legacy_schema)
            return MigrationRunner([migration]).apply_pending(conn)
        finally:
            conn.close()

    @contextmanager
    def connect(self):
        if self._schema_connection is not None:
            yield self._schema_connection
            return
        if self.read_only:
            conn = sqlite3.connect(self.db_path.as_uri() + '?mode=ro', uri=True)
            conn.execute('PRAGMA query_only=ON')
        else:
            conn = sqlite3.connect(self.db_path)
        conn.row_factory = sqlite3.Row
        try:
            yield conn
            if not self.read_only:
                conn.commit()
        except BaseException:
            conn.rollback()
            raise
        finally:
            conn.close()

    def _init_schema(self):
        with self.connect() as conn:
            from persistence.migrations import execute_script
            execute_script(conn, """
                CREATE TABLE IF NOT EXISTS bonds (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    ticker TEXT NOT NULL, account TEXT NOT NULL DEFAULT 'ОСН',
                    name TEXT, issue_date TEXT, maturity_date TEXT,
                    amortization INTEGER DEFAULT 0, offer INTEGER DEFAULT 0,
                    coupon_type TEXT DEFAULT 'Фикс', bond_type TEXT DEFAULT 'Корп',
                    rating TEXT, iis INTEGER DEFAULT 0, currency_type TEXT DEFAULT 'RUB',
                    nominal_rub REAL DEFAULT 0, nominal_currency REAL DEFAULT 0,
                    coupon_rub REAL DEFAULT 0, coupon_percent TEXT,
                    coupon_currency REAL DEFAULT 0, coupon_frequency INTEGER DEFAULT 0,
                    is_archived INTEGER DEFAULT 0,
                    created_at TEXT DEFAULT CURRENT_TIMESTAMP,
                    UNIQUE (ticker, account)
                );
                CREATE TABLE IF NOT EXISTS bond_operations (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    bond_id INTEGER NOT NULL, operation_date TEXT NOT NULL,
                    price REAL NOT NULL, quantity INTEGER NOT NULL,
                    nkd REAL DEFAULT 0, commission REAL DEFAULT 0,
                    total_amount REAL,
                    FOREIGN KEY (bond_id) REFERENCES bonds(id) ON DELETE CASCADE
                );
                CREATE TABLE IF NOT EXISTS stocks (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    ticker TEXT NOT NULL, account TEXT NOT NULL DEFAULT 'ОСН',
                    name TEXT, has_dividends INTEGER DEFAULT 0,
                    paper_type TEXT DEFAULT 'Акция',
                    is_perpetual INTEGER DEFAULT 0,
                    is_archived INTEGER DEFAULT 0,
                    created_at TEXT DEFAULT CURRENT_TIMESTAMP,
                    UNIQUE (ticker, account)
                );
                CREATE TABLE IF NOT EXISTS stock_operations (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    stock_id INTEGER NOT NULL, operation_date TEXT NOT NULL,
                    price REAL NOT NULL, quantity INTEGER NOT NULL,
                    commission REAL DEFAULT 0, total_amount REAL,
                    FOREIGN KEY (stock_id) REFERENCES stocks(id) ON DELETE CASCADE
                );
                -- ФОНДЫ
                CREATE TABLE IF NOT EXISTS funds (
                    id              INTEGER PRIMARY KEY AUTOINCREMENT,
                    ticker          TEXT UNIQUE NOT NULL,
                    name            TEXT,
                    current_price   REAL,
                    price_source    TEXT,
                    price_updated_at TEXT,
                    is_archived     INTEGER DEFAULT 0,
                    created_at      TEXT DEFAULT CURRENT_TIMESTAMP
                );

                CREATE TABLE IF NOT EXISTS fund_operations (
                    id              INTEGER PRIMARY KEY AUTOINCREMENT,
                    fund_id         INTEGER NOT NULL,
                    account_id      INTEGER,
                    operation_date  TEXT NOT NULL,
                    price           REAL NOT NULL,
                    quantity        INTEGER NOT NULL,
                    commission      REAL DEFAULT 0,
                    total_amount    REAL,
                    FOREIGN KEY (fund_id) REFERENCES funds(id) ON DELETE CASCADE
                );
                CREATE INDEX IF NOT EXISTS idx_fund_ops ON fund_operations(fund_id);                
                CREATE TABLE IF NOT EXISTS payments (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    asset_type TEXT NOT NULL, asset_id INTEGER NOT NULL,
                    payment_date TEXT NOT NULL, payment_type TEXT NOT NULL,
                    account TEXT, issuer_name TEXT, amount REAL NOT NULL,
                    tax_rate REAL DEFAULT 0.13, amount_after_tax REAL,
                    created_at TEXT DEFAULT CURRENT_TIMESTAMP
                );
                                -- ОПЦИОНЫ
                CREATE TABLE IF NOT EXISTS options (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    base_asset TEXT NOT NULL,
                    option_type TEXT NOT NULL,        -- CALL | PUT
                    direction TEXT NOT NULL DEFAULT 'Покупка',
                    name TEXT,
                    is_archived INTEGER DEFAULT 0,
                    created_at TEXT DEFAULT CURRENT_TIMESTAMP
                );
                CREATE TABLE IF NOT EXISTS option_operations (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    option_id INTEGER NOT NULL,
                    operation_date TEXT NOT NULL,
                    price REAL NOT NULL,
                    quantity INTEGER NOT NULL,
                    commission REAL DEFAULT 0,
                    total_amount REAL,
                    FOREIGN KEY (option_id) REFERENCES options(id) ON DELETE CASCADE
                );

                -- ФЬЮЧЕРСЫ
                CREATE TABLE IF NOT EXISTS futures (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    base_asset TEXT NOT NULL,
                    expiry_date TEXT,
                    is_perpetual INTEGER DEFAULT 0,
                    direction TEXT NOT NULL DEFAULT 'Покупка',
                    name TEXT,
                    is_archived INTEGER DEFAULT 0,
                    created_at TEXT DEFAULT CURRENT_TIMESTAMP
                );
                CREATE TABLE IF NOT EXISTS future_operations (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    future_id INTEGER NOT NULL,
                    operation_date TEXT NOT NULL,
                    price REAL NOT NULL,
                    quantity INTEGER NOT NULL,
                    commission REAL DEFAULT 0,
                    total_amount REAL,
                    FOREIGN KEY (future_id) REFERENCES futures(id) ON DELETE CASCADE
                );
                CREATE TABLE IF NOT EXISTS cash_operations (
                    id              INTEGER PRIMARY KEY AUTOINCREMENT,
                    operation_date  TEXT NOT NULL,
                    account         TEXT NOT NULL,
                    operation_type  TEXT NOT NULL,
                    amount          REAL NOT NULL,
                    created_at      TEXT DEFAULT CURRENT_TIMESTAMP
                );
                                CREATE TABLE IF NOT EXISTS free_cash (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    amount REAL NOT NULL DEFAULT 0,
                    updated_at TEXT DEFAULT CURRENT_TIMESTAMP
                );
                CREATE INDEX IF NOT EXISTS idx_cash_date ON cash_operations(operation_date);                
                CREATE INDEX IF NOT EXISTS idx_option_ops ON option_operations(option_id);
                CREATE INDEX IF NOT EXISTS idx_future_ops ON future_operations(future_id);
                CREATE INDEX IF NOT EXISTS idx_bond_ops ON bond_operations(bond_id);
                CREATE INDEX IF NOT EXISTS idx_stock_ops ON stock_operations(stock_id);
                CREATE INDEX IF NOT EXISTS idx_payments_asset
                    ON payments(asset_type, asset_id);
            """)

    def _migrate(self):
        """Добавляет недостающие колонки (безопасно для повторных запусков)."""
        migrations = [
            # Облигации
            ('bonds',  'current_price_rub',   'REAL'),
            ('bonds',  'current_price_pct',   'REAL'),
            ('bonds',  'price_source',        'TEXT'),
            ('bonds',  'price_updated_at',    'TEXT'),
            ('bonds',  'manual_price_rub',    'REAL'),
            ('bonds',  'offer_type',          'TEXT'),
            ('bonds',  'offer_date',          'TEXT'),
            ('bonds',  'amortization_date',   'TEXT'),
            ('bonds',  'registration_number', 'INTEGER'),
            ('bonds',  'coupon_formula',      'TEXT'),
            ('bonds',  'is_archived',         'INTEGER DEFAULT 0'),
            # Акции
            ('stocks', 'current_price',       'REAL'),
            ('stocks', 'price_source',        'TEXT'),
            ('stocks', 'price_updated_at',    'TEXT'),
            ('stocks', 'manual_price',        'REAL'),
            ('stocks', 'is_archived',         'INTEGER DEFAULT 0'),
        ]
        with self.connect() as conn:
            for table, column, col_type in migrations:
                from persistence.migrations import add_column_if_missing
                add_column_if_missing(conn, table, column, col_type)
                    
    def _migrate_accounts(self):
        """
        Создаёт таблицу счетов, добавляет account_id в операции,
        переносит данные из старой системы (account у бумаг).
        Идемпотентно — можно запускать при каждом старте.
        """
        with self.connect() as conn:
            # 1. Таблица счетов
            conn.execute("""
                CREATE TABLE IF NOT EXISTS accounts (
                    id          INTEGER PRIMARY KEY AUTOINCREMENT,
                    name        TEXT UNIQUE NOT NULL,
                    color       TEXT,
                    hidden      INTEGER DEFAULT 0,
                    created_at  TEXT DEFAULT CURRENT_TIMESTAMP
                )
            """)
            # 1b. Миграция для старых БД — добавить колонку, если её нет
            from persistence.migrations import add_column_if_missing
            add_column_if_missing(conn, 'accounts', 'hidden', 'INTEGER DEFAULT 0')

            # 2. Дефолтные счета
            defaults = [
                ('Основной',  '#DBEAFE'),
                ('Акционный', '#FCE7F3'),
                ('ИИС',       '#FEF3C7'),
            ]
            for name, color in defaults:
                conn.execute(
                    "INSERT OR IGNORE INTO accounts (name, color) VALUES (?, ?)",
                    (name, color))

            # 3. Колонка account_id в операциях
            for table in ('bond_operations', 'stock_operations',
                          'option_operations', 'future_operations',
                          'fund_operations'):
                add_column_if_missing(conn, table, 'account_id', 'INTEGER')

            # 4. Карта старых имён → новых id
            rows = conn.execute(
                "SELECT id, name FROM accounts").fetchall()
            name_to_id = {r['name']: r['id'] for r in rows}

            # Старые сокращения
            legacy_map = {
                'ОСН':      name_to_id.get('Основной'),
                'Основной': name_to_id.get('Основной'),
                'Акции':    name_to_id.get('Акционный'),
                'Акционный':name_to_id.get('Акционный'),
                'ИИС':      name_to_id.get('ИИС'),
            }
            default_acc = name_to_id.get('Основной')

            # 5. Переносим операции по облигациям
            pending = conn.execute(
                "SELECT id, bond_id FROM bond_operations WHERE account_id IS NULL"
            ).fetchall()
            for op in pending:
                b = conn.execute(
                    "SELECT account FROM bonds WHERE id = ?",
                    (op['bond_id'],)).fetchone()
                acc_id = legacy_map.get((b['account'] if b else None), default_acc)
                conn.execute(
                    "UPDATE bond_operations SET account_id = ? WHERE id = ?",
                    (acc_id, op['id']))

            # 6. Акции
            pending = conn.execute(
                "SELECT id, stock_id FROM stock_operations WHERE account_id IS NULL"
            ).fetchall()
            for op in pending:
                s = conn.execute(
                    "SELECT account FROM stocks WHERE id = ?",
                    (op['stock_id'],)).fetchone()
                acc_id = legacy_map.get((s['account'] if s else None), default_acc)
                conn.execute(
                    "UPDATE stock_operations SET account_id = ? WHERE id = ?",
                    (acc_id, op['id']))

            # 7. Опционы (все на Основной — там нет поля account)
            conn.execute(
                "UPDATE option_operations SET account_id = ? "
                "WHERE account_id IS NULL", (default_acc,))

            # 8. Фьючерсы (все на Основной)
            conn.execute(
                "UPDATE future_operations SET account_id = ? "
                "WHERE account_id IS NULL", (default_acc,))                    

    # ════════════════ ОБЛИГАЦИИ ════════════════
    def save_bond(self, bond: dict) -> int:
        cols = ['ticker', 'account', 'name', 'issue_date', 'maturity_date',
                'amortization', 'offer', 'offer_type', 'offer_date',
                'coupon_type', 'bond_type',
                'rating', 'iis', 'currency_type', 'nominal_rub',
                'nominal_currency', 'coupon_rub', 'coupon_percent',
                'coupon_currency', 'coupon_formula', 'coupon_frequency']
        vals = [bond.get(c) for c in cols]
        with self.connect() as conn:
            cur = conn.execute(
                "SELECT id FROM bonds WHERE ticker = ? AND account = ?",
                (bond['ticker'], bond.get('account', 'ОСН')))
            ex = cur.fetchone()
            if ex:
                set_clause = ", ".join(f"{c} = ?" for c in cols)
                conn.execute(f"UPDATE bonds SET {set_clause} WHERE id = ?",
                             vals + [ex['id']])
                return ex['id']

            # Новый — присваиваем порядковый номер регистрации
            row = conn.execute(
                "SELECT COALESCE(MAX(registration_number), 0) FROM bonds"
            ).fetchone()
            next_num = (row[0] or 0) + 1

            all_cols = cols + ['registration_number']
            all_vals = vals + [next_num]
            ph = ", ".join("?" for _ in all_cols)
            cur = conn.execute(
                f"INSERT INTO bonds ({', '.join(all_cols)}) VALUES ({ph})",
                all_vals)
            return cur.lastrowid

    def save_bond_operation(self, op: dict) -> int:
        total = op['price'] * op['quantity'] + op.get('nkd', 0) + op.get('commission', 0)

        account_id = op.get('account_id')
        if account_id is None:
            with self.connect() as conn:
                row = conn.execute(
                    "SELECT account FROM bonds WHERE id = ?",
                    (op['bond_id'],)).fetchone()
                if row:
                    a = conn.execute(
                        "SELECT id FROM accounts WHERE name = ?",
                        (row['account'],)).fetchone()
                    if a:
                        account_id = a['id']

        with self.connect() as conn:
            cur = conn.execute(
                """INSERT INTO bond_operations
                   (bond_id, account_id, operation_date, price, quantity, nkd, commission, total_amount)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?)""",
                (op['bond_id'], account_id, op['operation_date'], op['price'],
                 op['quantity'], op.get('nkd', 0), op.get('commission', 0),
                 round(total, 2)))
            return cur.lastrowid

    def get_bonds(self):
        with self.connect() as conn:
            return [dict(r) for r in conn.execute(
                "SELECT * FROM bonds ORDER BY name, account")]

    def get_bond(self, bond_id: int):
        with self.connect() as conn:
            r = conn.execute("SELECT * FROM bonds WHERE id = ?", (bond_id,)).fetchone()
            return dict(r) if r else None

    def get_bond_operations(self, bond_id: int):
        with self.connect() as conn:
            rows = conn.execute(
                "SELECT * FROM bond_operations WHERE bond_id = ? ORDER BY operation_date",
                (bond_id,)).fetchall()
            return [dict(r) for r in rows]

    def get_bond_quantity(self, bond_id: int) -> int:
        with self.connect() as conn:
            r = conn.execute(
                "SELECT COALESCE(SUM(quantity), 0) AS q "
                "FROM bond_operations WHERE bond_id = ?", (bond_id,)).fetchone()
            return r['q'] or 0

    def update_bond_price(self, bond_id, price_rub, price_pct, source):
        with self.connect() as conn:
            conn.execute(
                """UPDATE bonds SET current_price_rub = ?, current_price_pct = ?,
                   price_source = ?, price_updated_at = CURRENT_TIMESTAMP
                   WHERE id = ?""",
                (price_rub, price_pct, source, bond_id))
                
    def update_bond_coupon(self, bond_id: int,
                           coupon_rub: float = None,
                           coupon_percent: str = None,
                           coupon_currency: float = None):
        with self.connect() as conn:
            sets, vals = [], []
            if coupon_rub is not None:
                sets.append("coupon_rub = ?"); vals.append(coupon_rub)
            if coupon_percent is not None:
                sets.append("coupon_percent = ?"); vals.append(coupon_percent)
            if coupon_currency is not None:
                sets.append("coupon_currency = ?"); vals.append(coupon_currency)
            if not sets:
                return
            vals.append(bond_id)
            conn.execute(
                f"UPDATE bonds SET {', '.join(sets)} WHERE id = ?", vals)                

    def set_bond_manual_price(self, bond_id: int, price_rub: float):
        with self.connect() as conn:
            conn.execute(
                """UPDATE bonds SET manual_price_rub = ?, price_source = 'MANUAL',
                   current_price_rub = ?, current_price_pct = NULL,
                   price_updated_at = CURRENT_TIMESTAMP WHERE id = ?""",
                (price_rub, price_rub, bond_id))
                
    def assign_bond_registration_numbers(self):
        """Проставляет номера регистрации для старых облигаций (однократно)."""
        with self.connect() as conn:
            rows = conn.execute(
                "SELECT id FROM bonds WHERE registration_number IS NULL "
                "ORDER BY id"
            ).fetchall()
            max_row = conn.execute(
                "SELECT COALESCE(MAX(registration_number), 0) FROM bonds"
            ).fetchone()
            start = (max_row[0] or 0) + 1
            for i, r in enumerate(rows):
                conn.execute(
                    "UPDATE bonds SET registration_number = ? WHERE id = ?",
                    (start + i, r['id'])
                )

    def get_bond_by_registration(self, num: int):
        with self.connect() as conn:
            r = conn.execute(
                "SELECT * FROM bonds WHERE registration_number = ?",
                (num,)
            ).fetchone()
            return dict(r) if r else None                

    def get_bond_position(self, bond_id: int) -> dict:
        ops = self.get_bond_operations(bond_id)
        # Карта счетов
        accounts_map = {a['id']: a for a in self.get_accounts(include_hidden=True)}
        return calculate_positions_by_account(ops, accounts_map)

    def get_bond_avg_buy_price(self, bond_id: int):
        return self.get_bond_position(bond_id)['avg_price']
        
    # ── Операции по облигациям: CRUD ──
    def get_bond_operation(self, op_id: int):
        with self.connect() as conn:
            r = conn.execute(
                "SELECT * FROM bond_operations WHERE id = ?", (op_id,)
            ).fetchone()
            return dict(r) if r else None

    def update_bond_operation(self, op_id: int, op: dict):
        total = op['price'] * op['quantity'] + op.get('nkd', 0) + op.get('commission', 0)
        account_id = op.get('account_id')
        with self.connect() as conn:
            if account_id is not None:
                conn.execute(
                    """UPDATE bond_operations
                       SET account_id = ?, operation_date = ?, price = ?,
                           quantity = ?, nkd = ?, commission = ?, total_amount = ?
                       WHERE id = ?""",
                    (account_id, op['operation_date'], op['price'], op['quantity'],
                     op.get('nkd', 0), op.get('commission', 0), round(total, 2),
                     op_id))
            else:
                conn.execute(
                    """UPDATE bond_operations
                       SET operation_date = ?, price = ?, quantity = ?,
                           nkd = ?, commission = ?, total_amount = ?
                       WHERE id = ?""",
                    (op['operation_date'], op['price'], op['quantity'],
                     op.get('nkd', 0), op.get('commission', 0), round(total, 2),
                     op_id))

    def delete_bond_operation(self, op_id: int):
        with self.connect() as conn:
            conn.execute("DELETE FROM bond_operations WHERE id = ?", (op_id,))

    def delete_bond(self, bond_id: int):
        with self.connect() as conn:
            conn.execute("DELETE FROM bonds WHERE id = ?", (bond_id,))        

    # ════════════════ АКЦИИ ════════════════
    def save_stock(self, stock: dict) -> int:
        cols = ['ticker', 'account', 'name', 'has_dividends',
                'paper_type', 'is_perpetual']
        vals = [stock.get(c) for c in cols]
        with self.connect() as conn:
            cur = conn.execute(
                "SELECT id FROM stocks WHERE ticker = ? AND account = ?",
                (stock['ticker'], stock.get('account', 'ОСН')))
            ex = cur.fetchone()
            if ex:
                set_clause = ", ".join(f"{c} = ?" for c in cols)
                conn.execute(f"UPDATE stocks SET {set_clause} WHERE id = ?",
                             vals + [ex['id']])
                return ex['id']
            ph = ", ".join("?" for _ in cols)
            cur = conn.execute(
                f"INSERT INTO stocks ({', '.join(cols)}) VALUES ({ph})", vals)
            return cur.lastrowid

    def save_stock_operation(self, op: dict) -> int:
        total = op['price'] * op['quantity'] + op.get('commission', 0)

        account_id = op.get('account_id')
        if account_id is None:
            with self.connect() as conn:
                row = conn.execute(
                    "SELECT account FROM stocks WHERE id = ?",
                    (op['stock_id'],)).fetchone()
                if row:
                    a = conn.execute(
                        "SELECT id FROM accounts WHERE name = ?",
                        (row['account'],)).fetchone()
                    if a:
                        account_id = a['id']

        with self.connect() as conn:
            cur = conn.execute(
                """INSERT INTO stock_operations
                   (stock_id, account_id, operation_date, price, quantity, commission, total_amount)
                   VALUES (?, ?, ?, ?, ?, ?, ?)""",
                (op['stock_id'], account_id, op['operation_date'], op['price'],
                 op['quantity'], op.get('commission', 0), round(total, 2)))
            return cur.lastrowid

    def get_stocks(self):
        with self.connect() as conn:
            return [dict(r) for r in conn.execute(
                "SELECT * FROM stocks ORDER BY name, account")]

    def get_stock(self, stock_id: int):
        with self.connect() as conn:
            r = conn.execute("SELECT * FROM stocks WHERE id = ?", (stock_id,)).fetchone()
            return dict(r) if r else None

    def get_stock_operations(self, stock_id: int):
        with self.connect() as conn:
            rows = conn.execute(
                "SELECT * FROM stock_operations WHERE stock_id = ? ORDER BY operation_date",
                (stock_id,)).fetchall()
            return [dict(r) for r in rows]

    def update_stock_price(self, stock_id, price, source):
        with self.connect() as conn:
            conn.execute(
                """UPDATE stocks SET current_price = ?, price_source = ?,
                   price_updated_at = CURRENT_TIMESTAMP WHERE id = ?""",
                (price, source, stock_id))

    def set_stock_manual_price(self, stock_id: int, price: float):
        with self.connect() as conn:
            conn.execute(
                """UPDATE stocks SET manual_price = ?, price_source = 'MANUAL',
                   current_price = ?, price_updated_at = CURRENT_TIMESTAMP
                   WHERE id = ?""",
                (price, price, stock_id))

    def set_stock_archived(self, stock_id: int, archived: bool):
        with self.connect() as conn:
            conn.execute("UPDATE stocks SET is_archived = ? WHERE id = ?",
                         (1 if archived else 0, stock_id))

    def set_bond_archived(self, bond_id: int, archived: bool):
        with self.connect() as conn:
            conn.execute("UPDATE bonds SET is_archived = ? WHERE id = ?",
                         (1 if archived else 0, bond_id))
                         
    # ══════════════════ СЧЕТА ══════════════════
    def get_accounts(self) -> list:
        with self.connect() as conn:
            rows = conn.execute(
                "SELECT * FROM accounts ORDER BY id").fetchall()
            return [dict(r) for r in rows]

    def get_account(self, account_id: int):
        with self.connect() as conn:
            r = conn.execute(
                "SELECT * FROM accounts WHERE id = ?",
                (account_id,)).fetchone()
            return dict(r) if r else None

    def get_account_by_name(self, name: str):
        with self.connect() as conn:
            r = conn.execute(
                "SELECT * FROM accounts WHERE name = ?",
                (name,)).fetchone()
            return dict(r) if r else None

    def create_account(self, name: str, color: str = None) -> int:
        with self.connect() as conn:
            cur = conn.execute(
                "INSERT INTO accounts (name, color) VALUES (?, ?)",
                (name, color))
            return cur.lastrowid

    def update_account(self, account_id: int,
                       name: str = None, color: str = None,
                       hidden: int = None):
        sets, vals = [], []
        if name is not None:
            sets.append("name = ?"); vals.append(name)
        if color is not None:
            sets.append("color = ?"); vals.append(color)
        if hidden is not None:
            sets.append("hidden = ?"); vals.append(1 if hidden else 0)
        if not sets:
            return
        vals.append(account_id)
        with self.connect() as conn:
            conn.execute(
                f"UPDATE accounts SET {', '.join(sets)} WHERE id = ?", vals)

    def account_has_operations(self, account_id: int) -> bool:
        """Проверяет, есть ли операции, привязанные к счёту."""
        tables = [
            ('bond_operations', 'account_id'),
            ('stock_operations', 'account_id'),
            ('option_operations', 'account_id'),
            ('future_operations', 'account_id'),
            ('fund_operations', 'account_id'),
        ]
        with self.connect() as conn:
            for table, col in tables:
                r = conn.execute(
                    f"SELECT COUNT(*) AS c FROM {table} WHERE {col} = ?",
                    (account_id,)).fetchone()
                if r['c'] > 0:
                    return True
        return False

    def delete_account(self, account_id: int) -> bool:
        """Удаляет счёт, только если на нём нет операций."""
        if self.account_has_operations(account_id):
            return False
        with self.connect() as conn:
            conn.execute(
                "DELETE FROM accounts WHERE id = ?", (account_id,))
        return True                         
                         
    # ══════════════════ СЧЕТА ══════════════════
    def get_accounts(self, include_hidden: bool = False) -> list:
        """Список счетов. По умолчанию без тех, у кого hidden=1."""
        with self.connect() as conn:
            if include_hidden:
                sql = "SELECT * FROM accounts ORDER BY id"
            else:
                sql = "SELECT * FROM accounts WHERE COALESCE(hidden, 0) = 0 ORDER BY id"
            rows = conn.execute(sql).fetchall()
            return [dict(r) for r in rows]

    def get_account(self, account_id: int):
        with self.connect() as conn:
            r = conn.execute(
                "SELECT * FROM accounts WHERE id = ?",
                (account_id,)).fetchone()
            return dict(r) if r else None

    def get_account_by_name(self, name: str):
        with self.connect() as conn:
            r = conn.execute(
                "SELECT * FROM accounts WHERE name = ?",
                (name,)).fetchone()
            return dict(r) if r else None

    def create_account(self, name: str, color: str = None) -> int:
        with self.connect() as conn:
            cur = conn.execute(
                "INSERT INTO accounts (name, color) VALUES (?, ?)",
                (name, color))
            return cur.lastrowid

    def update_account(self, account_id: int,
                       name: str = None, color: str = None):
        sets, vals = [], []
        if name is not None:
            sets.append("name = ?"); vals.append(name)
        if color is not None:
            sets.append("color = ?"); vals.append(color)
        if not sets:
            return
        vals.append(account_id)
        with self.connect() as conn:
            conn.execute(
                f"UPDATE accounts SET {', '.join(sets)} WHERE id = ?", vals)

    def account_has_operations(self, account_id: int) -> bool:
        """Проверяет, есть ли операции, привязанные к счёту."""
        tables = [
            ('bond_operations', 'account_id'),
            ('stock_operations', 'account_id'),
            ('option_operations', 'account_id'),
            ('future_operations', 'account_id'),
        ]
        with self.connect() as conn:
            for table, col in tables:
                r = conn.execute(
                    f"SELECT COUNT(*) AS c FROM {table} WHERE {col} = ?",
                    (account_id,)).fetchone()
                if r['c'] > 0:
                    return True
        return False

    def delete_account(self, account_id: int) -> bool:
        """Удаляет счёт, только если на нём нет операций."""
        if self.account_has_operations(account_id):
            return False
        with self.connect() as conn:
            conn.execute(
                "DELETE FROM accounts WHERE id = ?", (account_id,))
        return True                         

    def get_stock_position(self, stock_id: int) -> dict:
        ops = self.get_stock_operations(stock_id)
        accounts_map = {a['id']: a for a in self.get_accounts(include_hidden=True)}
        return calculate_positions_by_account(ops, accounts_map)

    def get_stock_avg_buy_price(self, stock_id: int):
        return self.get_stock_position(stock_id)['avg_price']
        
    # ── Операции по акциям: CRUD ──
    def get_stock_operation(self, op_id: int):
        with self.connect() as conn:
            r = conn.execute(
                "SELECT * FROM stock_operations WHERE id = ?", (op_id,)
            ).fetchone()
            return dict(r) if r else None

    def update_stock_operation(self, op_id: int, op: dict):
        total = op['price'] * op['quantity'] + op.get('commission', 0)
        account_id = op.get('account_id')
        with self.connect() as conn:
            if account_id is not None:
                conn.execute(
                    """UPDATE stock_operations
                       SET account_id = ?, operation_date = ?, price = ?,
                           quantity = ?, commission = ?, total_amount = ?
                       WHERE id = ?""",
                    (account_id, op['operation_date'], op['price'], op['quantity'],
                     op.get('commission', 0), round(total, 2), op_id))
            else:
                conn.execute(
                    """UPDATE stock_operations
                       SET operation_date = ?, price = ?, quantity = ?,
                           commission = ?, total_amount = ?
                       WHERE id = ?""",
                    (op['operation_date'], op['price'], op['quantity'],
                     op.get('commission', 0), round(total, 2), op_id))

    def delete_stock_operation(self, op_id: int):
        with self.connect() as conn:
            conn.execute("DELETE FROM stock_operations WHERE id = ?", (op_id,))

    def delete_stock(self, stock_id: int):
        with self.connect() as conn:
            conn.execute("DELETE FROM stocks WHERE id = ?", (stock_id,))
            
    # ══════════════════ ФОНДЫ ══════════════════
    def save_fund(self, fund: dict) -> int:
        cols = ['ticker', 'name']
        vals = [fund.get(c) for c in cols]
        with self.connect() as conn:
            cur = conn.execute("SELECT id FROM funds WHERE ticker = ?",
                               (fund['ticker'],))
            ex = cur.fetchone()
            if ex:
                set_clause = ", ".join(f"{c} = ?" for c in cols)
                conn.execute(
                    f"UPDATE funds SET {set_clause} WHERE id = ?",
                    vals + [ex['id']])
                return ex['id']
            ph = ", ".join("?" for _ in cols)
            cur = conn.execute(
                f"INSERT INTO funds ({', '.join(cols)}) VALUES ({ph})", vals)
            return cur.lastrowid

    def get_funds(self):
        with self.connect() as conn:
            return [dict(r) for r in conn.execute(
                "SELECT * FROM funds ORDER BY name")]

    def get_fund(self, fund_id: int):
        with self.connect() as conn:
            r = conn.execute("SELECT * FROM funds WHERE id = ?",
                             (fund_id,)).fetchone()
            return dict(r) if r else None

    def save_fund_operation(self, op: dict) -> int:
        total = op['price'] * op['quantity'] + op.get('commission', 0)
        with self.connect() as conn:
            cur = conn.execute(
                """INSERT INTO fund_operations
                   (fund_id, account_id, operation_date, price, quantity,
                    commission, total_amount)
                   VALUES (?, ?, ?, ?, ?, ?, ?)""",
                (op['fund_id'], op.get('account_id'), op['operation_date'],
                 op['price'], op['quantity'], op.get('commission', 0),
                 round(total, 2)))
            return cur.lastrowid

    def get_fund_operations(self, fund_id: int):
        with self.connect() as conn:
            rows = conn.execute(
                "SELECT * FROM fund_operations WHERE fund_id = ? "
                "ORDER BY operation_date", (fund_id,)).fetchall()
            return [dict(r) for r in rows]

    def get_fund_operation(self, op_id: int):
        with self.connect() as conn:
            r = conn.execute("SELECT * FROM fund_operations WHERE id = ?",
                             (op_id,)).fetchone()
            return dict(r) if r else None

    def update_fund_operation(self, op_id: int, op: dict):
        total = op['price'] * op['quantity'] + op.get('commission', 0)
        account_id = op.get('account_id')
        with self.connect() as conn:
            if account_id is not None:
                conn.execute(
                    """UPDATE fund_operations
                       SET account_id = ?, operation_date = ?, price = ?,
                           quantity = ?, commission = ?, total_amount = ?
                       WHERE id = ?""",
                    (account_id, op['operation_date'], op['price'],
                     op['quantity'], op.get('commission', 0),
                     round(total, 2), op_id))
            else:
                conn.execute(
                    """UPDATE fund_operations
                       SET operation_date = ?, price = ?, quantity = ?,
                           commission = ?, total_amount = ?
                       WHERE id = ?""",
                    (op['operation_date'], op['price'], op['quantity'],
                     op.get('commission', 0), round(total, 2), op_id))

    def delete_fund_operation(self, op_id: int):
        with self.connect() as conn:
            conn.execute("DELETE FROM fund_operations WHERE id = ?", (op_id,))

    def set_fund_archived(self, fund_id: int, archived: bool):
        with self.connect() as conn:
            conn.execute("UPDATE funds SET is_archived = ? WHERE id = ?",
                         (1 if archived else 0, fund_id))

    def update_fund_price(self, fund_id: int, price: float, source: str):
        with self.connect() as conn:
            conn.execute(
                """UPDATE funds SET current_price = ?, price_source = ?,
                   price_updated_at = CURRENT_TIMESTAMP WHERE id = ?""",
                (price, source, fund_id))

    def set_fund_manual_price(self, fund_id: int, price: float):
        with self.connect() as conn:
            conn.execute(
                """UPDATE funds SET current_price = ?, price_source = 'MANUAL',
                   price_updated_at = CURRENT_TIMESTAMP WHERE id = ?""",
                (price, fund_id))

    def get_fund_position(self, fund_id: int) -> dict:
        ops = self.get_fund_operations(fund_id)
        accounts_map = {a['id']: a for a in self.get_accounts(include_hidden=True)}
        return calculate_positions_by_account(ops, accounts_map)

    def delete_fund(self, fund_id: int):
        with self.connect() as conn:
            conn.execute("DELETE FROM funds WHERE id = ?", (fund_id,))            
        
    # ══════════════════ ОПЦИОНЫ ══════════════════
    def save_option(self, opt: dict) -> int:
        cols = ['base_asset', 'option_type', 'direction', 'name']
        vals = [opt.get(c) for c in cols]
        with self.connect() as conn:
            cur = conn.execute(
                """INSERT INTO options (base_asset, option_type, direction, name)
                   VALUES (?, ?, ?, ?)""", vals)
            return cur.lastrowid

    def update_option(self, option_id: int, opt: dict):
        with self.connect() as conn:
            conn.execute(
                """UPDATE options SET base_asset = ?, option_type = ?,
                   direction = ?, name = ? WHERE id = ?""",
                (opt['base_asset'], opt['option_type'], opt['direction'],
                 opt.get('name'), option_id))

    def get_options(self):
        with self.connect() as conn:
            return [dict(r) for r in conn.execute(
                "SELECT * FROM options ORDER BY base_asset, option_type")]

    def get_option(self, option_id: int):
        with self.connect() as conn:
            r = conn.execute("SELECT * FROM options WHERE id = ?",
                             (option_id,)).fetchone()
            return dict(r) if r else None

    def save_option_operation(self, op: dict) -> int:
        if op.get('total_amount') is not None:
            total = op['total_amount']
        else:
            total = op['price'] * op['quantity'] + op.get('commission', 0)

        account_id = op.get('account_id')
        if account_id is None:
            with self.connect() as conn:
                a = conn.execute(
                    "SELECT id FROM accounts WHERE name = 'Основной'"
                ).fetchone()
                account_id = a['id'] if a else None

        with self.connect() as conn:
            cur = conn.execute(
                """INSERT INTO option_operations
                   (option_id, account_id, operation_date, price, quantity, commission, total_amount)
                   VALUES (?, ?, ?, ?, ?, ?, ?)""",
                (op['option_id'], account_id, op['operation_date'], op['price'],
                 op['quantity'], op.get('commission', 0), round(total, 2)))
            return cur.lastrowid

    def get_option_operations(self, option_id: int):
        """СПИСОК операций по опциону (для расчёта позиции)."""
        with self.connect() as conn:
            rows = conn.execute(
                """SELECT * FROM option_operations
                   WHERE option_id = ? ORDER BY operation_date""",
                (option_id,)).fetchall()
            return [dict(r) for r in rows]

    def get_option_operation(self, op_id: int):
        """ОДНА операция по ID (для редактирования)."""
        with self.connect() as conn:
            r = conn.execute(
                "SELECT * FROM option_operations WHERE id = ?",
                (op_id,)).fetchone()
            return dict(r) if r else None

    def update_option_operation(self, op_id: int, op: dict):
        total = op.get('total_amount')
        if total is None:
            total = op['price'] * op['quantity'] + op.get('commission', 0)
        account_id = op.get('account_id')
        with self.connect() as conn:
            if account_id is not None:
                conn.execute(
                    """UPDATE option_operations
                       SET account_id = ?, operation_date = ?, price = ?,
                           quantity = ?, commission = ?, total_amount = ?
                       WHERE id = ?""",
                    (account_id, op['operation_date'], op['price'], op['quantity'],
                     op.get('commission', 0), round(total, 2), op_id))
            else:
                conn.execute(
                    """UPDATE option_operations
                       SET operation_date = ?, price = ?, quantity = ?,
                           commission = ?, total_amount = ?
                       WHERE id = ?""",
                    (op['operation_date'], op['price'], op['quantity'],
                     op.get('commission', 0), round(total, 2), op_id))

    def delete_option_operation(self, op_id: int):
        with self.connect() as conn:
            conn.execute("DELETE FROM option_operations WHERE id = ?", (op_id,))

    def set_option_archived(self, option_id: int, archived: bool):
        with self.connect() as conn:
            conn.execute("UPDATE options SET is_archived = ? WHERE id = ?",
                         (1 if archived else 0, option_id))

    def get_option_position(self, option_id: int) -> dict:
        ops = self.get_option_operations(option_id)
        accounts_map = {a['id']: a for a in self.get_accounts(include_hidden=True)}
        # Для опционов — используем calculate_position с total_amount
        by_acc = defaultdict(list)
        for op in ops:
            by_acc[op.get('account_id')].append(op)

        total_qty = 0
        total_result = 0.0
        all_blocks = []
        accounts_data = []

        for acc_id, acc_ops in by_acc.items():
            pos = calculate_position(acc_ops, use_total_amount=True)
            info = accounts_map.get(acc_id, {})
            total_qty += pos['qty']
            total_result += pos['total_result']
            all_blocks.extend(pos['blocks'])
            accounts_data.append({
                'account_id': acc_id,
                'account_name': info.get('name') or f"Счёт #{acc_id}",
                'color': info.get('color') or '#F1F5F9',
                'qty': pos['qty'],
                'avg_price': pos['avg_price'],
                'total_result': pos['total_result'],
                'blocks': pos['blocks'],
                'is_archived': pos['is_archived'],
                'side': pos.get('side'),
            })

        accounts_data.sort(key=lambda a: a['account_id'] or 0)

        return {
            'qty': total_qty,
            'avg_price': None,
            'total_result': round(total_result, 2),
            'blocks': all_blocks,
            'is_archived': total_qty == 0 and len(ops) > 0,
            'side': None,
            'accounts': accounts_data,
        }

    def delete_option(self, option_id: int):
        with self.connect() as conn:
            conn.execute("DELETE FROM options WHERE id = ?", (option_id,))

    # ══════════════════ ФЬЮЧЕРСЫ ══════════════════
    def save_future(self, fut: dict) -> int:
        with self.connect() as conn:
            cur = conn.execute(
                """INSERT INTO futures
                   (base_asset, expiry_date, is_perpetual, direction, name)
                   VALUES (?, ?, ?, ?, ?)""",
                (fut['base_asset'], fut.get('expiry_date'),
                 fut.get('is_perpetual', 0), fut['direction'],
                 fut.get('name')))
            return cur.lastrowid

    def update_future(self, future_id: int, fut: dict):
        with self.connect() as conn:
            conn.execute(
                """UPDATE futures SET base_asset = ?, expiry_date = ?,
                   is_perpetual = ?, direction = ?, name = ? WHERE id = ?""",
                (fut['base_asset'], fut.get('expiry_date'),
                 fut.get('is_perpetual', 0), fut['direction'],
                 fut.get('name'), future_id))

    def get_futures(self):
        with self.connect() as conn:
            return [dict(r) for r in conn.execute(
                "SELECT * FROM futures ORDER BY base_asset")]

    def get_future(self, future_id: int):
        with self.connect() as conn:
            r = conn.execute("SELECT * FROM futures WHERE id = ?",
                             (future_id,)).fetchone()
            return dict(r) if r else None

    def save_future_operation(self, op: dict) -> int:
        if op.get('total_amount') is not None:
            total = op['total_amount']
        else:
            total = op['price'] * op['quantity'] + op.get('commission', 0)

        account_id = op.get('account_id')
        if account_id is None:
            with self.connect() as conn:
                a = conn.execute(
                    "SELECT id FROM accounts WHERE name = 'Основной'"
                ).fetchone()
                account_id = a['id'] if a else None

        with self.connect() as conn:
            cur = conn.execute(
                """INSERT INTO future_operations
                   (future_id, account_id, operation_date, price, quantity, commission, total_amount)
                   VALUES (?, ?, ?, ?, ?, ?, ?)""",
                (op['future_id'], account_id, op['operation_date'], op['price'],
                 op['quantity'], op.get('commission', 0), round(total, 2)))
            return cur.lastrowid

    def get_future_operations(self, future_id: int):
        """СПИСОК операций по фьючерсу (для расчёта позиции)."""
        with self.connect() as conn:
            rows = conn.execute(
                """SELECT * FROM future_operations
                   WHERE future_id = ? ORDER BY operation_date""",
                (future_id,)).fetchall()
            return [dict(r) for r in rows]

    def get_future_operation(self, op_id: int):
        """ОДНА операция по ID (для редактирования)."""
        with self.connect() as conn:
            r = conn.execute(
                "SELECT * FROM future_operations WHERE id = ?",
                (op_id,)).fetchone()
            return dict(r) if r else None

    def update_future_operation(self, op_id: int, op: dict):
        total = op.get('total_amount')
        if total is None:
            total = op['price'] * op['quantity'] + op.get('commission', 0)
        account_id = op.get('account_id')
        with self.connect() as conn:
            if account_id is not None:
                conn.execute(
                    """UPDATE future_operations
                       SET account_id = ?, operation_date = ?, price = ?,
                           quantity = ?, commission = ?, total_amount = ?
                       WHERE id = ?""",
                    (account_id, op['operation_date'], op['price'], op['quantity'],
                     op.get('commission', 0), round(total, 2), op_id))
            else:
                conn.execute(
                    """UPDATE future_operations
                       SET operation_date = ?, price = ?, quantity = ?,
                           commission = ?, total_amount = ?
                       WHERE id = ?""",
                    (op['operation_date'], op['price'], op['quantity'],
                     op.get('commission', 0), round(total, 2), op_id))

    def delete_future_operation(self, op_id: int):
        with self.connect() as conn:
            conn.execute("DELETE FROM future_operations WHERE id = ?", (op_id,))

    def set_future_archived(self, future_id: int, archived: bool):
        with self.connect() as conn:
            conn.execute("UPDATE futures SET is_archived = ? WHERE id = ?",
                         (1 if archived else 0, future_id))

    def get_future_position(self, future_id: int) -> dict:
        ops = self.get_future_operations(future_id)
        accounts_map = {a['id']: a for a in self.get_accounts(include_hidden=True)}
        by_acc = defaultdict(list)
        for op in ops:
            by_acc[op.get('account_id')].append(op)

        total_qty = 0
        total_result = 0.0
        all_blocks = []
        accounts_data = []

        for acc_id, acc_ops in by_acc.items():
            pos = calculate_position(acc_ops, use_total_amount=True)
            info = accounts_map.get(acc_id, {})
            total_qty += pos['qty']
            total_result += pos['total_result']
            all_blocks.extend(pos['blocks'])
            accounts_data.append({
                'account_id': acc_id,
                'account_name': info.get('name') or f"Счёт #{acc_id}",
                'color': info.get('color') or '#F1F5F9',
                'qty': pos['qty'],
                'avg_price': pos['avg_price'],
                'total_result': pos['total_result'],
                'blocks': pos['blocks'],
                'is_archived': pos['is_archived'],
                'side': pos.get('side'),
            })

        accounts_data.sort(key=lambda a: a['account_id'] or 0)

        return {
            'qty': total_qty,
            'avg_price': None,
            'total_result': round(total_result, 2),
            'blocks': all_blocks,
            'is_archived': total_qty == 0 and len(ops) > 0,
            'side': None,
            'accounts': accounts_data,
        }

    def delete_future(self, future_id: int):
        with self.connect() as conn:
            conn.execute("DELETE FROM futures WHERE id = ?", (future_id,))

    # ════════════════ ВЫПЛАТЫ ════════════════
    def save_payment(self, p: dict) -> int:
        amount = p['amount']
        account = p.get('account', 'ОСН')
        tax_rate = p.get('tax_rate', 0.13)
        after = amount if account == 'ИИС' else round(amount * (1 - tax_rate), 2)
        with self.connect() as conn:
            cur = conn.execute(
                """INSERT INTO payments
                   (asset_type, asset_id, payment_date, payment_type,
                    account, issuer_name, amount, tax_rate, amount_after_tax)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                (p['asset_type'], p['asset_id'], p['payment_date'],
                 p['payment_type'], account, p.get('issuer_name'),
                 amount, tax_rate, after))
            return cur.lastrowid

    def get_payments(self, asset_type=None, asset_id=None):
        with self.connect() as conn:
            if asset_type and asset_id:
                rows = conn.execute(
                    """SELECT * FROM payments WHERE asset_type = ? AND asset_id = ?
                       ORDER BY payment_date""",
                    (asset_type, asset_id)).fetchall()
            else:
                rows = conn.execute(
                    "SELECT * FROM payments ORDER BY payment_date").fetchall()
            return [dict(r) for r in rows]
            
    def get_all_payments(self) -> list:
        with self.connect() as conn:
            rows = conn.execute(
                "SELECT * FROM payments ORDER BY payment_date").fetchall()
            return [dict(r) for r in rows] 

    def get_payment(self, payment_id: int):
        with self.connect() as conn:
            r = conn.execute(
                "SELECT * FROM payments WHERE id = ?", (payment_id,)
            ).fetchone()
            return dict(r) if r else None

    def update_payment(self, payment_id: int, p: dict):
        amount = p['amount']
        account = p.get('account', 'ОСН')
        tax_rate = p.get('tax_rate', 0.13)
        after = amount if account == 'ИИС' else round(amount * (1 - tax_rate), 2)
        with self.connect() as conn:
            conn.execute(
                """UPDATE payments
                   SET asset_type = ?, asset_id = ?, payment_date = ?,
                       payment_type = ?, account = ?, amount = ?,
                       tax_rate = ?, amount_after_tax = ?
                   WHERE id = ?""",
                (p['asset_type'], p['asset_id'], p['payment_date'],
                 p['payment_type'], account, amount, tax_rate, after,
                 payment_id))

    def delete_payment(self, payment_id: int):
        with self.connect() as conn:
            conn.execute("DELETE FROM payments WHERE id = ?", (payment_id,))            

    # ════════════════ ПОИСК ПО ИМЕНИ ════════════════
    def find_bond_by_name(self, name: str):
        if not name:
            return None
        target = _norm_name(name)
        with self.connect() as conn:
            bonds = [dict(r) for r in conn.execute("SELECT * FROM bonds").fetchall()]
        for b in bonds:
            if _norm_name(b['name']) == target:
                return b
        for b in bonds:
            bn = _norm_name(b['name'])
            if bn and (target in bn or bn in target):
                return b
        return None

    def find_stock_by_name(self, name: str):
        if not name:
            return None
        target = _norm_name(name)
        with self.connect() as conn:
            stocks = [dict(r) for r in conn.execute("SELECT * FROM stocks").fetchall()]
        for s in stocks:
            if _norm_name(s['name']) == target:
                return s
            if s['ticker'] and s['ticker'].lower() == target:
                return s
        for s in stocks:
            sn = _norm_name(s['name'])
            if sn and (target in sn or sn in target):
                return s
        return None
           
    # ══════════════════ ДЕНЕЖНЫЕ ОПЕРАЦИИ ══════════════════
    def save_cash_operation(self, op: dict) -> int:
        with self.connect() as conn:
            cur = conn.execute(
                """INSERT INTO cash_operations
                   (operation_date, account, operation_type, amount)
                   VALUES (?, ?, ?, ?)""",
                (op['operation_date'], op['account'],
                 op['operation_type'], op['amount']))
            return cur.lastrowid

    def get_cash_operations(self) -> list:
        with self.connect() as conn:
            rows = conn.execute(
                "SELECT * FROM cash_operations ORDER BY operation_date"
            ).fetchall()
            return [dict(r) for r in rows]

    def get_cash_balance(self) -> dict:
        with self.connect() as conn:
            rows = conn.execute(
                """SELECT account,
                          SUM(CASE WHEN operation_type = 'Ввод'
                                   THEN amount ELSE -amount END) AS bal
                   FROM cash_operations
                   GROUP BY account"""
            ).fetchall()
            return {r['account']: r['bal'] or 0 for r in rows}
            
    # ══════════════════ СВОБОДНЫЕ СРЕДСТВА ══════════════════
    def get_free_cash(self) -> float:
        with self.connect() as conn:
            r = conn.execute(
                "SELECT amount FROM free_cash ORDER BY id DESC LIMIT 1"
            ).fetchone()
            return r['amount'] if r else 0.0

    def set_free_cash(self, amount: float):
        with self.connect() as conn:
            conn.execute("INSERT INTO free_cash (amount) VALUES (?)", (amount,))            

from runtime.bindings import BoundProxy

db = BoundProxy("Database")

def bind_database(instance: Database):
    db.bind(instance)
