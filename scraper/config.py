"""
Configuración del scraper de EventosMadrid.

Todo lo "de negocio" (fuentes, zonas, venues, categorías) vive aquí para que
`scraper.py` quede sólo con la lógica.

IMPORTANTE: los nombres de zona deben coincidir EXACTAMENTE con los que usa el
frontend (`js/modules/constants.js` → ZONAS_COORDS y `<select id="filtro-zona">`).
Si no coinciden, el filtro por zona deja eventos fuera silenciosamente.
"""

# ──────────────────────────────────────────────────────────────
# FUENTES
# ──────────────────────────────────────────────────────────────
# Agenda oficial del Ayuntamiento de Madrid (JSON-LD, sin scraping HTML).
ESMADRID_URL = (
    'https://datos.madrid.es/egob/catalogo/'
    '206974-0-agenda-eventos-culturales-100.json'
)

TICKETMASTER_URL = 'https://app.ticketmaster.com/discovery/v2/events.json'
TICKETMASTER_MAX_PAGES = 5

# Cabeceras: identificamos el proyecto y su repo real.
HEADERS = {
    'User-Agent': 'EventosMadrid/2.0 (+https://github.com/diegosb72/eventos-madrid)',
    'Accept': 'application/json, text/plain, */*',
    'Accept-Language': 'es-ES,es;q=0.9,en;q=0.5',
}

# Cabeceras "de navegador" para las agendas municipales (algunos WAF
# rechazan user-agents que no parecen un navegador)
HTML_HEADERS = {
    'User-Agent': ('Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 '
                   '(KHTML, like Gecko) Chrome/120.0 Safari/537.36'),
    'Accept': 'text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8',
    'Accept-Language': 'es-ES,es;q=0.9',
}

# Rate limiting
REQUEST_TIMEOUT = 20
DELAY_BETWEEN_REQUESTS = 0.5
MAX_RETRIES = 3

# Agendas municipales: muchas fichas de detalle, así que vamos más rápido
# (pero con concurrencia limitada, ver scraper.HTML_WORKERS).
HTML_DELAY = 0.15
HTML_WORKERS = 3

# ──────────────────────────────────────────────────────────────
# GEOCODIFICACIÓN
# ──────────────────────────────────────────────────────────────
GEOCODING_ENABLED = True     # Nominatim sólo como último recurso
GEOCODING_DELAY = 1.1        # política de uso de Nominatim: 1 req/s
GEOCODE_CACHE_PATH = 'geocode_cache.json'   # se versiona en el repo
VENUE_CACHE_PATH = 'venue_cache.json'       # lugares leídos de fichas de detalle

# ──────────────────────────────────────────────────────────────
# RUTAS / SALIDAS
# ──────────────────────────────────────────────────────────────
EVENTOS_JSON_PATH = '../data/eventos.json'
STATS_JSON_PATH = '../data/stats.json'

# Salvaguardas: si una ejecución produce menos eventos que esto, NO se
# sobrescribe el JSON bueno (mejor datos viejos que una web vacía).
MIN_EVENTOS_PARA_GUARDAR = 80
# Un evento con fecha de fin anterior a hoy no se guarda.
# Horizonte máximo razonable (evita fechas corruptas tipo 2099).
MAX_ANIOS_FUTURO = 3

# ──────────────────────────────────────────────────────────────
# CATEGORIZACIÓN
# ──────────────────────────────────────────────────────────────
# Mapa directo desde el `@type` oficial del feed de datos.madrid.es.
# Es más fiable que buscar palabras clave en el título.
ACTIVIDAD_MAP = {
    'musica': 'concierto',
    'corogospel': 'concierto',
    'festivalesmusicales': 'concierto',
    'danza': 'cultural',
    'teatroperformance': 'cultural',
    'teatro': 'cultural',
    'exposiciones': 'cultural',
    'cineactividadesaudiovisuales': 'cultural',
    'conferenciascoloquios': 'cultural',
    'cursostalleres': 'cultural',
    'literatura': 'cultural',
    'visitasguiadas': 'cultural',
    'actividadescallearteurbano': 'cultural',
    'cuentacuentostiteresmarionetas': 'infantil',
    'actividadesinfantiles': 'infantil',
    'fiestasnavidadesreyes': 'fiesta',
    'fiestas': 'fiesta',
    'tradicionesfiestas': 'fiesta',
    'mercadillos': 'mercado',
    'mercadostradicionales': 'mercado',
    'gastronomia': 'gastronomia',
    'deportes': 'deporte',
    'actividadesdeportivas': 'deporte',
    'programaciondestacadaagendacultura': None,   # categoría "paraguas": usa keywords
}

