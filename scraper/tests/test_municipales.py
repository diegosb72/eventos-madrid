"""
Tests de las agendas municipales (offline, con HTML de ejemplo).

Cada parser se prueba con un fragmento real (recortado) de la web del
ayuntamiento, así si cambian el HTML el test avisa antes que la web.
"""

from __future__ import annotations

import sys
from datetime import date, timedelta
from pathlib import Path

import pytest
from bs4 import BeautifulSoup

RAIZ = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(RAIZ))

import sources_municipales as M  # noqa: E402


def soup(html: str) -> BeautifulSoup:
    return BeautifulSoup(html, "html.parser")


# ── utilidades de fecha ───────────────────────────────────────────────

def test_fecha_ddmmyyyy():
    assert M.fecha_ddmmyyyy("15/04/2027") == "2027-04-15"
    assert M.fecha_ddmmyyyy("Fecha: 01/02/26") == "2026-02-01"
    assert M.fecha_ddmmyyyy("") is None
    assert M.fecha_ddmmyyyy("32/01/2027") is None


def test_rango_es():
    assert M.rango_es("De 28/11/2026 a 05/01/2027") == ("2026-11-28", "2027-01-05")
    assert M.rango_es("Del 16 de diciembre de 2026 al 13 de enero de 2027") == ("2026-12-16", "2027-01-13")
    ini, fin = M.rango_es("Del 26 de noviembre al 22 de diciembre", 2026)
    assert ini == "2026-11-26" and fin == "2026-12-22"


def test_fecha_dia_mes():
    assert M.fecha_dia_mes("03 Ene 2027", 2026) == "2027-01-03"
    assert M.fecha_dia_mes("14 Nov", 2026, mes_ref=11) == "2026-11-14"
    # rango que cruza de año: en un listado de noviembre, "15 Ene" es del año siguiente
    assert M.fecha_dia_mes("15 Ene", 2027, mes_ref=1) == "2027-01-15"
    assert M.fecha_dia_mes("", 2026) is None


# ── Móstoles ──────────────────────────────────────────────────────────

HTML_MOSTOLES = """
<ul>
<li class="cmContentItem default_Evento_2 item-default">
  <div class="modelCalendarioEventos">
    <div class="start-date hide">18/12/2026</div>
    <div class="end-date hide">7/02/2027</div>
    <div class="contentTextContainer">
      <a class="cmContentLink" href="/ayto-mostoles/es/noticias/exposicion-divierte-tec">
        <span class="contentName">Exposición "Divierte-TEC: Juguetes con mucha historia"</span>
      </a>
      <div class="event-description">La exposición ofrece un recorrido por el juguete.</div>
      <div class="event-where"><strong>Dónde:</strong> Centro Cultural Villa de Móstoles</div>
      <div class="event-when"><strong>Cuándo:</strong> Del 18 de diciembre de 2026 al 7 de febrero de 2027</div>
    </div>
  </div>
</li>
</ul>
"""


def test_parse_mostoles():
    fuente = next(f for f in M.FUENTES if f.clave == "mostoles")
    eventos = M.parse_mostoles(soup(HTML_MOSTOLES), fuente)
    assert len(eventos) == 1
    e = eventos[0]
    assert e["fecha"] == "2026-12-18"
    assert e["fecha_fin"] == "2027-02-07"
    assert e["lugar"] == "Centro Cultural Villa de Móstoles"
    assert e["url"].startswith("https://www.mostoles.es/")
    assert "Divierte-TEC" in e["nombre"]


# ── Leganés ───────────────────────────────────────────────────────────

HTML_LEGANES = """
<article class="leg-evento-fila-prueba" data-evento-inicio="2027-04-15" data-evento-fin="">
  <div class="leg-evento-fila-prueba__contenido">
    <h3 class="leg-evento-fila-prueba__titulo" title="LUIS PIEDRAHITA">
      <a href="/w/luis-piedrahita?volverAgenda=%2Fagenda" title="LUIS PIEDRAHITA">LUIS PIEDRAHITA</a>
    </h3>
    <p class="leg-evento-fila-prueba__fecha"><strong>Fecha:</strong> 15/04/2027</p>
    <p class="leg-evento-fila-prueba__resumen">Un espectáculo de humor.</p>
  </div>
</article>
"""


