"""Versioned reader for the supplied T-Invest XLSX statement layout.

Raw workbooks stay unchanged. Parsing does not open an application database.
"""
from collections import Counter
from dataclasses import dataclass
from datetime import date,datetime,timezone
from decimal import Decimal
import hashlib,json,re,sqlite3,warnings
from pathlib import Path
from openpyxl import load_workbook

VERSION='tinvest-xlsx-v2'
NOTE_KEYS=('Тип КД','Наименование','ISIN','Референс КД','Дата фиксации','Количество','Выплата на 1 бумагу','Валюта')


def parse_date(value):
    if isinstance(value,datetime):return value.date()
    if isinstance(value,date):return value
    for fmt in ('%d.%m.%Y','%Y-%m-%d'):
        try:return datetime.strptime(str(value).strip()[:10],fmt).date()
        except ValueError:pass
    return None


def number(value):
    if value is None or value=='':return Decimal(0)
    text=str(value).strip().replace('\u00a0','').replace(' ','').replace(',','.')
    result=Decimal(text)
    if not result.is_finite():raise ValueError('Non-finite statement amount')
    return result


def note_fields(note):
    keys='|'.join(re.escape(key) for key in NOTE_KEYS)
    return dict(re.findall(r'(?:^|,\s*)('+keys+r'):\s*(.*?)(?=,\s*(?:'+keys+r'):|$)',str(note)))


@dataclass(frozen=True)
class ParsedStatement:
    path:Path
    file_hash:str
    start:date
    end:date
    income:tuple
    tax:tuple
    positions:tuple
    cash:tuple
    principal:tuple
    issues:tuple


def registry_record(prior,isin,code,name,security_type):
    codes=sorted(set([*prior.get('codes',()),code,isin]))
    preferred=prior.get('code') if prior.get('code') and prior['code']!=isin else code
    return dict(code=preferred,codes=codes,name=name,security_type=security_type)


def parse_statement(path):
    path=Path(path).resolve()
    match=re.fullmatch(r'broker-report-(\d{4}-\d{2}-\d{2})-(\d{4}-\d{2}-\d{2})\.xlsx',path.name)
    if not match:raise ValueError('Unsupported statement filename')
    start,end=map(date.fromisoformat,match.groups())
    if end<start:raise ValueError('Invalid statement period')
    with warnings.catch_warnings():
        warnings.simplefilter('ignore',UserWarning)
        wb=load_workbook(path,read_only=True,data_only=True)
        try:
            if len(wb.worksheets)!=1 or wb.active.title!='broker_rep':raise ValueError('Unsupported statement layout')
            ws=wb.active;ws.reset_dimensions()  # Broker exports often claim dimension A1.
            rows=list(ws.iter_rows(values_only=True));sheet=ws.title
        finally:wb.close()
    section='';cash_header=False;position_header=False;registry={};position_rows=[]
    income=[];tax=[];principal=[];cash=[];issues=[];occurrences=Counter()
    def cell(row,index):return row[index] if index<len(row) else None
    for row_number,row in enumerate(rows,1):
        first=str(cell(row,0) or '').strip()
        if re.match(r'^[1-7]\.(?:[1-9])?\s',first):section=first
        if section.startswith('4.1 ') and cell(row,16) and cell(row,22) and re.fullmatch(r'[A-Z]{2}[A-Z0-9]{10}',str(cell(row,22))):
            isin=str(cell(row,22));code=str(cell(row,16));prior=registry.get(isin,{})
            registry[isin]=registry_record(prior,isin,code,str(cell(row,0)),str(cell(row,55) or ''))
        if section.startswith('3.1 '):
            if cell(row,13)=='Код актива' and cell(row,20)=='ISIN' and cell(row,67)=='Исходящий остаток':position_header=True;continue
            if position_header and cell(row,20) and re.fullmatch(r'[A-Z]{2}[A-Z0-9]{10}',str(cell(row,20))):
                position_rows.append({'isin':str(cell(row,20)),'code':str(cell(row,13)),
                    'name':str(cell(row,0)),'quantity':str(number(cell(row,67))),'planned_quantity':str(number(cell(row,78))),
                    'row':row_number})
        if not section.startswith('2. '):continue
        if cell(row,0)=='Дата' and cell(row,37)=='Операция' and cell(row,52)=='Сумма зачисления' and cell(row,65)=='Сумма списания':cash_header=True;continue
        if not cash_header and re.fullmatch(r'[A-Z]{3}',first):
            cash.append({'currency':first,'closing':str(number(cell(row,20))),'row':row_number});continue
        op_day=parse_date(cell(row,0))
        if not cash_header or op_day is None:continue
        executed=parse_date(cell(row,22)) or op_day
        if not start<=op_day<=end or executed>end:
            issues.append({'row':row_number,'code':'cash_date_outside_coverage'});continue
        operation=str(cell(row,37) or '').strip();note=str(cell(row,76) or '')
        credit=number(cell(row,52));debit=number(cell(row,65));fields=note_fields(note)
        isin=fields.get('ISIN','').strip();currency=fields.get('Валюта','').strip().upper()
        fingerprint=hashlib.sha256(json.dumps([str(op_day),str(cell(row,10)),str(executed),operation,str(credit),str(debit),note],ensure_ascii=False).encode('utf-8')).hexdigest()
        ordinal=occurrences[fingerprint];occurrences[fingerprint]+=1
        base={'key':fingerprint+':'+str(ordinal),'day':executed.isoformat(),'row':row_number,
              'isin':isin,'currency':currency,'evidence':sheet+'!'+str(row_number)}
        if operation.startswith('Налог'):
            tax.append({**base,'amount':str(debit-credit),'operation':operation});continue
        if operation!='Выплата доходов по корпоративным действиям':continue
        subtype=fields.get('Тип КД','').lower()
        if 'погаш' in subtype or 'амортиз' in subtype:
            principal.append({**base,'amount':str(credit),'subtype':fields.get('Тип КД','')});continue
        kind='coupon' if ('по облигациям' in subtype or 'купон' in subtype) else 'dividend' if 'дивиденд' in subtype else None
        if kind is None:
            issues.append({'row':row_number,'code':'unsupported_corporate_income_kind'});continue
        if not isin or not re.fullmatch(r'[A-Z]{3}',currency) or credit<=0 or debit!=0:
            issues.append({'row':row_number,'code':'unsupported_income_identity_currency_or_sign'});continue
        quantity_text=fields.get('Количество','').replace(' шт.','').replace('шт.','').strip()
        try:
            quantity=number(quantity_text);unit=number(fields.get('Выплата на 1 бумагу'))
        except Exception:
            issues.append({'row':row_number,'code':'invalid_unit_or_quantity'});continue
        if quantity<=0 or unit<=0 or abs(quantity*unit-credit)>Decimal('0.01'):
            issues.append({'row':row_number,'code':'income_unit_quantity_mismatch'});continue
        income.append({**base,'kind':kind,'name':fields.get('Наименование') or isin,'gross':str(credit),
            'unit':str(unit),'quantity':str(quantity),'record_date':str(parse_date(fields.get('Дата фиксации')) or ''),
            'corporate_ref':fields.get('Референс КД','')})
    if not cash_header or not position_header:raise ValueError('Required cash/position headers not recognized')
    positions=tuple({**row,**registry.get(row['isin'],{})} for row in position_rows)
    income=tuple({**item,'codes':registry.get(item['isin'],{}).get('codes',[])} for item in income)
    return ParsedStatement(path,hashlib.sha256(path.read_bytes()).hexdigest(),start,end,income,tuple(tax),positions,tuple(cash),tuple(principal),tuple(issues))