# Categorización por palabras clave (fallback). ORDEN IMPORTANTE: gana la
# primera que coincida.
KEYWORDS = {
    'deporte': [
        'fútbol', 'futbol', 'partido', 'liga', 'champions', 'uefa',
        'laliga', 'copa del rey', 'rayo vallecano', 'atlético de madrid',
        'atletico de madrid', 'real madrid', 'getafe cf', 'leganés cf',
        'estadio', 'wanda metropolitano', 'bernabéu', 'vallecas',
        'baloncesto', 'basket', 'nba', 'acb', 'euroliga',
        'real madrid basket', 'estudiantes',
        'tenis', 'pádel', 'padel', 'atletismo', 'natación', 'natacion',
        'ciclismo', 'maratón', 'maraton', 'carrera popular',
        'triatlón', 'triatlon', 'rugby', 'balonmano', 'voleibol',
        'boxeo', 'artes marciales', 'judo', 'karate',
        'escalada', 'senderismo', 'running', 'deporte', 'deportivo',
        'campeonato', 'torneo', 'competición', 'competicion',
        'semifinal', 'final copa', 'supercopa',
        'palacio de los deportes', 'polideportivo', 'piscina municipal',
        'pista de atletismo', 'campo de fútbol', 'pabellón'
    ],
    'infantil': [
        'infantil', 'niños', 'ninos', 'familia', 'familiar',
        'bebés', 'bebes', 'títeres', 'titeres', 'cuentacuentos',
        'cuento', 'teatro infantil', 'show infantil',
        'taller infantil', 'taller para niños', 'actividad infantil',
        'animación infantil', 'payaso', 'magia infantil',
        'circo infantil', 'marionetas', 'juegos infantiles',
        'ludoteca', 'parque infantil', '0-3 años', '3-6 años',
        '6-12 años', 'todas las edades', 'apto para niños'
    ],
    'concierto': [
        'concierto', 'festival', 'música', 'musica', 'show', 'actuación',
        'actuacion', 'directo', 'live', 'banda', 'orquesta', 'recital',
        'dj set', 'dj', 'jazz', 'rock', 'pop', 'flamenco', 'clásica',
        'clasica', 'sinfonía', 'sinfonia', 'electrónica', 'electronica',
        'reggaeton', 'hip hop', 'rap', 'indie', 'metal', 'punk',
        'blues', 'soul', 'r&b', 'folk', 'country', 'gospel',
        'ópera', 'opera', 'zarzuela', 'coral', 'coro',
        'música en vivo', 'musica en vivo', 'open air', 'al aire libre'
    ],
    'fiesta': [
        'fiesta', 'verbena', 'celebración', 'celebracion', 'romería',
        'romeria', 'carnaval', 'feria', 'san isidro', 'orgullo',
        'nochevieja', 'festividad', 'patron', 'patrona',
        'fiestas populares', 'fiestas de', 'fiestas del',
        'procesión', 'procesion', 'cabalgata', 'desfile',
        'halloween', 'navidad', 'reyes', 'nochebuena',
        'año nuevo', 'semana santa', 'corpus', 'verbenas'
    ],
    'mercado': [
        'mercado', 'mercadillo', 'rastro', 'artesanía', 'artesania',
        'flea market', 'vintage', 'segunda mano', 'coleccionismo',
        'feria artesanal', 'feria de', 'feria del libro',
        'mercado navideño', 'mercado medieval', 'bazar',
        'feria de muestras', 'exposición comercial', 'feria gastronómica'
    ],
    'gastronomia': [
        'gastro', 'comida', 'tapas', 'restaurante', 'cocina',
        'gastronóm', 'gastronomia', 'gastronomía', 'maridaje',
        'cata', 'vino', 'cerveza', 'food', 'degustación', 'degustacion',
        'enología', 'enologia', 'vermut', 'vermú', 'brunch',
        'street food', 'food truck', 'ruta gastronómica',
        'ruta de la tapa', 'concurso de cocina', 'showcooking',
        'chef', 'michelin', 'bar de tapas', 'taberna'
    ],
    'cultural': [
        'museo', 'exposición', 'exposicion', 'teatro', 'obra', 'arte',
        'cultura', 'danza', 'ballet', 'cine', 'literatura',
        'conferencia', 'taller', 'visita', 'tour', 'magia',
        'circo', 'monólogo', 'monologo', 'humor', 'comedia',
        'fotografía', 'fotografia', 'escultura', 'pintura',
        'lectura', 'poesía', 'poesia', 'performance', 'instalación',
        'instalacion', 'videoarte', 'arquitectura', 'diseño',
        'moda', 'cómic', 'comic', 'manga', 'animación', 'animacion',
        'documental', 'cortometraje', 'largometraje', 'estreno',
        'presentación', 'presentacion', 'charla', 'debate',
        'mesa redonda', 'coloquio', 'seminario', 'congreso',
        'workshop', 'masterclass', 'visita guiada', 'ruta cultural',
        'patrimonio', 'historia', 'arqueología', 'arqueologia'
    ],
}

