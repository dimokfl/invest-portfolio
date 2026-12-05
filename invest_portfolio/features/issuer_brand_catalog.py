"""Reviewed issuer branding seeds, not issuer ownership/group inference.

Source issue names: existing instrument reference. Source artwork: exact public
T-Invest CDN objects, fetched and visually reviewed 2026-10-30. New securities
outside this seed use exact public instrument metadata, never name guessing.
"""
VERIFIED_BRANDS={
 'RU000A1014L8':('https://www.wealthim.ru/favicon.ico','ВИМ Ликвидность'),
 # Full current/archive audit: exact issuer and official artwork checked.
 'RU000A102XG9':('https://r-insight.ru/logos/9703024202.png','Сегежа'),
 'RU000A106YF0':('https://vk.company/static/corp_redesign/img/fav_logo.ico','VK'),
 'RU000A0JPP37':('https://static.tildacdn.com/tild6363-6632-4664-b665-376563336561/favicon.ico','Южуралзолото'),
 'RU000A1011U5':('TRURx160.png','Т-Капитал Вечный портфель'),
 'RU000A107597':('TLCBx160.png','Т-Капитал Локальные валютные облигации'),
 # Artwork reuse across classes/redomiciliation; no financial identity changes.
 'RU000A108X38':('US98387E2054x160.png','X5'),
 'RU0009029524':('RU0008926258x160.png','Сургутнефтегаз'),
 'RU000A0JQUZ6':('US7496552057x160.png','Русагро'),
 'RU000A106DL2':('TMONx160.png','Денежный рынок'),
 # INN and share identity: https://www.moex.com/ru/stocks/svcb
 'RU000A0ZZAC4':('https://r-insight.ru/logos/4401116480.png','Совкомбанк'),
 'RU000A0ZZM04':('https://mybroker.storage.bcs.ru/FinInstrumentLogo/RU000A0ZZM04.png','Ренессанс Страхование'),

 # Legacy local code: artwork association only; financial ISIN is not rewritten.
 # Issuer identity: https://www.moex.com/ru/listing/securities-cards.aspx?id=1190
 'SIBN6P3':('RU0009062467x160.png','Газпром нефть'),
 'RU000A10CU55':('RU000A0DQZE3x160.png','АФК Система'),
 'RU000A10BRM5':('RU0009028674x160.png','Акрон'),
 'RU000A10FWZ8':('Aliumx160.png','АЛИУМ'),
 'RU000A10E655':('Gloraxx160.png','Глоракс'),
 'RU000A10CRC4':('RU0007288411x160.png','Норникель'),
 'RU000A10FA64':('RU000A0JQTS3x160.png','ИНАРКТИКА'),
 'RU000A10C9Y2':('RU000A0DKVS5x160.png','НОВАТЭК'),
 'RU000A108L81':('RU000A0J2QG8x160.png','Полюс'),
 'RU000A10FPA5':('RU0009046510x160.png','Северсталь'),
 'RU000A10CU89':('Selectelx160.png','Селектел'),
 'RU000A10C5L7':('RU000A0JPR50x160.png','Селигдар'),
 'RU000A10DTF1':('RU000A0JPR50x160.png','Селигдар'),
 'RU000A10C8T4':('SIBURx160.png','СИБУР'),
 'RU000A10CMR3':('SIBURx160.png','СИБУР'),
 'RU000A109E71':('RU000A0JPRX9x160.png','ТрансКонтейнер'),
}

# Public codes for the same listed instruments. Artwork aliases never bind holdings.
SHARE_LOGO_IDENTITIES = {
    'MAGN': 'RU0009084396',
    'SNGS': 'RU0008926258',
    'SNGSP': 'RU0009029524',
    'RENI': 'RU000A0ZZM04',
}

# Exact base_asset values read from broker contract references, not prefix guesses.
# These bindings describe artwork only; they never change contract identity.
UNDERLYING_BRANDS={
 'Акции ВТБ ао':'RU000A0JP5V6',
 'Акции ГАЗПРОМ ао':'RU0007661625',
 'Акции Сбербанк':'RU0009029540',
}

# Exact-INN artwork fallback, downloaded and visually reviewed 2026-10-30.
# Two blurred/rating-badge candidates were excluded from the reviewed set.
VERIFIED_ISSUER_BRANDS={
 '2352039652':('RU000A10GCR5x160.png', 'Общество с ограниченной ответственностью "ОТЭКО-Портсевис"'),
 '2801123618':('RU000A10AAU6x160.png', 'Министерство финансов Амурской области'),
 '3528000597':('RU0009046510x160.png', 'Северсталь'),
 '5047265516':('RU000A10BQC8x160.png', 'ПУБЛИЧНОЕ АКЦИОНЕРНОЕ ОБЩЕСТВО ХЭНДЕРСОН ФЭШН ГРУПП'),
 '5258031404':('RU000A10FZR8x160.png', 'Общество с ограниченной ответственностью "КапитальноеДорожноеСтроительство-НН"'),
 '5433158068':('RU000A0JXQQ9x160.png', 'Общество с ограниченной ответственностью "АРАГОН"'),
 '5905058800':('RU000A10A794x160.png', 'Общество с ограниченной ответственностью "АвтоМоё Опт"'),
 '6686073603':('RU000A10GDQ5x160.png', 'Акционерное общество "Атлас"'),
 '7703104630':('RU000A0DQZE3x160.png', 'АФК Система'),
 '7714482955':('RU000A10FXT9x160.png', 'Общество с ограниченной ответственностью "ФСК Активы"'),
 '7729790832':('RU000A10B4L1x160.png', 'Общество с ограниченной ответственностью  "ДЕВАР ПЕТРО"'),
 '7735079901':('Aliumx160.png', 'АЛИУМ'),
 '7814534043':('RU000A107F07x160.png', 'Общество с ограниченной ответственностью "Унител"'),
 '9704138298':('RU000A1097T6x160.png', 'Общество с ограниченной ответственностью "Специализированное финансовое общество СБ Секьюритизация"'),
 '9704242179':('RU000A10D5H4x160.png', 'Общество с ограниченной ответственностью "Специализированное финансовое общество Синара Секьюр"'),
 '9707054857':('RU000A10G0Z4x160.png', 'Общество с ограниченной ответственностью "Специализированное финансовое общество Свой Капитал - Финтех"'),
}
