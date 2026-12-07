"""Companion heatmap of the selected class of current broker positions."""
from collections import Counter
from datetime import datetime, timedelta
from html import escape
from sqlite3 import Error as SQLiteError

from PyQt6.QtCore import QObject, QRunnable, QRect, QRectF, QSignalBlocker, QThreadPool, QTimer, Qt, pyqtSignal
from PyQt6.QtGui import QColor, QPainter, QPen
from PyQt6.QtWidgets import QHBoxLayout, QLabel, QVBoxLayout, QWidget

from features.company_logos import saved_base_asset
from features.portfolio.bank_view import CLASSES, MOSCOW_TIME
from features.portfolio.heatmap import current_opening, position_tiles, treemap
from features.portfolio._cash40.tinvest_readonly import BrokerReadError
from ui.account_labels import account_label
from ui.companion_reports import amount, font
from ui.company_branding import issuer_icon
from ui.dropdown import BelowComboBox
from ui.horizon import TOKENS
from ui.instrument_search import InstrumentCombo


PERIODS = {'day': 'За день', 'holding': 'С покупки'}


class MarketReply(QObject):
    loaded = pyqtSignal(object, object, object)


class MarketRequest(QRunnable):
    def __init__(self, broker, key, uids, futures):
        super().__init__()
        self.broker, self.key, self.uids, self.futures = broker, key, uids, futures
        self.reply = MarketReply()

    def run(self):
        changes, quotes = {}, {}
        try:
            if self.futures:
                try:
                    quotes = self.broker.read_heatmap_futures(self.futures)
                except (BrokerReadError, OSError, SQLiteError, ValueError):
                    pass
            for start in range(0, len(self.uids), 12):
                changes.update(self.broker.read_heatmap_comparisons(
                    self.uids[start:start + 12], None, MOSCOW_TIME))
        except (BrokerReadError, OSError, SQLiteError, ValueError, RuntimeError):
            pass
        finally:
            self.reply.loaded.emit(self.key, changes, quotes)


def movement(tile):
    if tile.change is None:
        return '—'
    value = f'{tile.change:+.2f}' if tile.change else '0.00'
    return ('≈ ' if tile.estimated else '') + value.replace('.', ',') + ' %'