# ──────────────────────────────────────────────────────────────
# DISTRITOS OFICIALES → NOMBRE DE ZONA DEL FRONTEND
# ──────────────────────────────────────────────────────────────
# El feed trae `address.district.@id` terminado en el distrito.
# Esto es 100% fiable y evita geocodificar 900 eventos.
DISTRITO_MAP = {
    'centro': 'Centro',
    'arganzuela': 'Arganzuela',
    'retiro': 'Retiro',
    'salamanca': 'Salamanca',
    'chamartin': 'Chamartín',
    'tetuan': 'Tetuán',
    'chamberi': 'Chamberí',
    'fuencarral-elpardo': 'Fuencarral',
    'fuencarral': 'Fuencarral',
    'moncloa-aravaca': 'Moncloa',
    'moncloa': 'Moncloa',
    'latina': 'Latina',
    'carabanchel': 'Carabanchel',
    'usera': 'Usera',
    'puentedevallecas': 'Puente de Vallecas',
    'moratalaz': 'Moratalaz',
    'ciudadlineal': 'Ciudad Lineal',
    'hortaleza': 'Hortaleza',
    'villaverde': 'Villaverde',
    'villadevallecas': 'Villa de Vallecas',
    'vicalvaro': 'Vicálvaro',
    'sanblas-canillejas': 'San Blas',
    'sanblas': 'San Blas',
    'barajas': 'Barajas',
}

