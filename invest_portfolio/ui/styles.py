"""Стили приложения. Несколько тем на выбор."""

# ══════════════════════════ ЦВЕТОВЫЕ СХЕМЫ ══════════════════════════

THEMES = {
    # ─────────── 1. Классический (текущий вид) ───────────
    'classic': {
        'name':        'Классический',
        'primary':     '#2563EB',
        'primary_h':   '#1D4ED8',
        'primary_lt':  '#DBEAFE',
        'success':     '#10B981',
        'success_lt':  '#D1FAE5',
        'danger':      '#EF4444',
        'danger_lt':   '#FEE2E2',
        'warning':     '#F59E0B',
        'bg':          '#F8FAFC',
        'card':        '#FFFFFF',
        'sidebar':     '#0F172A',
        'sidebar_h':   '#1E293B',
        'border':      '#E2E8F0',
        'border_dark': '#94A3B8',
        'text':        '#1E293B',
        'text_muted':  '#64748B',
        'text_inv':    '#F1F5F9',
        'alt_row':     '#FAFBFC',
        'radius':      8,
        'header_bg':   '#F8FAFC',
        'header_txt':  '#64748B',
        'table_bg':    '#FFFFFF',
        'topbar_label': '#64748B',
        'topbar_value': '#1E293B',        
    },

    # ─────────── 2. Модерн ───────────
    'modern': {
        'name':        'Модерн',
        'primary':     '#6366F1',   # индиго
        'primary_h':   '#4F46E5',
        'primary_lt':  '#EEF2FF',
        'success':     '#22C55E',
        'success_lt':  '#DCFCE7',
        'danger':      '#F43F5E',
        'danger_lt':   '#FFE4E6',
        'warning':     '#F59E0B',
        'bg':          '#F5F6FA',
        'card':        '#FFFFFF',
        'sidebar':     '#1E1B4B',   # глубокий индиго
        'sidebar_h':   '#312E81',
        'border':      '#E5E7EB',
        'border_dark': '#9CA3AF',
        'text':        '#111827',
        'text_muted':  '#6B7280',
        'text_inv':    '#F5F3FF',
        'alt_row':     '#FAFAFE',
        'radius':      12,
        'header_bg':   '#EEF2FF',
        'header_txt':  '#4F46E5',
        'table_bg':    '#FFFFFF',
        'topbar_label': '#6B7280',
        'topbar_value': '#111827',        
    },

    # ─────────── 3. Минимализм ───────────
    'minimal': {
        'name':        'Минимализм',
        'primary':     '#111827',   # почти чёрный акцент
        'primary_h':   '#000000',
        'primary_lt':  '#F3F4F6',
        'success':     '#16A34A',
        'success_lt':  '#F0FDF4',
        'danger':      '#DC2626',
        'danger_lt':   '#FEF2F2',
        'warning':     '#CA8A04',
        'bg':          '#FFFFFF',
        'card':        '#FFFFFF',
        'sidebar':     '#FFFFFF',
        'sidebar_h':   '#F9FAFB',
        'border':      '#E5E7EB',
        'border_dark': '#9CA3AF',
        'text':        '#111827',
        'text_muted':  '#6B7280',
        'text_inv':    '#111827',   # на светлом сайдбаре тёмный текст
        'alt_row':     '#FAFAFA',
        'radius':      4,
        'header_bg':   '#FFFFFF',
        'header_txt':  '#374151',
        'table_bg':    '#FFFFFF',
        'topbar_label': '#6B7280',
        'topbar_value': '#111827',
        # Отдельный флаг — убираем жирность/красоту, всё строго
        'minimal_style': True,
    },

    # ─────────── 4. Стильный тёмный ───────────
    'dark': {
        'name':        'Стильно (тёмная)',
        'primary':     '#60A5FA',
        'primary_h':   '#3B82F6',
        'primary_lt':  '#1E3A5F',
        'success':     '#34D399',
        'success_lt':  '#064E3B',
        'danger':      '#F87171',
        'danger_lt':   '#7F1D1D',
        'warning':     '#FBBF24',
        'bg':          '#0F172A',
        'card':        '#1E293B',
        'sidebar':     '#020617',
        'sidebar_h':   '#1E293B',
        'border':      '#334155',
        'border_dark': '#64748B',
        'text':        '#F1F5F9',
        'text_muted':  '#94A3B8',
        'text_inv':    '#F1F5F9',
        'alt_row':     '#1A2538',
        'radius':      8,
        'header_bg':   '#0F172A',
        'header_txt':  '#94A3B8',
        'table_bg':    '#1E293B',
        'topbar_label': '#CBD5E1',   # светлее
        'topbar_value': '#FFFFFF',   # белый — максимальный контраст        
    },
}


