"""Offscreen visual baseline; originals are never selected by this tool."""
import argparse
import os
from pathlib import Path
import sys

def main(argv=None):
    parser=argparse.ArgumentParser()
    parser.add_argument("--code-root",type=Path,required=True)
    parser.add_argument("--data-dir",type=Path,required=True)
    parser.add_argument("--demo",action="store_true")
    parser.add_argument("--screenshot",type=Path)
    args=parser.parse_args(argv)
    code_root=args.code_root.resolve()
    sys.path.insert(0,str(code_root))
    os.environ["QT_QPA_PLATFORM"]="offscreen"
    from runtime.config import RuntimeConfig
    from runtime.bootstrap import build_context, initialize_context
    context=initialize_context(build_context(RuntimeConfig(args.data_dir,offline=True)))
    if args.demo:
        with context.db.connect() as conn:
            account_id=conn.execute("SELECT id FROM accounts ORDER BY id LIMIT 1").fetchone()[0]
            stock=conn.execute("INSERT INTO stocks(ticker,account,name,current_price) VALUES('DEMO','ОСН','Демонстрационная компания',100)").lastrowid
            conn.execute("INSERT INTO stock_operations(stock_id,account_id,operation_date,price,quantity,commission,total_amount) VALUES(?,?,'2026-09-01',80,10,1,801)",(stock,account_id))
            bond=conn.execute("INSERT INTO bonds(ticker,account,name,nominal_rub,coupon_rub,coupon_frequency,current_price_rub,currency_type) VALUES('DEMO_BOND','ОСН','Демонстрационная облигация',1000,30,4,995,'RUB')").lastrowid
            conn.execute("INSERT INTO bond_operations(bond_id,account_id,operation_date,price,quantity,commission,total_amount) VALUES(?,?,'2026-09-01',1000,3,3,3003)",(bond,account_id))
            for month in (9,10,11):
                conn.execute("INSERT INTO payments(asset_type,asset_id,payment_date,payment_type,account,issuer_name,amount,tax_rate,amount_after_tax) VALUES('bond',?,?,'Купон','ОСН','Демонстрационная облигация',90,0.13,78.3)",(bond,f"2026-{month:02d}-01"))
    from PyQt6.QtWidgets import QApplication
    from PyQt6.QtGui import QFont, QFontDatabase
    from ui.main_window import MainWindow
    from ui.styles import build_qss
    app=QApplication([sys.argv[0]])
    # Offscreen Qt on Windows does not enumerate installed fonts automatically.
    for font in ('segoeui.ttf', 'segoeuib.ttf', 'seguiemj.ttf'):
        path = Path(os.environ.get('WINDIR', 'C:/Windows'))/'Fonts'/font
        if path.is_file():
            QFontDatabase.addApplicationFont(str(path))
    if not QFontDatabase.families():
        raise RuntimeError('No fonts available for visual baseline')
    app.setStyle("Fusion")
    app.setStyleSheet(build_qss(theme_name=context.settings.get("theme","classic")))
    app.setFont(QFont("Segoe UI",10))
    errors=[]
    previous=sys.excepthook
    sys.excepthook=lambda typ,value,tb: errors.append(typ.__name__)
    try:
        window=MainWindow(context=context)
        window.show()
        app.processEvents()
        for index,page in enumerate(window.pages):
            window.stack.setCurrentIndex(index)
            if hasattr(page,"refresh"):
                page.refresh()
            app.processEvents()
        # Exercise all existing chart/report sections, not only the first one.
        report=window.pages[8]
        for index in range(report.section_combo.count()):
            report.section_combo.setCurrentIndex(index)
            report.refresh()
            app.processEvents()
        window.stack.setCurrentIndex(0)
        app.processEvents()
        if args.screenshot:
            if not args.demo: raise ValueError("Only synthetic screenshots are allowed")
            args.screenshot.parent.mkdir(parents=True,exist_ok=True)
            if not window.grab().save(str(args.screenshot)):
                raise RuntimeError("Screenshot could not be saved")
        pages=len(window.pages)
        window.close()
        app.processEvents()
        if errors:
            raise RuntimeError("Qt callback failures: "+",".join(errors))
        print(f"GUI_SMOKE_OK pages={pages} report_sections={report.section_combo.count()}")
        return 0
    finally:
        sys.excepthook=previous

if __name__ == "__main__":
    raise SystemExit(main())
