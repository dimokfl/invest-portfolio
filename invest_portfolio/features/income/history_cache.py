"""Read verified statement facts from a profile-bound, separate evidence cache."""
from contextlib import closing
from pathlib import Path
import sqlite3
from .statement_overlay import read_sources


def load_history_sources(path,account_catalog,occupied=()):
    if path is None or not Path(path).is_file():return []
    with closing(sqlite3.connect(Path(path).resolve().as_uri()+'?mode=ro',uri=True)) as conn:
        conn.row_factory=sqlite3.Row;conn.execute('PRAGMA query_only=ON')
        names=dict(conn.execute('SELECT id,name FROM accounts'));sources=read_sources(conn)
    expected=dict(account_catalog);accepted=[]
    for run in sources:
        identity=run['account_id']
        if identity not in expected or names.get(identity)!=expected[identity]:raise ValueError('History account binding changed')
        if run['records'].get('issue'):raise ValueError('Statement contains unresolved issues')
        if any(r['account_id']==identity and r['file_hash']==run['file_hash'] for r in occupied):continue
        if any(r['account_id']==identity and r['start']<=run['end'] and run['start']<=r['end'] for r in (*occupied,*accepted)):
            raise ValueError('Overlapping receipt evidence requires reconciliation')
        accepted.append(run)
    return accepted