def get_theme(name: str) -> dict:
    return THEMES.get(name, THEMES['classic'])


def build_qss(theme_name: str = 'classic',
              header_size=10, value_size=11, info_size=11,
              topbar_size=10, sidebar_size=12, result_size=11,
              button_size=11, family='Segoe UI') -> str:
    """Собирает QSS с учётом выбранной темы и размеров шрифтов."""
    t = get_theme(theme_name)
    r = t['radius']

    return f"""
QWidget {{
    background-color: {t['bg']};
    color: {t['text']};
    font-family: '{family}';
}}
QMainWindow {{ background-color: {t['bg']}; }}

/* ═════ Топбар (верхний блок) ═════ */
#Topbar {{
    background-color: {t['card']};
    border-bottom: 1px solid {t['border']};
}}
#TopbarTitle {{
    color: {t['text_muted']};
    font-size: {sidebar_size}px;
    font-weight: 600;
    letter-spacing: 1px;
    background: transparent;
}}
#TopbarCard {{
    background-color: {t['bg']};
    border: 1px solid {t['border']};
    border-radius: {r}px;
}}
#TopbarHeader {{
    color: {t['text']};
    font-size: {topbar_size + 1}px;
    font-weight: 700;
    background: transparent;
    border: none;
}}
#TopbarLabel {{
    color: {t.get('topbar_label', t['text_muted'])};
    font-size: {topbar_size}px;
    background: transparent;
    border: none;
}}
#TopbarValue {{
    color: {t.get('topbar_value', t['text'])};
    font-size: {topbar_size}px;
    font-weight: 600;
    background: transparent;
    border: none;
}}

/* ═════ Боковое меню ═════ */
#Sidebar {{
    background-color: {t['sidebar']};
    min-width: 220px; max-width: 220px;
}}
#SidebarLogo {{
    color: {t['text_inv']};
    font-size: {sidebar_size + 5}px; font-weight: 700;
    padding: 24px 20px 20px 20px;
}}
#SidebarButton {{
    background: transparent;
    color: {t['text_inv']};
    border: none;
    padding: 12px 20px;
    text-align: left;
    font-size: {sidebar_size}px;
}}
#SidebarButton:hover {{ background-color: {t['sidebar_h']}; }}
#SidebarButton:checked {{
    background-color: {t['primary']};
    color: {'#FFFFFF' if theme_name != 'minimal' else '#FFFFFF'};
    font-weight: 600;
}}

#SidebarSubButton {{
    background: transparent;
    color: {t['text_inv']};
    border: none;
    padding: 10px 20px 10px 42px;
    text-align: left;
    font-size: {sidebar_size - 1}px;
}}
#SidebarSubButton:hover {{ background-color: {t['sidebar_h']}; }}
#SidebarSubButton:checked {{
    background-color: {t['primary']};
    color: #FFFFFF;
    font-weight: 600;
}}

#PageTitle {{
    font-size: {info_size}px;
    font-weight: 700;
    color: {t['text_muted']};
    padding: 0;
    letter-spacing: 1px;
}}

/* ═════ Кнопки ═════ */
QPushButton {{
    background-color: {t['card']};
    color: {t['text']};
    border: 1px solid {t['border']};
    border-radius: {r}px;
    padding: 8px 16px;
    font-weight: 500;
    font-size: {button_size}px;
    min-height: 20px;
}}
QPushButton:hover {{
    background-color: {t['primary_lt']};
    border-color: {t['primary']};
}}
QPushButton#Primary {{
    background-color: {t['primary']};
    color: {'#FFFFFF'};
    border: none;
}}
QPushButton#Primary:hover {{ background-color: {t['primary_h']}; }}

/* ═════ Таблицы ═════ */
QTableWidget, QTableView {{
    background-color: {t['table_bg']};
    color: {t['text']};
    border: 1px solid {t['border']};
    border-radius: {r}px;
    gridline-color: {t['border']};
    selection-background-color: {t['primary_lt']};
    selection-color: {t['text']};
    alternate-background-color: {t['alt_row']};
    font-family: '{family}';
    font-size: {value_size}px;
}}
QTableWidget::item {{ padding: 8px 6px; border: none; }}
QTableWidget QTableCornerButton::section {{
    background-color: {t['header_bg']};
    border: none;
}}

QHeaderView::section {{
    background-color: {t['header_bg']};
    color: {t['header_txt']};
    padding: 10px 6px;
    border: none;
    border-bottom: 2px solid {t['border']};
    font-family: '{family}';
    font-size: {header_size}px;
    font-weight: 700;
    text-align: center;
}}
QHeaderView::section:checked,
QHeaderView::section:selected {{
    background-color: {t['primary_lt']};
    color: {t['primary']};
    border-bottom: 2px solid {t['primary']};
}}

QTabWidget::pane {{ border: none; background: transparent; }}
QTabBar::tab {{
    background: transparent;
    color: {t['text_muted']};
    padding: 10px 20px;
    border: none;
    border-bottom: 2px solid transparent;
    font-weight: 500;
}}
QTabBar::tab:selected {{
    color: {t['primary']};
    border-bottom: 2px solid {t['primary']};
    font-weight: 600;
}}

QLineEdit, QComboBox, QDateEdit, QDoubleSpinBox, QSpinBox {{
    background-color: {t['card']};
    color: {t['text']};
    border: 1px solid {t['border']};
    border-radius: {max(r-2, 2)}px;
    padding: 7px 10px;
    min-height: 20px;
}}
QLineEdit:focus, QComboBox:focus, QDateEdit:focus {{
    border-color: {t['primary']};
}}

QCheckBox {{
    spacing: 8px;
    color: {t['text']};
}}
QCheckBox::indicator {{
    width: 18px; height: 18px;
    border-radius: {max(r-4, 2)}px;
    border: 2px solid {t['border_dark']};
    background: {t['card']};
}}
QCheckBox::indicator:hover {{ border-color: {t['primary']}; }}
QCheckBox::indicator:checked {{
    background-color: {t['primary']};
    border-color: {t['primary']};
}}

QRadioButton {{
    color: {t['text']};
    spacing: 8px;
}}
QRadioButton::indicator {{
    width: 16px; height: 16px;
    border-radius: 8px;
    border: 2px solid {t['border_dark']};
    background: {t['card']};
}}
QRadioButton::indicator:checked {{
    background-color: {t['primary']};
    border-color: {t['primary']};
}}

QGroupBox {{
    border: 1px solid {t['border']};
    border-radius: {r}px;
    margin-top: 12px;
    padding-top: 12px;
    color: {t['text']};
    font-weight: 600;
}}
QGroupBox::title {{
    subcontrol-origin: margin;
    left: 12px;
    padding: 0 6px;
    color: {t['text']};
}}

QScrollArea {{ background: {t['bg']}; border: none; }}

QScrollBar:vertical {{
    background: transparent; width: 10px;
}}
QScrollBar::handle:vertical {{
    background: {t['border_dark']};
    border-radius: 5px; min-height: 30px;
}}
QScrollBar::handle:vertical:hover {{ background: {t['text_muted']}; }}
QScrollBar::add-line, QScrollBar::sub-line {{ height: 0; background: none; }}

QScrollBar:horizontal {{
    background: transparent; height: 10px;
}}
QScrollBar::handle:horizontal {{
    background: {t['border_dark']};
    border-radius: 5px; min-width: 30px;
}}

QMenu {{
    background: {t['card']};
    color: {t['text']};
    border: 1px solid {t['border']};
    border-radius: {r}px;
    padding: 4px;
}}
QMenu::item:selected {{
    background: {t['primary_lt']};
    color: {t['primary']};
    border-radius: {max(r-4,2)}px;
}}

QToolTip {{
    background: {t['sidebar']};
    color: {t['text_inv']};
    border: none;
    padding: 6px 10px;
    border-radius: 6px;
}}
"""


# Совместимость — дефолтный QSS
QSS = build_qss('classic')


# Обратная совместимость для старого кода, где используется COLORS
COLORS = {
    'primary':       THEMES['classic']['primary'],
    'primary_hover': THEMES['classic']['primary_h'],
    'primary_light': THEMES['classic']['primary_lt'],
    'success':       THEMES['classic']['success'],
    'danger':        THEMES['classic']['danger'],
    'bg':            THEMES['classic']['bg'],
    'card':          THEMES['classic']['card'],
    'sidebar':       THEMES['classic']['sidebar'],
    'border':        THEMES['classic']['border'],
    'text':          THEMES['classic']['text'],
    'text_muted':    THEMES['classic']['text_muted'],
    'text_invert':   THEMES['classic']['text_inv'],
}