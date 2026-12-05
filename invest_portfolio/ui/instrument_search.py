"""Side-by-side instrument search and catalogue controls."""
from PyQt6.QtCore import QModelIndex, QPoint, QPointF, QRect, QSignalBlocker, Qt, pyqtSignal
from PyQt6.QtGui import QColor, QPainter, QPalette, QPen, QStandardItem, QStandardItemModel
from PyQt6.QtWidgets import QComboBox, QCompleter, QHBoxLayout, QLineEdit, QSizePolicy, QWidget

from shared.instrument_search import prefix_priority
from ui.dropdown import BelowComboBox


def _caption(name, code):
    return f'{name} · {code}' if code and code.casefold() != name.casefold() else name


class InstrumentCombo(BelowComboBox):
    def __init__(self):
        super().__init__()
        self.setObjectName('InstrumentCombo')
        self.setStyleSheet('QComboBox#InstrumentCombo {padding-right: 29px;} '
                           'QComboBox#InstrumentCombo::drop-down {width: 28px; border: none;} '
                           'QComboBox#InstrumentCombo::down-arrow {image: none;}')

    def arrow_color(self):
        owner = self
        while owner is not None and not owner.property('companionTheme'):
            owner = owner.parentWidget()
        if owner is not None:
            from ui.horizon import TOKENS
            return QColor(TOKENS[owner.property('companionTheme')]['text'])
        return self.palette().color(QPalette.ColorRole.ButtonText)

    def paintEvent(self, event):
        super().paintEvent(event)
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setPen(QPen(self.arrow_color(), 2, cap=Qt.PenCapStyle.RoundCap))
        x, y = self.width() - 15, self.height() / 2
        painter.drawLine(QPointF(x - 5, y - 2), QPointF(x, y + 3))
        painter.drawLine(QPointF(x, y + 3), QPointF(x + 5, y - 2))


class InstrumentSearchFields(QWidget):
    def __init__(self, placeholder):
        super().__init__()
        self._choices = ()
        self.editor = QLineEdit(placeholderText=placeholder, clearButtonEnabled=True)
        self.editor.setAccessibleName('Поиск бумаги')
        self.combo = InstrumentCombo()
        self.combo.setAccessibleName('Список бумаг')
        self.combo.setPlaceholderText('Выберите из списка')
        self.combo.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
        self.combo.setMinimumContentsLength(14)
        for field in (self.editor, self.combo):
            field.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Fixed)
            field.setMinimumWidth(42)
        self.setFocusProxy(self.editor)
        layout = QHBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.addWidget(self.editor, 1)
        layout.addWidget(self.combo, 1)

        self.results = QStandardItemModel(self)
        self.suggestions = QCompleter(self.results, self)
        self.suggestions.setCompletionMode(QCompleter.CompletionMode.UnfilteredPopupCompletion)
        self.suggestions.setMaxVisibleItems(self.combo.maxVisibleItems())
        self.suggestions.setWidget(self.editor)
        self.suggestions.activated[QModelIndex].connect(self._accept_suggestion)
        self.editor.textEdited.connect(self._show_matches)
        self.editor.returnPressed.connect(self._accept_first)


    def _set_catalogue(self, rows, selected):
        rows = tuple(sorted(dict.fromkeys(rows), key=lambda row: row[0].casefold()))
        with QSignalBlocker(self.combo):
            if rows != self._choices:
                self._choices = rows
                self.combo.clear()
                for label, key, _ in rows:
                    self.combo.addItem(label, key)
            self.combo.setCurrentIndex(self.index_for(selected))

    def index_for(self, key):
        return next((index for index, (_, item, _) in enumerate(self._choices) if item == key), -1)

    def _show_matches(self, query):
        popup = self.suggestions.popup()
        if not query.strip():
            popup.hide()
            return
        self.results.clear()
        matches = []
        for row, (_, _, fields) in enumerate(self._choices):
            priority = prefix_priority(query, *fields)
            if priority is not None:
                matches.append((priority, row))
        for _, row in sorted(matches):
            item = QStandardItem(self.combo.itemText(row))
            item.setData(self.combo.itemData(row), Qt.ItemDataRole.UserRole)
            self.results.appendRow(item)
        if not matches:
            popup.hide()
            return
        owner = self
        while owner is not None and not owner.property('companionTheme'):
            owner = owner.parentWidget()
        if owner is not None:
            self.combo._style_companion_popup(popup, owner.property('companionTheme'))
        offset = self.editor.mapFromGlobal(self.combo.mapToGlobal(QPoint()))
        self.suggestions.complete(QRect(offset, self.combo.size()))

    def _accept_suggestion(self, index):
        row = self.index_for(index.data(Qt.ItemDataRole.UserRole))
        if row >= 0:
            self.suggestions.popup().hide()
            self.combo.setCurrentIndex(row)
            self.combo.activated.emit(row)

    def _accept_first(self):
        if self.suggestions.popup().isVisible():
            self._accept_suggestion(self.results.index(0, 0))

class InstrumentSearchEdit(InstrumentSearchFields):
    """Keep the existing live table filter and use the catalogue as another input."""
    textChanged = pyqtSignal(str)

    def __init__(self, placeholder='Начните вводить название или тикер'):
        super().__init__(placeholder)
        self.editor.textChanged.connect(self._query_changed)
        self.combo.activated.connect(self._choose)

    def text(self):
        return self.editor.text()

    def setText(self, text):
        self.editor.setText(text)

    def clear(self):
        self.editor.clear()
        self.suggestions.popup().hide()

    def selectAll(self):
        self.editor.selectAll()

    def selectedText(self):
        return self.editor.selectedText()

    def _query_changed(self, text):
        if text not in (self.combo.currentData() or ()):
            with QSignalBlocker(self.combo):
                self.combo.setCurrentIndex(-1)
        self.textChanged.emit(text)

    def set_choices(self, rows):
        choices = {}
        for name, *codes in rows:
            if name:
                code = codes[0] if codes else None
                aliases = choices.setdefault((name, code), {})
                aliases.update(dict.fromkeys(value for value in codes if value))
        self._set_catalogue(((_caption(name, code), (name, code), (name, *aliases))
                             for (name, code), aliases in choices.items()), self.combo.currentData())

    def _choose(self, row):
        name, code = self.combo.itemData(row)
        repeated = any(key[0] == name and key != (name, code) for _, key, _ in self._choices)
        self.editor.setText(code if code and repeated else name)


class InstrumentPicker(InstrumentSearchFields):
    def __init__(self):
        super().__init__('Название, тикер или ISIN')

    def set_choices(self, choices, selected):
        rows = []
        for key, paper in choices.items():
            name = paper['name']
            code = paper['ticker'] or paper['figi']
            label = (_caption(name, code) if paper.get('named', True)
                     else f'{name} · Название не получено' if code else name)
            rows.append((label, key, (name, code, *paper['aliases'])))
        self._set_catalogue(rows, selected)