# ──────────────────────────────────────────────────────────────
# ZONAS — centro y radio (km). Deben existir en el frontend.
# ──────────────────────────────────────────────────────────────
ZONAS = {
    # ── Madrid capital (21 distritos) ───────────────────────
    'Centro':               {'lat': 40.4168, 'lng': -3.7038, 'radio': 2.5},
    'Arganzuela':           {'lat': 40.3964, 'lng': -3.7006, 'radio': 2.5},
    'Retiro':               {'lat': 40.4083, 'lng': -3.6822, 'radio': 2.5},
    'Salamanca':            {'lat': 40.4286, 'lng': -3.6824, 'radio': 2.5},
    'Chamartín':            {'lat': 40.4594, 'lng': -3.6775, 'radio': 2.5},
    'Tetuán':               {'lat': 40.4594, 'lng': -3.7031, 'radio': 2.5},
    'Chamberí':             {'lat': 40.4394, 'lng': -3.7023, 'radio': 2.5},
    'Fuencarral':           {'lat': 40.4939, 'lng': -3.7031, 'radio': 4.0},
    'Moncloa':              {'lat': 40.4350, 'lng': -3.7196, 'radio': 3.0},
    'Latina':               {'lat': 40.4061, 'lng': -3.7364, 'radio': 3.0},
    'Carabanchel':          {'lat': 40.3828, 'lng': -3.7364, 'radio': 3.5},
    'Usera':                {'lat': 40.3897, 'lng': -3.7108, 'radio': 2.5},
    'Puente de Vallecas':   {'lat': 40.3894, 'lng': -3.6614, 'radio': 3.0},
    'Moratalaz':            {'lat': 40.4061, 'lng': -3.6461, 'radio': 2.5},
    'Ciudad Lineal':        {'lat': 40.4394, 'lng': -3.6461, 'radio': 3.0},
    'Hortaleza':            {'lat': 40.4775, 'lng': -3.6281, 'radio': 3.5},
    'Villaverde':           {'lat': 40.3469, 'lng': -3.7108, 'radio': 3.0},
    'Villa de Vallecas':    {'lat': 40.3664, 'lng': -3.6281, 'radio': 3.0},
    'Vicálvaro':            {'lat': 40.4061, 'lng': -3.6061, 'radio': 3.0},
    'San Blas':             {'lat': 40.4264, 'lng': -3.6061, 'radio': 3.0},
    'Barajas':              {'lat': 40.4775, 'lng': -3.5811, 'radio': 3.5},
    # ── Municipios de la Comunidad ─────────────────────────
    'Móstoles':             {'lat': 40.3224, 'lng': -3.8652, 'radio': 5.0},
    'Alcorcón':             {'lat': 40.3494, 'lng': -3.8244, 'radio': 5.0},
    'Leganés':              {'lat': 40.3281, 'lng': -3.7638, 'radio': 5.0},
    'Getafe':               {'lat': 40.3058, 'lng': -3.7326, 'radio': 5.0},
    'Fuenlabrada':          {'lat': 40.2842, 'lng': -3.7946, 'radio': 5.0},
    'Alcalá de Henares':    {'lat': 40.4818, 'lng': -3.3641, 'radio': 6.0},
    'Torrejón de Ardoz':    {'lat': 40.4599, 'lng': -3.4794, 'radio': 5.0},
    'Parla':                {'lat': 40.2390, 'lng': -3.7754, 'radio': 5.0},
    'Pozuelo':              {'lat': 40.4350, 'lng': -3.8138, 'radio': 5.0},
    'Las Rozas':            {'lat': 40.4930, 'lng': -3.8740, 'radio': 5.0},
    'Majadahonda':          {'lat': 40.4728, 'lng': -3.8726, 'radio': 4.0},
    'Collado Villalba':     {'lat': 40.6346, 'lng': -4.0076, 'radio': 5.0},
    'Coslada':              {'lat': 40.4233, 'lng': -3.5645, 'radio': 4.0},
    'San Sebastián de los Reyes': {'lat': 40.5487, 'lng': -3.6271, 'radio': 5.0},
    'Arganda del Rey':      {'lat': 40.3008, 'lng': -3.4394, 'radio': 5.0},
    'Rivas Vaciamadrid':    {'lat': 40.3561, 'lng': -3.5234, 'radio': 5.0},
    'Valdemoro':            {'lat': 40.1908, 'lng': -3.6742, 'radio': 5.0},
    'Aranjuez':             {'lat': 40.0319, 'lng': -3.6010, 'radio': 5.0},
    'Torrelodones':         {'lat': 40.5756, 'lng': -3.9287, 'radio': 4.0},
    'Boadilla del Monte':   {'lat': 40.4067, 'lng': -3.8760, 'radio': 4.0},
    'Tres Cantos':          {'lat': 40.5927, 'lng': -3.7090, 'radio': 4.0},
    'Alcobendas':           {'lat': 40.5469, 'lng': -3.6398, 'radio': 4.0},
}

