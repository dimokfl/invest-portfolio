"""Legacy interface backed by the same dated official CBR adapter."""
from datetime import datetime,timezone
from features.fx_rates import fetch_book,load_book

class CbrAPI:
    URL='https://www.cbr.ru/scripts/XML_daily.asp'
    def __init__(self,cache_path=None):self.cache_path=cache_path
    def _fetch(self):
        cached=load_book(self.cache_path) if self.cache_path else None
        if cached:
            age=(datetime.now(timezone.utc)-datetime.fromisoformat(cached.fetched_at)).total_seconds()
            if 0<=age<6*3600:return cached
        try:return fetch_book()
        except Exception:return cached
    def get_rates(self):
        book=self._fetch()
        return {code:float(value) for code,value in book.rates.items()} if book else {'RUB':1.0}
    def get_rate(self,code):
        code=(code or 'RUB').upper()
        return 1.0 if code in ('RUB','SUR') else self.get_rates().get(code)
    def get_date(self):
        book=self._fetch()
        return book.effective_date.isoformat() if book else None
