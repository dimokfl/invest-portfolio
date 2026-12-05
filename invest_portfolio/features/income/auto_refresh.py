"""Freshness policy and isolated public-schedule cache refresh."""
from datetime import datetime,timezone,timedelta
from concurrent.futures import ThreadPoolExecutor,as_completed
from pathlib import Path
from contextlib import closing
import sqlite3
from .published_coupons import save_coupon_cache,read_coupon_cache
from .public_bond_reference import fetch_schedule as fetch_coupon_schedule

TTL=timedelta(hours=6)


def due_codes(data,now):
    codes={str(data.assets[key[:2]].get('ticker') or '').strip().upper() for key in data.operations if key[0]=='bond' and data.quantity_on(key,data.today)>0}
    result=[]
    for code in sorted(codes- {''}):
        cached=data.published_coupon_cache.get(code,{})
        try:
            fetched=datetime.fromisoformat(cached['fetched_at'])
            if fetched.utcoffset() is None:raise ValueError('Timestamp without timezone')
            age=now-fetched
            if timedelta(0)<=age<TTL:continue
        except (KeyError,TypeError,ValueError):pass
        result.append(code)
    return result


def refresh_codes(codes,path,progress=lambda done,total:None,fetch=fetch_coupon_schedule,fallback_cache=None):
    path=Path(path).resolve()
    if path.parent.name.lower()=='data':raise ValueError('Only isolated preview cache is writable')
    success=failed=0
    with closing(sqlite3.connect(path,timeout=10)) as conn,ThreadPoolExecutor(max_workers=3) as pool:
        pending={pool.submit(fetch,code):code for code in codes}
        for future in as_completed(pending):
            code=pending[future]
            try:
                value=future.result()
                if value.get('code')!=code or not value.get('complete'):raise ValueError('Invalid cache revision')
                previous=read_coupon_cache(conn).get(code) or (fallback_cache or {}).get(code)
                if previous and previous.get('rows') and not value.get('rows'):raise ValueError('Empty refresh cannot replace a nonempty schedule')
                if previous:
                    incoming=value.get('reference',{}).get('updated_at')
                    prior=previous.get('reference',{}).get('updated_at')
                    if incoming and prior and datetime.fromisoformat(incoming)<datetime.fromisoformat(prior):
                        raise ValueError('Source timestamp regression')
                    if datetime.fromisoformat(value['fetched_at'])<datetime.fromisoformat(previous['fetched_at']):
                        raise ValueError('Fetch timestamp regression')
                    future=lambda item:{r['day'] for r in item.get('rows',()) if r['day']>=value['fetched_at'][:10] and not r.get('date_estimated')}
                    if incoming and prior and incoming==prior and not future(previous)<=future(value):
                        raise ValueError('Schedule lost coverage without a source revision')
                save_coupon_cache(conn,code,value);success+=1
            except Exception:failed+=1
            progress(success+failed,len(codes))
    return success,failed
