from contextlib import closing
import os
from pathlib import Path
import sqlite3
import sys
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from PyQt6.QtWidgets import QApplication
from ui.company_branding import LogoController
from ui.companion_window import CompanionWindow


class IssuerBadgesTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def test_new_issuer_gets_a_saved_generated_icon_without_any_network(self):
        paper = {'name': 'Новый эмитент', 'ticker': 'НОВ', 'kind': 'stock'}
        with TemporaryDirectory() as temp:
            folder = Path(temp)
            for _ in range(2):
                controller = LogoController(folder, fetcher=lambda req: self.fail(req))
                controller.enabled = True
                controller.cache.database = folder / 'logos.sqlite3'
                try:
                    self.assertFalse(controller.icon(paper, 'companion_light').isNull())
                finally:
                    controller.close()
            with closing(sqlite3.connect(folder / 'logos.sqlite3')) as db:
                rows = db.execute("SELECT metadata,image FROM artwork").fetchall()
            self.assertEqual(len(rows), 1)
            self.assertIn('generated-monogram', rows[0][0])
            self.assertTrue(rows[0][1].startswith(b'\x89PNG\r\n\x1a\n'))

    def test_broker_snapshot_primes_each_new_instrument_once(self):
        received = []
        position = {'instrumentUid': 'instrument', 'instrumentType': 'share', 'ticker': 'EXAMPLE'}
        bank = SimpleNamespace(
            position_records=lambda *_: [({}, position), ({}, position)],
            instrument_name=lambda *_: 'Новый эмитент',
            security_reference={'instrument': {'isin': 'RU0000000001'}},
        )
        window = SimpleNamespace(
            logo_service=SimpleNamespace(enabled=True, icon=lambda row, theme: received.append(row)),
            _bank_enabled=lambda: True, isVisible=lambda: True, _bank_data=lambda: bank,
            portfolio=SimpleNamespace(theme=SimpleNamespace(currentData=lambda: 'companion_light')),
        )
        CompanionWindow._preload_company_logos(window)
        self.assertEqual(len(received), 1)
        self.assertEqual(received[0]['isin'], 'RU0000000001')


if __name__ == '__main__':
    unittest.main()
