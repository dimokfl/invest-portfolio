"""Company identity cell; number/account columns retain their existing delegates."""
from PyQt6.QtWidgets import QStyledItemDelegate,QStyleOptionViewItem,QStyle,QApplication
from PyQt6.QtCore import Qt,QRect
from PyQt6.QtGui import QIcon,QFontMetrics,QColor,QPalette
from ui.horizon import is_family,TOKENS
from ui.companion import is_companion

class RowStateDelegate(QStyledItemDelegate):
    """Whole-row hover and no per-cell focus decoration in Horizon."""
    def __init__(self,owner,table=None):
        self.table=table if table is not None else owner.tree
        super().__init__(self.table);self.owner=owner
    def initStyleOption(self,option,index):
        super().initStyleOption(option,index)
        if not is_family(self.owner._theme):return
        option.state &= ~QStyle.StateFlag.State_HasFocus
        option.state &= ~QStyle.StateFlag.State_MouseOver
        if is_companion(self.owner._theme) and option.state & QStyle.StateFlag.State_Selected:
            color = QColor(TOKENS[self.owner._theme]['selected_text'])
            for role in (QPalette.ColorRole.Text, QPalette.ColorRole.HighlightedText):
                option.palette.setColor(role, color)
        if self.table.row_hovered(index) and not option.state&QStyle.StateFlag.State_Selected:
            option.state |= QStyle.StateFlag.State_MouseOver

    def paint(self, painter, option, index):
        heading = self.table.model().headerData(index.column(), Qt.Orientation.Horizontal)
        if not is_companion(self.owner._theme) or heading != 'Количество' and (heading or '').strip() != '№':
            return super().paint(painter, option, index)
        opt = QStyleOptionViewItem(option)
        self.initStyleOption(opt, index)
        text, opt.text = opt.text, ''
        style = opt.widget.style() if opt.widget else QApplication.style()
        style.drawControl(QStyle.ControlElement.CE_ItemViewItem, opt, painter, opt.widget)
        colors = TOKENS[self.owner._theme]
        selected = bool(opt.state & QStyle.StateFlag.State_Selected)
        painter.save()
        painter.setFont(opt.font)
        painter.setPen(QColor(colors['selected_text' if selected else 'text']))
        area = option.rect.adjusted(4, 0, -4, 0)
        text = QFontMetrics(opt.font).elidedText(text, Qt.TextElideMode.ElideRight, area.width())
        painter.drawText(area, opt.displayAlignment, text)
        painter.restore()

class SecurityNameDelegate(RowStateDelegate):
    def __init__(self,owner):super().__init__(owner)
    def paint(self,painter,option,index):
        row=index.siblingAtColumn(0).data(Qt.ItemDataRole.UserRole)
        if not is_family(self.owner._theme) or index.column()!=1 or not index.data() or not isinstance(row,dict):return super().paint(painter,option,index)
        opt=QStyleOptionViewItem(option);self.initStyleOption(opt,index);icon=QIcon(opt.icon);name=opt.text.splitlines()[0];opt.text='';opt.icon=QIcon()
        style=option.widget.style() if option.widget else QApplication.style();style.drawControl(QStyle.ControlElement.CE_ItemViewItem,opt,painter,option.widget)
        painter.save();r=option.rect;compact=self.table.property('companionRegister');left=r.left()+(2 if compact else 7);top=r.top();colors=TOKENS[self.owner._theme]
        icon_size = 28 if compact else 32
        if not icon.isNull():
            icon.paint(painter,QRect(left,top+(r.height()-icon_size)//2,icon_size,icon_size))
            left += icon_size + (7 if compact else 10)
        width=max(1,r.right()-left-7);font=option.font;font.setWeight(font.Weight.DemiBold);painter.setFont(font)
        painter.setPen(QColor(colors['selected_text'] if opt.state&QStyle.StateFlag.State_Selected else colors['muted'] if not row.get('open') and row.get('history') else colors['text']))
        text=QFontMetrics(font).elidedText(name,Qt.TextElideMode.ElideRight,width)
        text_top = top + max(0, (r.height() - 36) // 2)
        painter.drawText(QRect(left,text_top,width,21),Qt.AlignmentFlag.AlignLeft|Qt.AlignmentFlag.AlignVCenter,text)
        sub=option.font;sub.setPixelSize(12);painter.setFont(sub);painter.setPen(QColor(colors['data'] if opt.state&QStyle.StateFlag.State_Selected else colors['muted']))
        ticker=str(row.get('ticker') or '');painter.drawText(QRect(left,text_top+21,width,15),Qt.AlignmentFlag.AlignLeft|Qt.AlignmentFlag.AlignVCenter,QFontMetrics(sub).elidedText(ticker,Qt.TextElideMode.ElideRight,width))
        painter.restore()
