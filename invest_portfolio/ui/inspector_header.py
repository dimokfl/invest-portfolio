"""One-line account ledger heading, painted without embedded child widgets."""
from PyQt6.QtWidgets import QStyledItemDelegate
from PyQt6.QtGui import QColor,QFontMetrics
from PyQt6.QtCore import Qt,QRect
from ui.monitoring_theme import PALETTES
from ui.horizon import is_family

class AccountHeaderDelegate(QStyledItemDelegate):
    def __init__(self,owner):super().__init__(owner.trades);self.owner=owner
    def paint(self,painter,option,index):
        data=index.data(Qt.ItemDataRole.UserRole+2)
        if index.column()!=0 or not isinstance(data,dict):return super().paint(painter,option,index)
        colors=PALETTES[self.owner._theme];painter.save();r=option.rect
        painter.fillRect(r,QColor(colors['alternate'] if data['closed'] else colors['header']))
        font=option.font
        if is_family(self.owner._theme):font.setPixelSize(max(14,font.pixelSize()-2))
        painter.setFont(font);fm=QFontMetrics(font);pad=8
        qty=data.get('quantity','');qw=fm.horizontalAdvance(qty)+16
        badge=QRect(r.right()-qw-pad,r.top()+5,qw,max(20,r.height()-10))
        tone=colors['muted'] if data['closed'] else colors['accent']
        painter.setPen(QColor(tone));painter.drawRect(badge);painter.drawText(badge,Qt.AlignmentFlag.AlignCenter,qty)
        value=data.get('result');result=data.get('result_text','—')+' ₽'
        tail=' · Результат: '+result;tw=fm.horizontalAdvance(tail)
        name_width=max(28,badge.left()-r.left()-pad*3-tw)
        name=fm.elidedText(data.get('name',''),Qt.TextElideMode.ElideRight,name_width)
        prefix='− ' if data.get('expanded') else '+ '
        name=fm.elidedText(prefix+data.get('name',''),Qt.TextElideMode.ElideRight,name_width)
        left=QRect(r.left()+pad,r.top(),name_width,r.height())
        painter.drawText(left,Qt.AlignmentFlag.AlignLeft|Qt.AlignmentFlag.AlignVCenter,name)
        x=left.left()+fm.horizontalAdvance(name)
        label=' · Результат: ';lw=fm.horizontalAdvance(label)
        painter.setPen(QColor(colors['muted']));painter.drawText(QRect(x,r.top(),lw,r.height()),Qt.AlignmentFlag.AlignVCenter,label)
        painter.setPen(QColor(colors['positive'] if value is not None and value>0 else colors['negative'] if value is not None and value<0 else colors['text']))
        painter.drawText(QRect(x+lw,r.top(),max(1,badge.left()-x-lw-pad),r.height()),Qt.AlignmentFlag.AlignVCenter,result)
        painter.restore()