def test_parse_leganes():
    fuente = next(f for f in M.FUENTES if f.clave == "leganes")
    eventos = M.parse_leganes(soup(HTML_LEGANES), fuente)
    assert len(eventos) == 1
    e = eventos[0]
    assert e["fecha"] == "2027-04-15"
    assert e["url"] == "https://www.leganes.org/w/luis-piedrahita"
    assert e["nombre"] == "LUIS PIEDRAHITA"


def test_detalle_lugar_title():
    s = soup("<html><head><title>LUIS PIEDRAHITA - Teatro José Monleón - Ayuntamiento de Leganés</title></head></html>")
    assert M.detalle_lugar_title(s, sufijos=("ayuntamiento",)) == "Teatro José Monleón"


# ── Pozuelo ───────────────────────────────────────────────────────────

HTML_POZUELO = """
<div class="views-view-responsive-grid__item-inner">
  <div class="views-field views-field-nothing"><span class="field-content">De 28/11/2026 a 05/01/2027</span></div>
  <div class="views-field views-field-title"><span class="field-content">
    <a href="/agenda/navidad-2026-parque-de-la-navidad">Navidad 2026: Parque de la Navidad</a>
  </span></div>
  <div class="views-field views-field-field-ubicacion"><div class="field-content">Parque Prados de Torrejón.</div></div>
  <div class="views-field views-field-field-tipo-de-evento"><div class="field-content">
    <a href="/agenda?field_tipo_de_evento_target_id=515">Actividades infantiles</a>
  </div></div>
</div>
"""


def test_parse_pozuelo():
    fuente = next(f for f in M.FUENTES if f.clave == "pozuelo")
    eventos = M.parse_pozuelo(soup(HTML_POZUELO), fuente)
    assert len(eventos) == 1
    e = eventos[0]
    assert e["fecha"] == "2026-11-28" and e["fecha_fin"] == "2027-01-05"
    assert e["lugar"] == "Parque Prados de Torrejón."
    assert e["categoria_fuente"] == "Actividades infantiles"
    assert e["url"] == "https://www.pozuelodealarcon.org/agenda/navidad-2026-parque-de-la-navidad"


# ── Aranjuez ──────────────────────────────────────────────────────────

HTML_ARANJUEZ = """
<div class="eventon_list_event">
  <div class="evo_event_schema" style="display:none">
    <a href="https://www.aranjuez.es/eventos/curso-de-monitor/" itemprop="url"></a>
    <span itemprop="name">CURSO DE MONITOR DE TIEMPO LIBRE</span>
    <meta content="2027-01-10" itemprop="startDate"/>
    <meta content="2027-02-20" itemprop="endDate"/>
  </div>
</div>
"""


def test_parse_aranjuez():
    fuente = next(f for f in M.FUENTES if f.clave == "aranjuez")
    eventos = M.parse_aranjuez(soup(HTML_ARANJUEZ), fuente)
    assert len(eventos) == 1
    e = eventos[0]
    assert e["fecha"] == "2027-01-10" and e["fecha_fin"] == "2027-02-20"
    assert e["url"] == "https://www.aranjuez.es/eventos/curso-de-monitor/"


# ── Rivas ─────────────────────────────────────────────────────────────

HTML_RIVAS = """
<div class="kb-search--post">
  <a href="https://www.rivasciudad.es/evento/juventud/2027/01/07/radio-desde-0/862600289661/">
    <h2 class="kb-search--title">Radio desde 0</h2>
  </a>
  <div>
    <span class="m4p-title-info">Fecha inicio:</span><span>07/01/2027</span>
    <span class="m4p-title-info pl-30">Fecha fin:</span><span>09/01/2027</span>
  </div>
</div>
"""


def test_parse_rivas():
    fuente = next(f for f in M.FUENTES if f.clave == "rivas")
    eventos = M.parse_rivas(soup(HTML_RIVAS), fuente)
    assert len(eventos) == 1
    e = eventos[0]
    assert e["fecha"] == "2027-01-07" and e["fecha_fin"] == "2027-01-09"
    assert e["url"].endswith("862600289661/")


def test_detalle_lugar_direccion():
    s = soup("<p>Dirección: Avenida Parque de Asturias Nº S/N Rivas Vaciamadrid, 28523 MADRID</p>")
    assert "Avenida Parque de Asturias" in (M.detalle_lugar_direccion(s) or "")


