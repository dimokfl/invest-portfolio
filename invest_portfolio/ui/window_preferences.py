"""Window preferences use logical pixels and the screen's available area."""
from PyQt6.QtWidgets import QWidget,QVBoxLayout,QLabel,QPushButton
from ui.portfolio_page import BelowComboBox

DEFAULT_WINDOW=(1600,900)
def fit_window(width,height):
 target_w,target_h=DEFAULT_WINDOW
 scale=min(1,max(1,width-48)/target_w,max(1,height-64)/target_h)
 return max(1,int(target_w*scale)),max(1,int(target_h*scale))

class WindowPreferences(QWidget):
 def __init__(self,shell,*,embedded=False):
  super().__init__(shell);root=QVBoxLayout(self);root.setContentsMargins(26,22,26,22);root.setSpacing(16)
  if embedded:root.setContentsMargins(0,12,0,0)
  else:
   title=QLabel('Настройки окна');title.setObjectName('ScreenTitle');root.addWidget(title)
  text=QLabel('При запуске');root.addWidget(text);self.mode=BelowComboBox()
  for label,value in [('Обычное окно','window'),('Развёрнутое окно','maximized'),('Полноэкранное · без рамки','fullscreen')]:self.mode.addItem(label,value)
  self.mode.setCurrentIndex(max(0,self.mode.findData(shell.startup_window_mode())));root.addWidget(self.mode)
  width, height = shell.preferred_window_size
  if shell.use_native_initial_geometry:
   help_text=f'Начальный размер — {width} × {height}, если позволяет рабочая область. При закрытии сохраняются выбранный размер, положение и режим окна.'
  else:
   help_text=f'Обычное окно открывается по центру. Целевой размер — {width} × {height}. На меньшем экране окно подстраивается под рабочую область и масштаб Windows.'
  note=QLabel(help_text);note.setWordWrap(True);root.addWidget(note)
  self.apply_button=QPushButton('Применить');self.apply_button.clicked.connect(lambda:shell.apply_window_mode(self.mode.currentData(),persist=True));root.addWidget(self.apply_button)
  if shell.context.config.read_only and shell.window_mode_store is None:
   info=QLabel('Просмотр копии: выбор действует в этом запуске, основной профиль не изменяется.');info.setWordWrap(True);root.addWidget(info)
  root.addStretch()
