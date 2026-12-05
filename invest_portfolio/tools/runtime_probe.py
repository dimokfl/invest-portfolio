"""Actual shipped entry points, timed exit and synthetic temporary profile only."""
import argparse
from pathlib import Path
import os
import sys
import tempfile
from unittest.mock import patch


def run_entry_with_errors(entry):
    errors=[];previous=sys.excepthook
    def callback(typ,value,tb):errors.append(typ.__name__)
    sys.excepthook=callback
    try:
        result=entry()
        if errors:raise RuntimeError('Qt callback errors: '+','.join(errors))
        if result not in (0,None):raise RuntimeError('Entry point returned failure')
        return result
    finally:sys.excepthook=previous


def invoke_entry(mode,profile):
    from PyQt6.QtWidgets import QApplication as RealApplication
    from PyQt6.QtGui import QFontDatabase
    from PyQt6.QtCore import QTimer
    class TimedApplication(RealApplication):
        def __init__(self,*args,**kwargs):
            super().__init__(*args,**kwargs)
            for name in ('segoeui.ttf','segoeuib.ttf','seguiemj.ttf'):
                font=Path(os.environ.get('WINDIR','C:/Windows'))/'Fonts'/name
                if font.is_file():QFontDatabase.addApplicationFont(str(font))
        def exec(self):
            QTimer.singleShot(250,self.quit)
            return super().exec()
    with patch('PyQt6.QtWidgets.QApplication',TimedApplication):
        if mode=='original':
            import main as shipped
            return shipped.main(['--data-dir',str(profile),'--offline'])
        from tools import companion_release as shipped
        return shipped.main(['--data-dir',str(profile)])


def main(argv=None):
    parser=argparse.ArgumentParser();parser.add_argument('--mode',choices=['original','monitor'],required=True);args=parser.parse_args(argv)
    os.environ['QT_QPA_PLATFORM']='offscreen'
    with tempfile.TemporaryDirectory(prefix='investments-probe-') as temporary,patch('socket.socket.connect',side_effect=RuntimeError('Probe network disabled')):
        from runtime.config import RuntimeConfig
        from runtime.bootstrap import build_context,initialize_context
        profile=Path(temporary)/'profile'
        context=initialize_context(build_context(RuntimeConfig(profile,offline=True)))
        with context.db.connect() as conn:
            account=conn.execute('SELECT id FROM accounts ORDER BY id LIMIT 1').fetchone()[0]
            bond=conn.execute("INSERT INTO bonds(ticker,name,currency_type,nominal_rub,current_price_rub,coupon_type) VALUES('SYNTHETIC','Synthetic bond','RUB',1000,1010,'Фикс')").lastrowid
            conn.execute("INSERT INTO bond_operations(bond_id,account_id,operation_date,price,quantity,commission) VALUES(?,?,'2026-01-01',1000,2,0)",(bond,account))
        run_entry_with_errors(lambda:invoke_entry(args.mode,profile))
        print('SHIPPED_ENTRY_OK '+args.mode+' synthetic-only offline')
    return 0


if __name__=='__main__':raise SystemExit(main())
