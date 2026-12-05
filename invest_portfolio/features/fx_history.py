"""Local official ruble rates, by effective date."""
from contextlib import closing
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal
from pathlib import Path
import re
import sqlite3
from xml.etree import ElementTree

from .fx_rates import CBR_URL, parse_cbr, positive


DIRECTORY = 'https://www.cbr.ru/scripts/XML_valFull.asp'
DYNAMIC = 'https://www.cbr.ru/scripts/XML_dynamic.asp'
FIRST_YEAR = 2006


def history_path(profile):
    return Path(profile) / 'market-cache' / 'fx-history.sqlite'


def public_xml(url, params):
    """Only public official XML endpoints, no credentials or redirects."""
    import requests
    with requests.get(url, params=params, timeout=(3, 15), allow_redirects=False, stream=True) as response:
        if response.status_code != 200:
            raise OSError(f'CBR HTTP {response.status_code}')
        limit = 2 * 1024 * 1024
        raw = response.raw.read(limit + 1, decode_content=True)
        if len(raw) > limit or b'<!DOCTYPE' in raw.upper() or b'<!ENTITY' in raw.upper():
            raise ValueError('Invalid official XML response')
        return raw


class FxHistory:
    def __init__(self, path):
        self.path = Path(path).absolute()

    def connect(self, *, write=False):
        if not write:
            return sqlite3.connect(self.path.as_uri() + '?mode=ro', uri=True, timeout=3)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        db = sqlite3.connect(self.path, timeout=5)
        db.executescript("""
            CREATE TABLE IF NOT EXISTS rates (day TEXT NOT NULL, code TEXT NOT NULL,
                rate TEXT NOT NULL, PRIMARY KEY(day, code));
            CREATE TABLE IF NOT EXISTS state (key TEXT PRIMARY KEY, value TEXT NOT NULL);
        """)
        return db

    @staticmethod
    def _put(db, rows):
        db.executemany('INSERT INTO rates VALUES(?,?,?) ON CONFLICT(day,code) DO UPDATE SET rate=excluded.rate', rows)

    def save(self, book):
        with closing(self.connect(write=True)) as db, db:
            # A daily bulletin is the complete set for its effective date.
            stamp = book.effective_date.isoformat()
            db.execute('DELETE FROM rates WHERE day=?', (stamp,))
            self._put(db, ((stamp, code, str(rate)) for code, rate in book.rates.items()))

    def on(self, day):
        if not self.path.is_file():
            return None, {}
        with closing(self.connect()) as db:
            effective, = db.execute('SELECT max(day) FROM rates WHERE day<=?', (day.isoformat(),)).fetchone()
            if not effective:
                return None, {}
            rates = {code: Decimal(rate) for code, rate in db.execute('SELECT code,rate FROM rates WHERE day=?', (effective,))}
        return date.fromisoformat(effective), {'RUB': Decimal(1), **rates}

    def codes(self):
        if not self.path.is_file():
            return ('RUB',)
        with closing(self.connect()) as db:
            return ('RUB', *(code for code, in db.execute("SELECT DISTINCT code FROM rates WHERE code!='RUB' ORDER BY code")))

    def pair(self, base, quote, start, stop):
        if start > stop or not self.path.is_file():
            return []
        with closing(self.connect()) as db:
            opening, = db.execute('SELECT max(day) FROM rates WHERE day<=?', (start.isoformat(),)).fetchone()
            rows = db.execute(
                'WITH days AS (SELECT DISTINCT day FROM rates WHERE day BETWEEN ? AND ?) '
                'SELECT d.day,a.rate,b.rate FROM days d LEFT JOIN rates a ON d.day=a.day AND a.code=? '
                'LEFT JOIN rates b ON d.day=b.day AND b.code=? ORDER BY d.day',
                (opening or start.isoformat(), stop.isoformat(), base, quote),
            )
            points = []
            for day, left, right in rows:
                left = Decimal(1) if base == 'RUB' else Decimal(left) if left else None
                right = Decimal(1) if quote == 'RUB' else Decimal(right) if right else None
                points.append((max(start, date.fromisoformat(day)), left / right if left and right else None))
            return points

    def state(self, key):
        if not self.path.is_file():
            return None
        with closing(self.connect()) as db:
            row = db.execute('SELECT value FROM state WHERE key=?', (key,)).fetchone()
        return row[0] if row else None

    def refresh(self, today, fetch=public_xml, *, on_latest=None):
        def bulletin(day):
            raw = fetch(CBR_URL, {'date_req': day.strftime('%d/%m/%Y')})
            return parse_cbr(raw, day, datetime.now(timezone.utc))

        # Even during initial history backfill, the latest published table is available.
        latest = bulletin(today)
        self.save(latest)
        if on_latest:
            on_latest(latest)
        last = self.state('daily_through')
        if last:
            if date.fromisoformat(last) > today:
                return latest
            start = date.fromisoformat(last) + timedelta(days=1)
            if (today - start).days > 31:
                self.backfill(start, today - timedelta(days=1), fetch)
            else:
                for offset in range(max(0, (today-start).days)):
                    self.save(bulletin(start + timedelta(days=offset)))
        else:
            first = date(FIRST_YEAR, 1, 1)
            self.save(bulletin(first))
            self.backfill(first, today, fetch)
        with closing(self.connect(write=True)) as db, db:
            db.execute("INSERT OR REPLACE INTO state VALUES('daily_through',?)", (today.isoformat(),))
        return latest

    def backfill(self, start, stop, fetch=public_xml):
        catalog = ElementTree.fromstring(fetch(DIRECTORY, {}))
        if catalog.tag != 'Valuta':
            raise ValueError('Unexpected CBR currency directory')
        identifiers = {}
        for item in catalog.findall('Item'):
            code = (item.findtext('ISO_Char_Code') or '').strip().upper()
            key = item.get('ID', '').strip()
            if re.fullmatch(r'[A-Z]{3}', code) and re.fullmatch(r'[A-Za-z0-9]{4,20}', key):
                identifiers[key] = code
        if len(identifiers) < 20:
            raise ValueError('Incomplete CBR currency directory')
        for key, code in identifiers.items():
            checkpoint = f'series:{start}:{key}'
            checked = self.state(checkpoint)
            request_from = date.fromisoformat(checked) + timedelta(days=1) if checked else start
            if request_from > stop:
                continue
            root = ElementTree.fromstring(fetch(DYNAMIC, {
                'date_req1': request_from.strftime('%d/%m/%Y'), 'date_req2': stop.strftime('%d/%m/%Y'),
                'VAL_NM_RQ': key,
            }))
            if root.tag != 'ValCurs' or root.get('ID') != key:
                raise ValueError('Unexpected currency series')
            rows = []
            for record in root.findall('Record'):
                day = datetime.strptime(record.attrib['Date'], '%d.%m.%Y').date()
                if not request_from <= day <= stop:
                    raise ValueError('Date outside requested series')
                rate = positive(record.findtext('Value')) / positive(record.findtext('Nominal'))
                rows.append((day.isoformat(), code, str(rate)))
            with closing(self.connect(write=True)) as db, db:
                db.executemany('INSERT OR IGNORE INTO rates VALUES(?,?,?)', rows)
                db.execute('INSERT OR REPLACE INTO state VALUES(?,?)', (checkpoint, stop.isoformat()))
