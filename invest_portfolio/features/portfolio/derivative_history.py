"""Read an audited derivative snapshot without overwriting manual source records."""
import json,hashlib
from features.portfolio.recovery import fingerprint


def read_derivative_history(conn):
    if not conn.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='portfolio_derivative_history'").fetchone():return None
    rows=conn.execute('SELECT payload,digest FROM portfolio_derivative_history').fetchall()
    if len(rows)!=1:raise ValueError('Invalid derivative snapshot')
    payload,digest=rows[0]
    if hashlib.sha256(payload.encode('utf8')).hexdigest()!=digest:raise ValueError('Derivative snapshot changed')
    data=json.loads(payload)
    if data.get('version')!=1:raise ValueError('Unsupported derivative snapshot')
    for binding in data['supersedes']:
        if binding['kind']!='future':raise ValueError('Unsupported legacy binding')
        row=conn.execute('SELECT * FROM futures WHERE id=?',(binding['id'],)).fetchone()
        if row is None:raise ValueError('Legacy future missing')
        operations=[dict(v) for v in conn.execute('SELECT * FROM future_operations WHERE future_id=? ORDER BY id',(binding['id'],))]
        if conn.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='payments'").fetchone():
            if conn.execute("SELECT 1 FROM payments WHERE asset_type='future' AND asset_id=? LIMIT 1",(binding['id'],)).fetchone():
                raise ValueError('Unreconciled legacy future payment')
        if fingerprint(dict(row),operations,[])!=binding['fingerprint']:raise ValueError('Legacy future changed; reconcile again')
    return data