class TileCanvas(QWidget):
    selected = pyqtSignal(int)

    def __init__(self, branding=None):
        super().__init__()
        self.tiles = []
        self.boxes = []
        self.active = None
        self.total = 0
        self.theme = 'companion_light'
        self.branding = branding
        self.asset_kind = None
        self.base_assets = {}
        if branding is not None:
            branding.changed.connect(self._logo_changed)
        self.period = 'day'
        self.setMinimumHeight(360)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setMouseTracking(True)
        self.setAccessibleName('Карта текущих позиций. Стрелки выбирают бумагу.')

    def _logo_changed(self, _key):
        if self.isVisible():
            self.update()

    def set_tiles(self, tiles):
        current = self.tiles[self.active] if self.active is not None else None
        self.tiles = tiles
        self.total = sum(tile.value for tile in tiles)
        self.active = next((i for i, t in enumerate(tiles) if current and
                            (t.name, t.ticker) == (current.name, current.ticker)), None)
        self.update()

    def describe(self, index):
        tile = self.tiles[index]
        label = tile.name + (f' · {tile.ticker}' if tile.ticker and tile.ticker != tile.name else '')
        native = f' · {amount(tile.native[1], tile.native[0])}' if tile.native else ''
        return f'{label}\n{amount(tile.value)}{native}\n{PERIODS[self.period]} · {movement(tile)}\n{self.share(tile)}'

    def share(self, tile):
        return f'{tile.value / self.total * 100:.2f}'.replace('.', ',') + ' %'

    def paintEvent(self, event):
        p = QPainter(self)
        palette = TOKENS[self.theme]
        p.fillRect(self.rect(), QColor(palette['inspector']))
        area = QRectF(self.rect()).adjusted(1, 1, -1, -1)
        self.boxes = [QRectF(*box).translated(area.topLeft()) for box in
                      treemap([tile.value for tile in self.tiles], area.width(), area.height())]
        if not self.boxes:
            p.setPen(QColor(palette['muted']))
            p.drawText(area, Qt.AlignmentFlag.AlignCenter, 'Нет позиций с рублёвой оценкой')
            return
        for index, (tile, bounds) in enumerate(zip(self.tiles, self.boxes)):
            change = tile.change
            color = '#4C5864' if change is None else '#3A392F' if not change else '#276749' if change > 0 else '#9C3037'
            p.fillRect(bounds, QColor(color))
            if bounds.width() < 2 or bounds.height() < 2:
                continue
            selected = index == self.active
            p.setPen(QPen(QColor('#FFFFFF' if selected else palette['inspector']), 2 if selected else 1))
            p.drawRect(bounds.adjusted(0.5, 0.5, -0.5, -0.5))
            if bounds.width() < 44 or bounds.height() < 22:
                continue
            p.save()
            p.setClipRect(bounds)
            text = bounds.adjusted(7, 3, -7, -3)
            p.setPen(QColor('#FFFFFF'))
            self._paint_labels(p, tile, text)
            p.restore()

    def _paint_labels(self, painter, tile, box):
        roomy = box.width() >= 150 and box.height() >= 76
        line_height = 20 if roomy else 16
        number_size = 14 if roomy else 12
        rows = (tile.name, amount(tile.value), movement(tile))
        share = self.share(tile)
        font(painter, number_size)
        share_width = painter.fontMetrics().horizontalAdvance(share)
        share_top = box.bottom() - line_height
        show_share = box.height() >= 2 * line_height and share_width <= box.width()
        align = Qt.AlignmentFlag.AlignVCenter
        for index, value in enumerate(rows):
            top = box.top() + index * line_height
            if index and top + line_height > box.bottom():
                break
            width = box.width()
            if show_share and top + line_height > share_top:
                width -= share_width + 6
            if width <= 0:
                continue
            left = box.left()
            if index == 0 and self.asset_kind and width >= 60 and box.height() >= line_height:
                artwork = issuer_icon(self.branding, {
                    'name': tile.name, 'ticker': tile.ticker, 'kind': self.asset_kind,
                    'base_asset': self.base_assets.get(tile.instrument),
                }, self.theme)
                size = line_height - 2
                artwork.paint(painter, QRect(int(left), int(top) + 1, size, size))
                left += size + 4
                width -= size + 4
            name_size = 16 if roomy else 14 if box.width() >= 100 else 12
            font(painter, number_size if index else name_size, not index)
            if index == 2 and tile.change:
                painter.setPen(QColor('#C6F8D1' if tile.change > 0 else '#FFE0E0'))
            line = painter.fontMetrics().elidedText(value, Qt.TextElideMode.ElideRight, int(width))
            painter.drawText(QRectF(left, top, width, line_height), align | Qt.AlignmentFlag.AlignLeft, line)
        if show_share:
            font(painter, number_size)
            painter.setPen(QColor('#FFFFFF'))
            painter.drawText(QRectF(box.left(), share_top, box.width(), line_height),
                             align | Qt.AlignmentFlag.AlignRight, share)

    def mouseMoveEvent(self, event):
        index = next((i for i, box in enumerate(self.boxes) if box.contains(event.position())), None)
        self.setToolTip(self.describe(index) if index is not None else '')

    def mouseReleaseEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton:
            index = next((i for i, box in enumerate(self.boxes) if box.contains(event.position())), None)
            if index is not None:
                self.select(index)

    def keyPressEvent(self, event):
        keys = (Qt.Key.Key_Left, Qt.Key.Key_Up, Qt.Key.Key_Right, Qt.Key.Key_Down)
        if not self.tiles or event.key() not in keys:
            super().keyPressEvent(event)
            return
        step = -1 if event.key() in keys[:2] else 1
        self.select(0 if self.active is None else (self.active + step) % len(self.tiles))

    def select(self, index):
        self.active = index
        self.selected.emit(index)
        self.update()


