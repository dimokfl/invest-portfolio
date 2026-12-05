"""Клиент MOEX ISS API — с авто-поиском борда."""
from services.http_client import get_json
from services.http_policy import SourceUnavailable
from typing import Optional, Dict, List

BASE = "https://iss.moex.com/iss"


class MoexAPI:
    @staticmethod
    def _schedule_rows(data, table):
        """Validate presence/shape before any downstream absence-based DB update."""
        from datetime import date
        block = data.get(table) if isinstance(data, dict) else None
        if not isinstance(block, dict):
            raise SourceUnavailable('iss.moex.com', 'missing_schedule')
        columns, rows = block.get('columns'), block.get('data')
        if (not isinstance(columns, list) or not columns
                or not all(isinstance(c, str) for c in columns)
                or not isinstance(rows, list)):
            raise SourceUnavailable('iss.moex.com', 'invalid_schedule_shape')
        columns = [c.lower() for c in columns]
        day_key = 'amortdate' if table == 'amortizations' else 'offerdate'
        type_key = 'data_source' if table == 'amortizations' else 'offertype'
        if (len(set(columns)) != len(columns)
                or not {day_key, type_key}.issubset(columns)):
            raise SourceUnavailable('iss.moex.com', 'incomplete_schedule_columns')
        result = []
        for row in rows:
            if not isinstance(row, list) or len(row) != len(columns):
                raise SourceUnavailable('iss.moex.com', 'invalid_schedule_row')
            item = dict(zip(columns, row))
            try:
                date.fromisoformat(str(item.get(day_key))[:10])
            except ValueError:
                raise SourceUnavailable('iss.moex.com', 'unknown_schedule_date') from None
            if not isinstance(item.get(type_key), str) or not item[type_key].strip():
                raise SourceUnavailable('iss.moex.com', 'unknown_schedule_type')
            result.append(item)
        return result

    def _get(self, path: str, *, strict=False, **params):
        params.setdefault('iss.meta', 'off')
        return get_json(f"{BASE}{path}", params=params, raise_on_error=strict)

    # ──────────── Поиск бордов, где торгуется бумага ────────────
    def find_boards(self, ticker: str, market: str = 'bonds') -> List[str]:
        """
        Возвращает список бордов, где есть бумага.
        market: 'bonds' | 'shares'
        """
        data = self._get(
            f"/securities/{ticker}.json",
            **{'iss.only': 'boards'}
        )
        if not data or not data.get('boards', {}).get('data'):
            return []
        cols = data['boards']['columns']
        boards = []
        for row in data['boards']['data']:
            item = dict(zip(cols, row))
            if item.get('market') != market:
                continue
            if item.get('is_traded') == 0:
                continue
            boards.append(item.get('boardid'))
        return boards

    # ──────────── ОБЛИГАЦИИ ────────────
    def get_bond_info(self, ticker: str) -> Optional[Dict]:
        # Если бумага на MOEX — найдём её борд и запросим данные
        boards = self.find_boards(ticker, market='bonds')
        # Добавляем стандартные борды на всякий случай
        all_boards = list(dict.fromkeys(boards + ['TQCB', 'TQOB', 'TQIR',
                                                  'TQIF', 'TQTC', 'TQRD',
                                                  'TQUD', 'TQTE']))
        for board in all_boards:
            data = self._get(
                f"/engines/stock/markets/bonds/boards/{board}"
                f"/securities/{ticker}.json",
                **{'iss.only': 'securities'}
            )
            if data and data.get('securities', {}).get('data'):
                cols = data['securities']['columns']
                row = dict(zip(cols, data['securities']['data'][0]))
                return self._parse_bond(row, board)
        return None

    def _parse_bond(self, row: dict, board: str) -> Dict:
        return {
            'ticker': row.get('SECID'),
            'name': row.get('SHORTNAME'),
            'issue_date': self._date(row.get('ISSUEDATE')),
            'maturity_date': self._date(row.get('MATDATE')),
            'coupon_percent': row.get('COUPONPERCENT'),
            'coupon_value': row.get('COUPONVALUE'),
            'coupon_frequency': self._freq(row.get('COUPONPERIOD', 0)),
            'nominal': row.get('FACEVALUE', 1000),
            'amortization': 1 if row.get('AMORTIZATION') else 0,
            'offer': 1 if row.get('OFFERDATE') else 0,
            'offer_date': self._date(row.get('OFFERDATE')),
            'bond_type': 'Гос' if board in ('TQOB',) else 'Корп',
            'currency': (row.get('FACEUNIT') or 'RUB').upper(),
        }

    def get_bond_price(self, ticker: str) -> Optional[float]:
        """
        Возвращает цену в % от номинала.
        Автоматически находит борд, где бумага торгуется.
        """
        boards = self.find_boards(ticker, market='bonds')
        all_boards = list(dict.fromkeys(
            boards + ['TQCB', 'TQOB', 'TQIR', 'TQIF', 'TQTC', 'TQRD',
                      'TQUD', 'TQTE']
        ))
        for board in all_boards:
            data = self._get(
                f"/engines/stock/markets/bonds/boards/{board}"
                f"/securities/{ticker}.json",
                **{'iss.only': 'marketdata',
                   'marketdata.columns': 'SECID,LAST,LCLOSEPRICE,LCURRENTPRICE,MARKETPRICE'}
            )
            if data and data.get('marketdata', {}).get('data'):
                cols = data['marketdata']['columns']
                row = dict(zip(cols, data['marketdata']['data'][0]))
                price = (row.get('LAST')
                         or row.get('LCURRENTPRICE')
                         or row.get('LCLOSEPRICE')
                         or row.get('MARKETPRICE'))
                if price:
                    return float(price)
        return None
        
    def get_bond_coupons(self, ticker: str) -> list:
        """
        График купонных выплат (bondization).
        MOEX отдаёт колонки в нижнем регистре.
        """
        data = self._get(f"/securities/{ticker}/bondization.json",
                         **{'iss.only': 'coupons'})
        result = []
        if not data or not isinstance(data, dict):
            return result

        block = data.get('coupons')
        if not isinstance(block, dict):
            return result

        cols = [str(c).lower() for c in block.get('columns', [])]
        for r in block.get('data', []) or []:
            item = dict(zip(cols, r))
            result.append({
                'date': self._date(item.get('coupondate')),
                'value': item.get('value'),            # в валюте номинала
                'value_rub': item.get('value_rub'),    # в рублях
                'percent': item.get('valueprc'),       # в %
                'faceunit': item.get('faceunit'),
            })
        return result

    def get_last_coupon(self, ticker: str) -> dict:
        """
        Последний прошедший или ближайший купон.
        Возвращает {date, value, value_rub, percent, faceunit} или {}.
        """
        coupons = self.get_bond_coupons(ticker)
        valid = [c for c in coupons if c.get('date')]
        if not valid:
            return {}

        from datetime import date as _date_cls
        today = _date_cls.today().isoformat()

        valid.sort(key=lambda x: x['date'])
        past = [c for c in valid if c['date'] <= today]
        if past:
            return past[-1]
        return valid[0]

    def get_bond_amortizations(self, ticker: str) -> list:
        """Only a validated successful empty schedule confirms no amortization."""
        data = self._get(f'/securities/{ticker}/bondization.json', strict=True,
                         **{'iss.only': 'amortizations'})
        result = []
        for item in self._schedule_rows(data, 'amortizations'):
            result.append({
                'date': self._date(item.get('amortdate')),
                'value': item.get('value'),
                'value_rub': item.get('value_rub'),
                'percent': item.get('valueprc'),
                'data_source': item.get('data_source'),
            })
        return result

    def get_bond_offers(self, ticker: str) -> list:
        """An unreachable provider does not clear a saved offer."""
        data = self._get(f'/securities/{ticker}/bondization.json', strict=True,
                         **{'iss.only': 'offers'})
        result = []
        for item in self._schedule_rows(data, 'offers'):
            if item['offertype'].lower() == 'maturity':
                continue
            result.append({
                'date': self._date(item.get('offerdate')),
                'type': item.get('offertype'),
                'price': item.get('price'),
                'agent': item.get('agent'),
            })
        return result

    # ──────────── АКЦИИ ────────────
    def get_stock_info(self, ticker: str) -> Optional[Dict]:
        boards = self.find_boards(ticker, market='shares')
        all_boards = list(dict.fromkeys(boards + ['TQBR', 'TQTF', 'TQIF']))
        for board in all_boards:
            data = self._get(
                f"/engines/stock/markets/shares/boards/{board}"
                f"/securities/{ticker}.json",
                **{'iss.only': 'securities'}
            )
            if data and data.get('securities', {}).get('data'):
                cols = data['securities']['columns']
                row = dict(zip(cols, data['securities']['data'][0]))
                return {
                    'ticker': row.get('SECID'),
                    'name': row.get('SHORTNAME'),
                    'isin': row.get('ISIN'),
                }
        return None

    def get_stock_price(self, ticker: str) -> Optional[float]:
        boards = self.find_boards(ticker, market='shares')
        all_boards = list(dict.fromkeys(boards + ['TQBR', 'TQTF', 'TQIF']))
        for board in all_boards:
            data = self._get(
                f"/engines/stock/markets/shares/boards/{board}"
                f"/securities/{ticker}.json",
                **{'iss.only': 'marketdata',
                   'marketdata.columns': 'SECID,LAST,LCLOSEPRICE,LCURRENTPRICE,MARKETPRICE'}
            )
            if data and data.get('marketdata', {}).get('data'):
                cols = data['marketdata']['columns']
                row = dict(zip(cols, data['marketdata']['data'][0]))
                price = (row.get('LAST')
                         or row.get('LCURRENTPRICE')
                         or row.get('LCLOSEPRICE')
                         or row.get('MARKETPRICE'))
                if price:
                    return float(price)
        return None

    @staticmethod
    def _date(v):
        if not v or v == '0000-00-00':
            return None
        return str(v)[:10]

    @staticmethod
    def _freq(period_days: int) -> int:
        if not period_days:
            return 0
        if period_days <= 35: return 12
        if period_days <= 100: return 4
        if period_days <= 200: return 2
        return 1