SCHEMA="""
CREATE TABLE IF NOT EXISTS broker_statement_runs (
 id TEXT PRIMARY KEY,file_hash TEXT NOT NULL,path TEXT NOT NULL,account_id INTEGER NOT NULL REFERENCES accounts(id),
 start TEXT NOT NULL,end TEXT NOT NULL,parser_version TEXT NOT NULL,active INTEGER NOT NULL,imported_at TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS broker_statement_records (
 run_id TEXT NOT NULL REFERENCES broker_statement_runs(id), category TEXT NOT NULL, record_key TEXT NOT NULL,
 payload TEXT NOT NULL,PRIMARY KEY(run_id,category,record_key));
"""


def import_statement(conn,statement,account_id):
    from persistence.migrations import execute_script
    if conn.in_transaction:raise ValueError('Import requires an idle connection')
    conn.execute('PRAGMA foreign_keys=ON');conn.execute('BEGIN IMMEDIATE')
    try:
        execute_script(conn,SCHEMA)
        if conn.execute('SELECT 1 FROM accounts WHERE id=?',(account_id,)).fetchone() is None:raise ValueError('Unknown existing account')
        identity=str(account_id)+':'+statement.file_hash+':'+VERSION
        if conn.execute('SELECT 1 FROM broker_statement_runs WHERE id=?',(identity,)).fetchone():conn.rollback();return False
        prior=conn.execute('SELECT id,start,end FROM broker_statement_runs WHERE account_id=? AND active=1',(account_id,)).fetchall()
        for old_id,old_start,old_end in prior:
            if old_start<=statement.end.isoformat() and statement.start.isoformat()<=old_end:
                if statement.start.isoformat()>old_start or statement.end.isoformat()<old_end:
                    raise ValueError('Partially overlapping replacement needs reconciliation')
                conn.execute('UPDATE broker_statement_runs SET active=0 WHERE id=?',(old_id,))
        conn.execute('INSERT INTO broker_statement_runs VALUES(?,?,?,?,?,?,?,?,?)',(identity,statement.file_hash,str(statement.path),account_id,
            statement.start.isoformat(),statement.end.isoformat(),VERSION,1,datetime.now(timezone.utc).isoformat()))
        for category,records in (('income',statement.income),('tax',statement.tax),('position',statement.positions),('cash',statement.cash),('principal',statement.principal),('issue',statement.issues)):
            for index,record in enumerate(records):
                conn.execute('INSERT INTO broker_statement_records VALUES(?,?,?,?)',
                    (identity,category,record.get('key',str(index)),json.dumps(record,ensure_ascii=False,sort_keys=True)))
        conn.commit();return True
    except BaseException:
        conn.rollback();raise


def existing_account_for_folder(conn,folder):
    role='иис' if 'иис' in folder.lower() else 'облиг' if 'облиг' in folder.lower() else 'акц' if 'акц' in folder.lower() else None
    if role is None:raise ValueError('Unknown report folder role')
    candidates=[identity for identity,name in conn.execute('SELECT id,name FROM accounts') if role in name.lower() or (role=='облиг' and name.strip().lower()=='основной')]
    if len(candidates)!=1:raise ValueError('Folder needs an explicit existing-account mapping')
    return candidates[0]