class PortfolioHeatmap(QWidget):
    def __init__(self, branding=None):
        super().__init__()
        self.dataset = None
        self.groups = ()
        self.fx_book = None
        self.fx_history = None
        self.market_reader = None
        self.live_prices = {}
        self.fresh_futures = {}
        self.market_cache = {}
        self.market_task = None
        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        filters = QHBoxLayout()
        self.account, self.kind, self.period = BelowComboBox(), BelowComboBox(), BelowComboBox()
        self.account.setAccessibleName('Счёт тепловой карты')
        self.kind.setAccessibleName('Класс активов тепловой карты')
        for key, (caption, _) in CLASSES.items():
            self.kind.addItem(caption, key)
        self.kind.setCurrentIndex(self.kind.findData('share'))
        self.period.setAccessibleName('Период изменения тепловой карты')
        for key, label in PERIODS.items():
            self.period.addItem(label, key)
        for field in (self.account, self.kind, self.period):
            filters.addWidget(field, 1)
            field.currentIndexChanged.connect(self.refresh)
        root.addLayout(filters)
        self.basis = QLabel()
        self.basis.setWordWrap(True)
        self.basis.setObjectName('CpHoldingMuted')
        caption = QHBoxLayout()
        caption.addWidget(self.basis, 2)
        self.position_picker = InstrumentCombo()
        self.position_picker.setAccessibleName('Позиция на тепловой карте')
        self.position_picker.setMinimumContentsLength(16)
        self.position_picker.setSizeAdjustPolicy(BelowComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
        self.position_picker.currentIndexChanged.connect(self._select_position)
        caption.addWidget(self.position_picker, 1)
        root.addLayout(caption)
        self.chart = TileCanvas(branding)
        self.chart.selected.connect(self.show_tile)
        root.addWidget(self.chart, 1)
        self.detail = QLabel()
        self.detail.setTextFormat(Qt.TextFormat.RichText)
        self.detail.setWordWrap(True)
        self.detail.setMinimumHeight(48)
        root.addWidget(self.detail)
        self.set_positions([])
        self.coverage = QLabel()
        self.coverage.setTextFormat(Qt.TextFormat.PlainText)
        self.coverage.setWordWrap(True)
        self.coverage.setObjectName('CpHoldingMuted')
        root.addWidget(self.coverage)
        self.poll = QTimer(self)
        self.poll.setInterval(5 * 60_000)
        self.poll.timeout.connect(self.refresh)

    def showEvent(self, event):
        super().showEvent(event)
        self.poll.start()
        QTimer.singleShot(0, self.refresh)

    def hideEvent(self, event):
        self.poll.stop()
        super().hideEvent(event)

    def set_theme(self, theme):
        self.chart.theme = theme
        self.chart.update()
        if self.chart.active is not None:
            self.show_tile(self.chart.active)

    def set_source(self, dataset, groups, fx_book):
        self.dataset, self.groups, self.fx_book = dataset, groups, fx_book
        selection = self.account.currentData()
        blocked = self.account.blockSignals(True)
        self.account.clear()
        self.account.addItem('Все счета', None)
        for entry in dataset.accounts if dataset else ():
            self.account.addItem(account_label(entry['name']), entry['id'])
        self.account.setCurrentIndex(max(0, self.account.findData(selection)))
        self.account.blockSignals(blocked)
        self.refresh()

    def set_positions(self, tiles):
        self.chart.set_tiles(tiles)
        names = [f'{tile.name} · {tile.ticker}' if tile.ticker and tile.ticker != tile.name else tile.name
                 for tile in tiles]
        with QSignalBlocker(self.position_picker):
            existing = [self.position_picker.itemText(i) for i in range(1, self.position_picker.count())]
            if names != existing or not self.position_picker.count():
                self.position_picker.clear()
                self.position_picker.addItem('Выберите позицию')
                self.position_picker.addItems(names)
            self.position_picker.setEnabled(bool(names))
            self.position_picker.setCurrentIndex(0 if self.chart.active is None else self.chart.active + 1)
        if self.chart.active is None:
            self.detail.clear()
            self.detail.setAccessibleName('')
            self.chart.setAccessibleDescription('')
        else:
            self.show_tile(self.chart.active)

    def _select_position(self, index):
        if index > 0:
            self.chart.select(index - 1)
        elif self.chart.active is not None:
            self.chart.active = None
            self.chart.update()
            self.detail.clear()
            self.detail.setAccessibleName('')
            self.chart.setAccessibleDescription('')

    def refresh(self, *_):
        kind, account = self.kind.currentData(), self.account.currentData()
        period = self.period.currentData()
        now = datetime.now(MOSCOW_TIME)
        today = now.date()
        key = (int(now.timestamp()) // 300, account, kind, period)
        tiles, excluded = (position_tiles(self.dataset, account, kind, self.groups, self.fx_book,
                            period=period, comparisons=self.market_cache.get(key),
                            fresh_futures=self.fresh_futures, prior_rates=self.prior_rates(kind, period, today),
                            live_prices=self.live_prices)
                           if self.dataset else ([], []))
        self.chart.period = period
        self.chart.asset_kind = {'share': 'stock', 'bond': 'bond', 'etf': 'fund',
                                 'option': 'option', 'futures': 'future'}.get(kind)
        self.chart.base_assets = ({tile.instrument: saved_base_asset(self.dataset, tile.instrument[0])
                                   for tile in tiles if tile.instrument}
                                  if self.chart.asset_kind in ('future', 'option') else {})
        self.set_positions(tiles)
        valuation = {'futures': 'Экспозиция', 'option': 'Оценка премии'}.get(kind, 'Рыночная стоимость')
        text = f'{valuation} · {len(tiles)} поз. · {amount(self.chart.total)} · {PERIODS[period]}'
        self.basis.setToolTip('Серый — цена для сравнения недоступна. '
                              'За день — последняя сделка и предыдущее закрытие. '
                              'С покупки — сравнение со средней ценой текущей позиции.')
        if kind == 'currency' and self.dataset:
            cash = [amount(sum(value for _, value in balances), code)
                    for code, balances in self.dataset.currency_balances(account)
                    if all(value is not None for _, value in balances) and any(value for _, value in balances)]
            if cash:
                text += ' · ' + ' / '.join(cash)
        self.basis.setText(text)
        if not self.dataset:
            self.coverage.setText('Для тепловой карты нужны сохранённые позиции Т-Банка.')
            self.coverage.setToolTip('')
            return
        note = self.dataset.snapshot_label(account)
        if excluded:
            names = Counter(excluded)
            missing = ', '.join(f'{name} × {n}' if n > 1 else name for name, n in names.items())
            note += f'\nБез оценки: {missing}'
            if kind == 'futures':
                note += ' · Для размера плитки нужны цена и стоимость шага.'
        missing_change = sum(tile.change is None for tile in tiles)
        if missing_change:
            note += f' · Без изменения за выбранный период: {missing_change} поз.'
        if self._request_market(key, account, kind, period):
            note += ' · Сверяем котировки с Т‑Банком…'
        self.coverage.setText(note)
        self.coverage.setToolTip('')

    def show_tile(self, index):
        tile = self.chart.tiles[index]
        plain = self.chart.describe(index).splitlines()
        instrument = tile.instrument
        if self.dataset is not None and instrument is not None:
            opening = current_opening(self.dataset, self.account.currentData(), instrument)
            plain.append(f'Открытие текущей позиции · {opening:%d.%m.%Y}' if opening
                         else 'Дата открытия не подтверждена историей выбранных счетов')
        description = '. '.join(plain)
        self.chart.setAccessibleDescription(description)
        self.detail.setAccessibleName(description)
        with QSignalBlocker(self.position_picker):
            self.position_picker.setCurrentIndex(index + 1)
        lines = [escape(line) for line in plain]
        if tile.change:
            color = TOKENS[self.chart.theme]['positive' if tile.change > 0 else 'negative']
            lines[2] = f'<span style="color:{color}">{lines[2]}</span>'
        self.detail.setText('<br>'.join(lines))

    def prior_rates(self, kind, period, today):
        if kind != 'currency' or period == 'holding':
            return {}
        rates = {}
        if self.fx_history:
            limit = (self.fx_book.effective_date if self.fx_book else today) - timedelta(days=1)
            try:
                effective, saved = self.fx_history.on(limit)
                if effective and 0 <= (limit - effective).days <= 7:
                    rates.update(saved)
            except (SQLiteError, OSError, ArithmeticError):
                pass
        return {**rates, 'RUB': 1}

    def _request_market(self, key, account, kind, period):
        if self.market_task is not None:
            return self.market_task.key == key
        if not self.market_reader or not self.isVisible() or kind == 'currency' or key in self.market_cache:
            return False
        positions = self.dataset.position_records(account, kind)
        uids = tuple(dict.fromkeys(row['instrumentUid'] for _, row in positions if row.get('instrumentUid')))
        history = uids if period == 'day' and kind in ('bond', 'futures') else ()
        futures = uids if kind == 'futures' else ()
        if not history and not futures:
            return False
        self.market_task = MarketRequest(self.market_reader, key, history, futures)
        self.market_task.reply.loaded.connect(self._market_loaded)
        QThreadPool.globalInstance().start(self.market_task)
        return True

    def _market_loaded(self, key, changes, quotes):
        self.market_cache = {k: v for k, v in self.market_cache.items() if k[0] == key[0]}
        self.market_cache[key] = changes
        for uid, quote in quotes.items():
            self.fresh_futures[uid] = {**self.fresh_futures.get(uid, {}), **quote}
        self.market_task = None
        if self.isVisible():
            self.refresh()