# ──────────────────────────────────────────────────────────────
# MUNICIPIOS (búsqueda por texto en el campo lugar)
# ──────────────────────────────────────────────────────────────
MUNICIPIOS = {
    'madrid': {'lat': 40.4168, 'lng': -3.7038},
    'móstoles': {'lat': 40.3224, 'lng': -3.8652},
    'mostoles': {'lat': 40.3224, 'lng': -3.8652},
    'alcorcón': {'lat': 40.3494, 'lng': -3.8244},
    'alcorcon': {'lat': 40.3494, 'lng': -3.8244},
    'leganés': {'lat': 40.3281, 'lng': -3.7638},
    'leganes': {'lat': 40.3281, 'lng': -3.7638},
    'getafe': {'lat': 40.3058, 'lng': -3.7326},
    'fuenlabrada': {'lat': 40.2842, 'lng': -3.7946},
    'alcalá de henares': {'lat': 40.4818, 'lng': -3.3641},
    'alcala de henares': {'lat': 40.4818, 'lng': -3.3641},
    'torrejón de ardoz': {'lat': 40.4599, 'lng': -3.4794},
    'torrejon de ardoz': {'lat': 40.4599, 'lng': -3.4794},
    'parla': {'lat': 40.2390, 'lng': -3.7754},
    'pozuelo de alarcón': {'lat': 40.4350, 'lng': -3.8138},
    'pozuelo de alarcon': {'lat': 40.4350, 'lng': -3.8138},
    'pozuelo': {'lat': 40.4350, 'lng': -3.8138},
    'las rozas': {'lat': 40.4930, 'lng': -3.8740},
    'majadahonda': {'lat': 40.4728, 'lng': -3.8726},
    'collado villalba': {'lat': 40.6346, 'lng': -4.0076},
    'coslada': {'lat': 40.4233, 'lng': -3.5645},
    'san sebastián de los reyes': {'lat': 40.5487, 'lng': -3.6271},
    'san sebastian de los reyes': {'lat': 40.5487, 'lng': -3.6271},
    'arganda del rey': {'lat': 40.3008, 'lng': -3.4394},
    'rivas vaciamadrid': {'lat': 40.3561, 'lng': -3.5234},
    'rivas-vaciamadrid': {'lat': 40.3561, 'lng': -3.5234},
    'valdemoro': {'lat': 40.1908, 'lng': -3.6742},
    'aranjuez': {'lat': 40.0319, 'lng': -3.6010},
    'torrelodones': {'lat': 40.5756, 'lng': -3.9287},
    'boadilla del monte': {'lat': 40.4067, 'lng': -3.8760},
    'villalba': {'lat': 40.6346, 'lng': -4.0076},
    'tres cantos': {'lat': 40.5927, 'lng': -3.7090},
    'alcobendas': {'lat': 40.5469, 'lng': -3.6398},
    'san fernando de henares': {'lat': 40.4264, 'lng': -3.5311},
}