# ── Getafe (ficha MEC) ────────────────────────────────────────────────

HTML_MEC = """
<div class="mec-single-event-date"><span class="mec-start-date-label">03 Ene 2027</span></div>
<div class="mec-single-event-date"><span class="mec-end-date-label">05 Ene 2027</span></div>
<div class="mec-single-event-time">18:00 - 20:00</div>
<div class="mec-single-event-location">Lugar Centro</div>
"""


def test_extraer_ficha_mec():
    datos = M.extraer_ficha_mec(soup(HTML_MEC))
    assert datos is not None
    inicio, fin, hora, lugar, _direccion = datos
    assert inicio == "2027-01-03"
    assert fin == "2027-01-05"
    assert hora == "18:00"
    assert lugar == "Centro"


def test_extraer_ficha_mec_sin_fecha():
    assert M.extraer_ficha_mec(soup("<div>nada</div>")) is None


# ── registro de fuentes ───────────────────────────────────────────────

def test_fuentes_registradas():
    claves = {f.clave for f in M.FUENTES}
    assert {"mostoles", "leganes", "getafe", "pozuelo", "aranjuez", "rivas"} <= claves
    for fuente in M.FUENTES:
        assert fuente.municipio
        assert fuente.url.startswith("https://")


def test_construir_url_pagina():
    mostoles = next(f for f in M.FUENTES if f.clave == "mostoles")
    assert M.construir_url_pagina(mostoles, 1) == mostoles.url
    assert M.construir_url_pagina(mostoles, 2).endswith("nodos,12,12")
    assert M.construir_url_pagina(mostoles, 3).endswith("nodos,24,12")

    pozuelo = next(f for f in M.FUENTES if f.clave == "pozuelo")
    assert M.construir_url_pagina(pozuelo, 2).endswith("page=1")

    rivas = next(f for f in M.FUENTES if f.clave == "rivas")
    assert "fwp_paged=2" in M.construir_url_pagina(rivas, 2)


# ── resolución de coordenadas ─────────────────────────────────────────

def test_coords_dentro_municipio():
    import scraper as S

    # Avenida de Europa de Getafe no vale como si fuese Pozuelo
    assert not S.EventosScraper._coords_dentro_municipio(40.2396, -3.7580, "Pozuelo")
    # el centro de Pozuelo sí
    assert S.EventosScraper._coords_dentro_municipio(40.4355, -3.8131, "Pozuelo")


def test_municipio_llega_intacto_al_geocoder():
    """Regresión: el bucle de MUNICIPIOS tapaba el parámetro `municipio`."""
    import scraper as S

    s = S.EventosScraper.__new__(S.EventosScraper)
    llamadas = []
    s._geocodificar_con_cache = lambda lugar, municipio=None: (
        llamadas.append((lugar, municipio)), None
    )[1]

    lat, lng, aprox = s._resolver_coords(
        "Teatro del Bosque", "Móstoles", "Móstoles", preferir_geocoding=True
    )
    assert llamadas == [("Teatro del Bosque", "Móstoles")]
    assert aprox is True  # sin resultado fiable -> centro del municipio
    assert (lat, lng) == (40.3224, -3.8652)


def test_lugar_generico_no_se_geocodifica():
    import scraper as S

    s = S.EventosScraper.__new__(S.EventosScraper)
    s.geocodificar = True
    s.cache = type("C", (), {"datos": {}, "get": lambda self, k: None})()
    s.stats = {"geocoding_fallido": 0}
    assert s._geocodificar_con_cache("Centro", "Getafe") is None
    assert s._geocodificar_con_cache("Getafe", "Getafe") is None


def test_venue_de_madrid_no_se_usa_en_municipios():
    """Regresión: 'Plaza de España' de Getafe caía en la de Madrid capital."""
    import scraper as S

    s = S.EventosScraper.__new__(S.EventosScraper)
    s._geocodificar_con_cache = lambda lugar, municipio=None: None

    lat, lng, aprox = s._resolver_coords("Plaza de España", "Getafe", "Getafe")
    assert (lat, lng) == (40.3058, -3.7326)
    assert aprox is True

    # …pero en Madrid capital sí se usa el venue conocido
    lat, lng, aprox = s._resolver_coords("Plaza de España", "Centro", "Madrid")
    assert (lat, lng) == (40.4237, -3.7122)
    assert aprox is False
