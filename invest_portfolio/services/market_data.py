"""
Единый сервис получения текущих цен.
Сейчас: MOEX. Позже добавим ALOR/SPBEX.
"""
from typing import Optional, Dict
from services.moex_api import MoexAPI
from database import db


class MarketDataService:
    def __init__(self, database=None):
        self.db = db if database is None else database
        self.moex = MoexAPI()
        from services.cbr_api import CbrAPI
        from features.fx_rates import profile_fx_path
        self.cbr = CbrAPI(profile_fx_path(self.db.db_path.parent))

    def get_bond_current_price(self, ticker: str,
                               nominal_rub: float = 1000,
                               nominal_currency: float = None,
                               currency: str = 'RUB',
                               fx_rates: Dict[str, float] = None) -> Optional[Dict]:
        """
        Считает цену в рублях:
        - RUB: цена% × nominal_rub / 100
        - валютные: цена% × nominal_currency × курс ЦБ / 100
        """
        price_pct = self.moex.get_bond_price(ticker)
        if price_pct is None:
            return None

        currency = (currency or 'RUB').upper()

        if currency == 'RUB':
            price_rub = price_pct / 100 * nominal_rub
        else:
            nom_cur = nominal_currency or 100
            rates = fx_rates if fx_rates is not None else self.cbr.get_rates()
            rate = rates.get(currency)
            if not rate:
                return None
            price_rub = price_pct / 100 * nom_cur * rate

        return {
            'price_pct': price_pct,
            'price_rub': round(price_rub, 2),
            'source': 'MOEX',
        }

    def get_stock_current_price(self, ticker: str) -> Optional[Dict]:
        price = self.moex.get_stock_price(ticker)
        if price is None:
            return None
        return {'price': price, 'source': 'MOEX'}

    def refresh_all_bonds(self) -> Dict:
        bonds = self.db.get_bonds()
        updated = 0
        failed = []
        need_fx = any((b.get('currency_type') or 'RUB').upper() != 'RUB'
                      for b in bonds)
        fx_rates = self.cbr.get_rates() if need_fx else {}
        for b in bonds:
            try:
                res = self.get_bond_current_price(
                    b['ticker'],
                    nominal_rub=b.get('nominal_rub') or 1000,
                    nominal_currency=b.get('nominal_currency'),
                    currency=b.get('currency_type') or 'RUB',
                    fx_rates=fx_rates,
                )
                if res:
                    self.db.update_bond_price(b['id'], res['price_rub'],
                                         res['price_pct'], res['source'])
                    updated += 1
                else:
                    failed.append(b['ticker'])
            except Exception as e:
                failed.append(f"{b['ticker']} ({e})")
        return {'updated': updated, 'failed': failed}

    def refresh_all_stocks(self) -> Dict:
        stocks = self.db.get_stocks()
        updated = 0
        failed = []
        for s in stocks:
            res = self.get_stock_current_price(s['ticker'])
            if res:
                self.db.update_stock_price(s['id'], res['price'], res['source'])
                updated += 1
            else:
                failed.append(s['ticker'])
        return {'updated': updated, 'failed': failed}
        
    def refresh_all_funds(self) -> Dict:
        funds = self.db.get_funds()
        updated = 0
        failed = []
        for f in funds:
            try:
                res = self.get_stock_current_price(f['ticker'])
                if res:
                    self.db.update_fund_price(f['id'], res['price'], res['source'])
                    updated += 1
                else:
                    failed.append(f['ticker'])
            except Exception as e:
                failed.append(f"{f['ticker']} ({e})")
        return {'updated': updated, 'failed': failed}

    def refresh_market_prices(self) -> dict:
        """Обновляет только рыночные цены; операции и выплаты не меняет."""
        components = {}
        for name, refresh in (
            ('bonds', self.refresh_all_bonds),
            ('stocks', self.refresh_all_stocks),
            ('funds', self.refresh_all_funds),
        ):
            try:
                result = refresh()
                components[name] = {
                    'updated': int(result.get('updated', 0)),
                    'failed': len(result.get('failed', [])),
                }
            except Exception:
                components[name] = {'updated': 0, 'failed': 1}
        return {
            'components': components,
            'updated': sum(item['updated'] for item in components.values()),
            'failed': sum(item['failed'] for item in components.values()),
            'total': sum(item['updated'] + item['failed']
                         for item in components.values()),
        }
        
    # ─────────── КУПОНЫ ───────────
    def refresh_bond_coupon(self, bond: dict) -> dict:
        """
        Обновляет купон облигации:
          1) график купонов (bondization) → value_rub и valueprc
          2) fallback: общий info (get_bond_info)
          3) крайний fallback: CBR-пересчёт, если value_rub не пришёл
        """
        ticker = bond.get('ticker')
        currency = (bond.get('currency_type') or 'RUB').upper()

        last = self.moex.get_last_coupon(ticker)

        # Купон в рублях
        coupon_rub = last.get('value_rub')
        # Купон в валюте номинала (только для валютных)
        coupon_currency = None
        if currency != 'RUB':
            coupon_currency = last.get('value')
            # Если MOEX не вернул value_rub — пересчитаем через ЦБ
            if coupon_rub is None and coupon_currency is not None:
                rate = self.cbr.get_rate(currency)
                if rate:
                    coupon_rub = round(coupon_currency * rate, 2)

        # Процент
        percent = last.get('percent')

        # Fallback — общая информация
        if coupon_rub is None:
            info = self.moex.get_bond_info(ticker) or {}
            coupon_rub = info.get('coupon_value')
            if percent is None:
                percent = info.get('coupon_percent')

        if coupon_rub is None:
            return {'updated': False, 'reason': 'MOEX не вернул купоны'}

        self.db.update_bond_coupon(
            bond['id'],
            coupon_rub=coupon_rub,
            coupon_percent=str(percent) if percent is not None else None,
            coupon_currency=coupon_currency,
        )
        return {'updated': True, 'reason': ''}

    def refresh_all_bond_coupons(self) -> dict:
        """Обновляет купоны по всем облигациям."""
        bonds = self.db.get_bonds()
        updated, failed = 0, []
        for b in bonds:
            try:
                r = self.refresh_bond_coupon(b)
                if r['updated']:
                    updated += 1
                else:
                    failed.append(f"{b['ticker']} ({r['reason']})")
            except Exception as e:
                failed.append(f"{b['ticker']} ({e})")
        return {'updated': updated, 'failed': failed}  

    def refresh_bond_offer(self, bond: dict) -> dict:
        """
        Обновляет флаг оферты:
          - если оферт нет → offer=0, offer_date=NULL, offer_type=NULL
          - если есть → offer=1 + ближайшая будущая (или последняя прошедшая)
        """
        ticker = bond.get('ticker')
        offers = self.moex.get_bond_offers(ticker)

        if not offers:
            with self.db.connect() as conn:
                conn.execute(
                    "UPDATE bonds SET offer = 0, offer_date = NULL, "
                    "offer_type = NULL WHERE id = ?", (bond['id'],))
            return {'updated': True, 'reason': 'нет оферт'}

        from datetime import date as _d
        today = _d.today().isoformat()

        # Ближайшая будущая; если нет — последняя прошедшая
        future = sorted([o for o in offers if o.get('date') and o['date'] >= today],
                        key=lambda x: x['date'])
        if future:
            chosen = future[0]
        else:
            past = sorted([o for o in offers if o.get('date')],
                          key=lambda x: x['date'])
            chosen = past[-1] if past else None

        if not chosen:
            with self.db.connect() as conn:
                conn.execute(
                    "UPDATE bonds SET offer = 0, offer_date = NULL, "
                    "offer_type = NULL WHERE id = ?", (bond['id'],))
            return {'updated': True, 'reason': 'нет валидных дат'}

        with self.db.connect() as conn:
            conn.execute(
                "UPDATE bonds SET offer = 1, offer_date = ?, offer_type = ? "
                "WHERE id = ?",
                (chosen['date'], chosen.get('type'), bond['id']))
        return {'updated': True, 'reason': ''}

    def refresh_all_bond_offers(self) -> dict:
        bonds = self.db.get_bonds()
        updated, failed = 0, []
        for b in bonds:
            try:
                r = self.refresh_bond_offer(b)
                if r['updated']:
                    updated += 1
                else:
                    failed.append(f"{b['ticker']} ({r['reason']})")
            except Exception as e:
                failed.append(f"{b['ticker']} ({e})")
        return {'updated': updated, 'failed': failed}

    def refresh_bond_amortization(self, bond: dict) -> dict:
        """
        Обновляет флаг амортизации.
        Настоящая амортизация — записи с data_source != 'maturity'.
        Если таких нет — амортизации нет, ставим 0.
        """
        ticker = bond.get('ticker')
        amorts = self.moex.get_bond_amortizations(ticker)
        if not amorts:
            # У облигации вообще нет блока амортизаций — точно нет
            with self.db.connect() as conn:
                conn.execute(
                    "UPDATE bonds SET amortization = 0, amortization_date = NULL "
                    "WHERE id = ?", (bond['id'],))
            return {'updated': True, 'reason': 'нет амортизации'}

        # Оставляем только реальные амортизации (не погашение)
        real = [a for a in amorts if a.get('data_source') != 'maturity']

        if not real:
            # Только запись о погашении — амортизации нет
            with self.db.connect() as conn:
                conn.execute(
                    "UPDATE bonds SET amortization = 0, amortization_date = NULL "
                    "WHERE id = ?", (bond['id'],))
            return {'updated': True, 'reason': 'только погашение'}

        from datetime import date as _d
        today = _d.today().isoformat()

        future = sorted([a for a in real if a.get('date') and a['date'] >= today],
                        key=lambda x: x['date'])
        if not future:
            # Все амортизации в прошлом
            with self.db.connect() as conn:
                conn.execute(
                    "UPDATE bonds SET amortization = 0, amortization_date = NULL "
                    "WHERE id = ?", (bond['id'],))
            return {'updated': True, 'reason': 'амортизации завершены'}

        chosen = future[0]
        with self.db.connect() as conn:
            conn.execute(
                "UPDATE bonds SET amortization = 1, amortization_date = ? "
                "WHERE id = ?", (chosen['date'], bond['id']))
        return {'updated': True, 'reason': ''}

    def refresh_all_bond_amortizations(self) -> dict:
        bonds = self.db.get_bonds()
        updated, failed = 0, []
        for b in bonds:
            try:
                r = self.refresh_bond_amortization(b)
                if r['updated']:
                    updated += 1
                else:
                    failed.append(f"{b['ticker']} ({r['reason']})")
            except Exception as e:
                failed.append(f"{b['ticker']} ({e})")
        return {'updated': updated, 'failed': failed}