# ──────────────────────────────────────────────────────────────
# VENUES CONOCIDOS (coordenadas exactas, sin llamadas externas)
# Se comprueba primero "el más largo que coincida" para evitar que
# "retiro" capture "centro cultural retiro".
# ──────────────────────────────────────────────────────────────
KNOWN_VENUES = {
    # ── Música ─────────────────────────────────────────────
    'wizink center': {'lat': 40.4225, 'lng': -3.6703},
    'wizink': {'lat': 40.4225, 'lng': -3.6703},
    'movistar arena': {'lat': 40.4225, 'lng': -3.6703},
    'palacio vistalegre': {'lat': 40.3864, 'lng': -3.7196},
    'la riviera': {'lat': 40.4077, 'lng': -3.7218},
    'sala la riviera': {'lat': 40.4077, 'lng': -3.7218},
    'sala sol': {'lat': 40.4193, 'lng': -3.7019},
    'sala caracol': {'lat': 40.3994, 'lng': -3.7064},
    'sala el sol': {'lat': 40.4193, 'lng': -3.7019},
    'teatro joy eslava': {'lat': 40.4168, 'lng': -3.7043},
    'joy eslava': {'lat': 40.4168, 'lng': -3.7043},
    'sala but': {'lat': 40.4237, 'lng': -3.7032},
    'sala copernico': {'lat': 40.4453, 'lng': -3.6935},
    'café berlín': {'lat': 40.4211, 'lng': -3.7053},
    'clamores': {'lat': 40.4324, 'lng': -3.7086},
    'café central': {'lat': 40.4143, 'lng': -3.7007},
    'galileo galilei': {'lat': 40.4312, 'lng': -3.7052},
    'sala villanos': {'lat': 40.4053, 'lng': -3.7089},
    'sala nazca': {'lat': 40.4321, 'lng': -3.7095},
    'sala mon': {'lat': 40.4108, 'lng': -3.7040},
    'sala ocharcoaga': {'lat': 40.3965, 'lng': -3.6956},
    'el sol': {'lat': 40.4193, 'lng': -3.7019},
    # ── Deportes ───────────────────────────────────────────
    'wanda metropolitano': {'lat': 40.4361, 'lng': -3.5995},
    'riyadh air metropolitano': {'lat': 40.4361, 'lng': -3.5995},
    'metropolitano': {'lat': 40.4361, 'lng': -3.5995},
    'santiago bernabéu': {'lat': 40.4531, 'lng': -3.6883},
    'bernabeu': {'lat': 40.4531, 'lng': -3.6883},
    'bernabeú': {'lat': 40.4531, 'lng': -3.6883},
    'estadio de vallecas': {'lat': 40.3919, 'lng': -3.6546},
    'campo de fútbol de vallecas': {'lat': 40.3919, 'lng': -3.6546},
    'coliseum alfonso pérez': {'lat': 40.3058, 'lng': -3.7326},
    'estadio municipal de butarque': {'lat': 40.3281, 'lng': -3.7638},
    'palacio de los deportes': {'lat': 40.4225, 'lng': -3.6703},
    'palacio municipal de deportes': {'lat': 40.4225, 'lng': -3.6703},
    'pabellón magariños': {'lat': 40.4394, 'lng': -3.6808},
    'caja mágica': {'lat': 40.3747, 'lng': -3.6897},
    # ── Cultura ────────────────────────────────────────────
    'teatro real': {'lat': 40.4179, 'lng': -3.7106},
    'teatro español': {'lat': 40.4147, 'lng': -3.6991},
    'teatro fernán gómez': {'lat': 40.4192, 'lng': -3.6933},
    'teatro la abadía': {'lat': 40.4289, 'lng': -3.7108},
    'teatro lara': {'lat': 40.4228, 'lng': -3.7022},
    'teatro calderón': {'lat': 40.4136, 'lng': -3.7024},
    'teatro albéniz': {'lat': 40.4181, 'lng': -3.7021},
    'teatro maravillas': {'lat': 40.4400, 'lng': -3.7059},
    'teatro de la comedia': {'lat': 40.4157, 'lng': -3.7021},
    'teatro de la zarzuela': {'lat': 40.4413, 'lng': -3.7167},
    'teatro circo price': {'lat': 40.4107, 'lng': -3.7033},
    'circo price': {'lat': 40.4107, 'lng': -3.7033},
    'teatro valle-inclán': {'lat': 40.4155, 'lng': -3.7007},
    'teatro auditorio canal': {'lat': 40.4400, 'lng': -3.7042},
    'círculo de bellas artes': {'lat': 40.4189, 'lng': -3.6973},
    'condeduque': {'lat': 40.4275, 'lng': -3.7134},
    'centro conde duque': {'lat': 40.4275, 'lng': -3.7134},
    'conde duque': {'lat': 40.4275, 'lng': -3.7134},
    'centro danza canal': {'lat': 40.4400, 'lng': -3.7042},
    'cineteca': {'lat': 40.3936, 'lng': -3.7006},
    'museo reina sofía': {'lat': 40.4083, 'lng': -3.6944},
    'reina sofía': {'lat': 40.4083, 'lng': -3.6944},
    'museo del prado': {'lat': 40.4138, 'lng': -3.6922},
    'museo thyssen': {'lat': 40.4159, 'lng': -3.6941},
    'thyssen': {'lat': 40.4159, 'lng': -3.6941},
    'caixaforum': {'lat': 40.4083, 'lng': -3.6939},
    'museo arqueológico': {'lat': 40.4233, 'lng': -3.6886},
    'museo de américa': {'lat': 40.4398, 'lng': -3.7233},
    'museo del traje': {'lat': 40.4399, 'lng': -3.7396},
    'museo nacional de antropología': {'lat': 40.4072, 'lng': -3.6933},
    'museo sorolla': {'lat': 40.4352, 'lng': -3.7119},
    'museo del romanticismo': {'lat': 40.4257, 'lng': -3.6988},
    'la casa encendida': {'lat': 40.4061, 'lng': -3.7005},
    'casa encendida': {'lat': 40.4061, 'lng': -3.7005},
    'fundación mapfre': {'lat': 40.4192, 'lng': -3.6933},
    'fundación telefónica': {'lat': 40.4260, 'lng': -3.6926},
    'espacio fundación telefónica': {'lat': 40.4260, 'lng': -3.6926},
    'real jardín botánico': {'lat': 40.4112, 'lng': -3.6899},
    'jardín botánico': {'lat': 40.4112, 'lng': -3.6899},
    'biblioteca nacional': {'lat': 40.4236, 'lng': -3.6899},
    'imax': {'lat': 40.4100, 'lng': -3.6935},
    # ── Parques / espacios ─────────────────────────────────
    'parque del retiro': {'lat': 40.4153, 'lng': -3.6844},
    'el retiro': {'lat': 40.4153, 'lng': -3.6844},
    'casa de campo': {'lat': 40.4233, 'lng': -3.7598},
    'madrid río': {'lat': 40.4018, 'lng': -3.7245},
    'matadero madrid': {'lat': 40.3936, 'lng': -3.7006},
    'matadero': {'lat': 40.3936, 'lng': -3.7006},
    'intermediae': {'lat': 40.3936, 'lng': -3.7006},
    'templo de debod': {'lat': 40.4241, 'lng': -3.7178},
    'parque el capricho': {'lat': 40.4647, 'lng': -3.6281},
    'parque de berlín': {'lat': 40.4558, 'lng': -3.6789},
    'parque juan carlos i': {'lat': 40.4637, 'lng': -3.6748},
    'madrid arena': {'lat': 40.3864, 'lng': -3.7196},
    # ── Plazas / calles ────────────────────────────────────
    'plaza mayor': {'lat': 40.4192, 'lng': -3.7025},
    'puerta del sol': {'lat': 40.4169, 'lng': -3.7033},
    'gran vía': {'lat': 40.4200, 'lng': -3.7025},
    'palacio de cibeles': {'lat': 40.4192, 'lng': -3.6933},
    'chueca': {'lat': 40.4197, 'lng': -3.6925},
    'malasaña': {'lat': 40.4263, 'lng': -3.7051},
    'la latina': {'lat': 40.4106, 'lng': -3.7088},
    'lavapiés': {'lat': 40.4098, 'lng': -3.7082},
    'plaza de colón': {'lat': 40.4256, 'lng': -3.6895},
    'plaza de españa': {'lat': 40.4237, 'lng': -3.7122},
    'plaza de oriente': {'lat': 40.4193, 'lng': -3.7107},
    'plaza de cibeles': {'lat': 40.4192, 'lng': -3.6933},
    'puerta de alcalá': {'lat': 40.4200, 'lng': -3.6886},
    'plaza de toros de las ventas': {'lat': 40.4322, 'lng': -3.6633},
    'las ventas': {'lat': 40.4322, 'lng': -3.6633},
    # ── Mercados / centros comerciales ─────────────────────
    'mercado de san miguel': {'lat': 40.4155, 'lng': -3.7092},
    'san miguel': {'lat': 40.4155, 'lng': -3.7092},
    'mercado de motores': {'lat': 40.3985, 'lng': -3.6904},
    'el rastro': {'lat': 40.4089, 'lng': -3.7077},
    'mercado de maravillas': {'lat': 40.4394, 'lng': -3.7031},
    'mercado de antón martín': {'lat': 40.4128, 'lng': -3.6994},
    'mercado de san antón': {'lat': 40.4250, 'lng': -3.6958},
    'mercado de los mostenses': {'lat': 40.4237, 'lng': -3.7088},
    'la vagua': {'lat': 40.4253, 'lng': -3.6923},
    # ── Centros culturales de distrito ─────────────────────
    'centro cultural matadero': {'lat': 40.3936, 'lng': -3.7006},
    'centro cultural conde duque': {'lat': 40.4275, 'lng': -3.7134},
    'centro cultural fernán gómez': {'lat': 40.4192, 'lng': -3.6933},
    'centro cultural la elipa': {'lat': 40.4369, 'lng': -3.6394},
    'centro cultural paco rabal': {'lat': 40.4000, 'lng': -3.7028},
    'centro cultural nicolás salmerón': {'lat': 40.4367, 'lng': -3.6394},
    'centro cultural casa del reloj': {'lat': 40.4018, 'lng': -3.6949},
    'centro cultural várter': {'lat': 40.4036, 'lng': -3.7012},
}
