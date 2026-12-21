#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Fuentes municipales de la Comunidad de Madrid
=============================================

Cada ayuntamiento publica su agenda con un CMS distinto, así que no hay una
API común. Aquí hay **un parser por fuente**, pequeño y testeado, en lugar de
un scraper genérico que se rompe en silencio.

Diseño:

- Cada fuente declara `url`, `municipio`, `parser` y, si hace falta, cómo
  paginar y cómo sacar la ubicación de la ficha de detalle.
- Los parsers devuelven diccionarios "crudos" (nombre, fecha, fecha_fin, hora,
  lugar, direccion, descripcion, url, tipo, precio). El motor (`scraper.py`) se
  encarga de coordenadas, zona, IDs estables y deduplicación.
- Si un ayuntamiento cambia su HTML, esa fuente devuelve 0 eventos y el resto
  sigue funcionando (cada fuente va en su propio try/except).

Fuentes verificadas (diciembre 2026):

| Municipio | Plataforma | Cómo se lee |
|---|---|---|
| Móstoles | Gestor propio (cmContentItem) | listado paginado |
| Leganés | Liferay | listado `article[data-evento-inicio]` |
| Getafe | WordPress + Modern Events Calendar | calendario mensual |
| Pozuelo de Alarcón | Drupal Views | grid paginado |
| Aranjuez | WordPress + EventON | microdatos schema.org |
| Rivas Vaciamadrid | WordPress + M4P | listado con fechas |
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import date, timedelta
from typing import Any, Callable
from urllib.parse import urljoin

from bs4 import BeautifulSoup

MESES = {
    "ene": 1, "feb": 2, "mar": 3, "abr": 4, "may": 5, "jun": 6,
    "jul": 7, "ago": 8, "sep": 9, "set": 9, "oct": 10, "nov": 11, "dic": 12,
    "enero": 1, "febrero": 2, "marzo": 3, "abril": 4, "mayo": 5, "junio": 6,
    "julio": 7, "agosto": 8, "septiembre": 9, "setiembre": 9, "octubre": 10,
    "noviembre": 11, "diciembre": 12,
}


# ──────────────────────────────────────────────────────────────────────
# Helpers de fechas en castellano
# ──────────────────────────────────────────────────────────────────────

def fecha_ddmmyyyy(texto: str | None) -> str | None:
    """'15/04/2027' -> '2027-04-15'."""
    if not texto:
        return None
    m = re.search(r"(\d{1,2})/(\d{1,2})/(\d{2,4})", str(texto))
    if not m:
        return None
    d, mes, a = int(m.group(1)), int(m.group(2)), int(m.group(3))
    if a < 100:
        a += 2000
    try:
        return date(a, mes, d).isoformat()
    except ValueError:
        return None


def fecha_iso(texto: str | None) -> str | None:
    """'2026-10-10' o '2026-10-10T23-23-59-00' -> '2026-10-10'."""
    if not texto:
        return None
    m = re.search(r"(\d{4})-(\d{2})-(\d{2})", str(texto))
    return m.group(0) if m else None


def fecha_dia_mes(texto: str | None, anio: int, mes_ref: int | None = None) -> str | None:
    """'14 Nov' o '03 Ene 2027' -> fecha ISO.

    Si el texto no trae año se usa `anio`; y si el mes es muy anterior al de
    referencia (rangos nov -> ene) se asume el año siguiente.
    """
    if not texto:
        return None
    t = str(texto).lower()
    m = re.search(r"(\d{1,2})\s*([a-záéíóú]{3,})", t)
    if not m:
        return None
    dia = int(m.group(1))
    mes = MESES.get(m.group(2)[:4]) or MESES.get(m.group(2)[:3])
    if not mes:
        return None
    explicito = re.search(r"\b(20\d{2})\b", t)
    if explicito:
        anio_final = int(explicito.group(1))
    else:
        anio_final = anio
        if mes_ref and mes < mes_ref - 6:
            anio_final = anio + 1
    try:
        return date(anio_final, mes, dia).isoformat()
    except ValueError:
        return None


def rango_es(texto: str | None, anio_defecto: int | None = None) -> tuple[str | None, str | None]:
    """Interpreta los rangos que usan las agendas municipales.

    Formatos soportados:
      'De 28/11/2026 a 05/01/2027'      -> (2026-11-28, 2027-01-05)
      'Del 16 de diciembre de 2026 al 13 de enero de 2027'
      'Del 26 de noviembre al 22 de diciembre'  (sin año: se infiere)
    """
    if not texto:
        return None, None
    s = " ".join(str(texto).split())
    anio = anio_defecto or date.today().year

    # 1) formato numérico dd/mm/yyyy
    numericas = re.findall(r"\d{1,2}/\d{1,2}/\d{2,4}", s)
    if len(numericas) >= 2:
        return fecha_ddmmyyyy(numericas[0]), fecha_ddmmyyyy(numericas[1])
    if len(numericas) == 1:
        f = fecha_ddmmyyyy(numericas[0])
        return f, f

    # 2) formato largo en castellano
    patron = r"(\d{1,2})\s+de\s+([a-záéíóú]+)(?:\s+de\s+(\d{4}))?"
    trozos = re.findall(patron, s, re.I)
    if trozos:
        fechas = []
        anio_actual = anio
        for dia, mes_txt, anio_txt in trozos[:2]:
            mes = MESES.get(mes_txt.lower()[:4]) or MESES.get(mes_txt.lower()[:3])
            if not mes:
                continue
            if anio_txt:
                anio_actual = int(anio_txt)
            try:
                fechas.append(date(anio_actual, mes, int(dia)).isoformat())
            except ValueError:
                continue
        if len(fechas) == 2 and fechas[1] < fechas[0]:
            # rango que cruza de año (diciembre -> enero)
            f2 = date.fromisoformat(fechas[1]).replace(year=date.fromisoformat(fechas[1]).year + 1)
            fechas[1] = f2.isoformat()
        if fechas:
            return fechas[0], fechas[-1]
    return None, None


def limpiar(texto: str | None, maximo: int = 400) -> str:
    if not texto:
        return ""
    limpio = " ".join(str(texto).split())
    return limpio[:maximo].rstrip() + "…" if len(limpio) > maximo else limpio


# ──────────────────────────────────────────────────────────────────────
# Estructuras
# ──────────────────────────────────────────────────────────────────────

@dataclass
class Fuente:
    clave: str
    municipio: str
    url: str
    parser: Callable[[BeautifulSoup, "Fuente"], list[dict]]
    #: nº de páginas a recorrer (1 = sólo la primera)
    paginas: int = 1
    #: plantilla para la página N (>1). Ej: '{url}?page={n}'
    url_pagina: str | None = None
    #: si el listado no trae lugar, cómo sacarlo de la ficha de detalle
    detalle: Callable[[BeautifulSoup], str | None] | None = None
    #: tope de fichas de detalle por ejecución (para no martillear el sitio)
    max_detalles: int = 40
    #: fuentes con API: construyen la lista de eventos sin listado HTML
    preparar: Callable[[Any], list[dict]] | None = None
    notas: str = field(default="", repr=False)


# ──────────────────────────────────────────────────────────────────────
# MÓSTOLES — gestor propio, listado paginado (.nodos,{pageSize},{offset})
# ──────────────────────────────────────────────────────────────────────

def parse_mostoles(soup: BeautifulSoup, fuente: Fuente) -> list[dict]:
    eventos = []
    for item in soup.select("li.cmContentItem"):
        titulo_el = item.select_one(".contentName") or item.select_one(".cmContentLink")
        nombre = limpiar(titulo_el.get_text(" ", strip=True) if titulo_el else "", 160)
        if not nombre:
            continue

        fecha = fecha_ddmmyyyy((item.select_one(".start-date") or {}).get_text() if item.select_one(".start-date") else None)
        fin = fecha_ddmmyyyy((item.select_one(".end-date") or {}).get_text() if item.select_one(".end-date") else None)
        if not fecha:
            fecha, fin2 = rango_es((item.select_one(".event-when") or {}).get_text(" ", strip=True)
                                   if item.select_one(".event-when") else None)
            fin = fin or fin2
        if not fecha:
            continue

        lugar_txt = (item.select_one(".event-where") or {})
        lugar = limpiar(re.sub(r"^D[oó]nde:\s*", "", lugar_txt.get_text(" ", strip=True))
                        if lugar_txt else "", 120) if lugar_txt else ""

        enlace = item.select_one("a.cmContentLink")
        url = urljoin(fuente.url, enlace.get("href")) if enlace and enlace.get("href") else ""

        imagen = item.select_one("img[src]")
        eventos.append({
            "nombre": nombre,
            "fecha": fecha,
            "fecha_fin": fin,
            "lugar": lugar or None,
            "descripcion": limpiar((item.select_one(".event-description") or {}).get_text(" ", strip=True)
                                   if item.select_one(".event-description") else ""),
            "url": url,
            "imagen": urljoin(fuente.url, imagen["src"]) if imagen else None,
        })
    return eventos


# ──────────────────────────────────────────────────────────────────────
# LEGANÉS — Liferay, article[data-evento-inicio]
# ──────────────────────────────────────────────────────────────────────

def parse_leganes(soup: BeautifulSoup, fuente: Fuente) -> list[dict]:
    eventos = []
    for art in soup.select("article.leg-evento-fila-prueba, article[data-evento-inicio]"):
        enlace = art.select_one(".leg-evento-fila-prueba__titulo a") or art.select_one("a[href]")
        nombre = limpiar(enlace.get("title") or enlace.get_text(" ", strip=True) if enlace else "", 160)
        if not nombre:
            continue

        fecha = fecha_iso(art.get("data-evento-inicio"))
        fin = fecha_iso(art.get("data-evento-fin"))
        if not fecha:
            fecha, fin = rango_es((art.select_one(".leg-evento-fila-prueba__fecha") or {}).get_text(" ", strip=True)
                                  if art.select_one(".leg-evento-fila-prueba__fecha") else None)
        if not fecha:
            continue

        href = enlace.get("href") if enlace else ""
        url = urljoin("https://www.leganes.org", href.split("?")[0]) if href else ""
        imagen = art.select_one("img[src]")

        eventos.append({
            "nombre": nombre,
            "fecha": fecha,
            "fecha_fin": fin,
            "descripcion": limpiar((art.select_one(".leg-evento-fila-prueba__resumen") or {}).get_text(" ", strip=True)
                                   if art.select_one(".leg-evento-fila-prueba__resumen") else ""),
            "url": url,
            "imagen": urljoin("https://www.leganes.org", imagen["src"]) if imagen and imagen.get("src") else None,
        })
    return eventos


def detalle_lugar_title(soup: BeautifulSoup, sufijos: tuple[str, ...] = ()) -> str | None:
    """El <title> de muchas fichas es 'Título - Lugar - Ayuntamiento de X'."""
    if not soup.title or not soup.title.string:
        return None
    partes = [p.strip() for p in soup.title.string.split(" - ")]
    if len(partes) < 2:
        return None
    for sufijo in sufijos:
        partes = [p for p in partes if sufijo.lower() not in p.lower()]
    if len(partes) < 2:
        return None
    return limpiar(partes[1], 120)


# ──────────────────────────────────────────────────────────────────────
# GETAFE — WordPress + Modern Events Calendar
# ──────────────────────────────────────────────────────────────────────

def parse_getafe(soup: BeautifulSoup, fuente: Fuente) -> list[dict]:
    eventos = []
    for art in soup.select(".mec-event-article"):
        titulo_el = art.select_one(".mec-event-title a")
        nombre = limpiar(titulo_el.get_text(" ", strip=True) if titulo_el else "", 160)
        if not nombre:
            continue

        # la clase mec-toggle-YYYYMM-<id> nos da año y mes del evento
        clases = " ".join(art.get("class") or [])
        m = re.search(r"mec-toggle-(\d{4})(\d{2})-", clases)
        anio = int(m.group(1)) if m else date.today().year
        mes_ref = int(m.group(2)) if m else None

        meta = art.select_one(".mec-event-meta")
        partes = [p.strip() for p in (meta.get_text("|", strip=True).split("|") if meta else []) if p.strip()]
        fecha = fecha_dia_mes(partes[0], anio, mes_ref) if partes else None
        fin = None
        for p in partes[1:3]:
            fin = fecha_dia_mes(p.lstrip("- ").strip(), anio, mes_ref)
            if fin:
                break
        if not fecha:
            continue

        lugar = partes[2] if len(partes) > 2 else None
        direccion = partes[3] if len(partes) > 3 else None
        imagen = art.select_one("img[src]")

        eventos.append({
            "nombre": nombre,
            "fecha": fecha,
            "fecha_fin": fin,
            "lugar": limpiar(lugar, 120) if lugar else None,
            "direccion": limpiar(direccion, 120) if direccion else None,
            "descripcion": limpiar((art.select_one(".mec-event-description") or {}).get_text(" ", strip=True)
                                   if art.select_one(".mec-event-description") else ""),
            "url": titulo_el.get("href") if titulo_el else "",
            "imagen": imagen.get("src") if imagen else None,
        })
    return eventos


# ──────────────────────────────────────────────────────────────────────
# POZUELO DE ALARCÓN — Drupal Views
# ──────────────────────────────────────────────────────────────────────

def parse_pozuelo(soup: BeautifulSoup, fuente: Fuente) -> list[dict]:
    eventos = []
    for item in soup.select(".views-view-responsive-grid__item-inner"):
        enlace = item.select_one(".views-field-title a")
        nombre = limpiar(enlace.get_text(" ", strip=True) if enlace else "", 160)
        if not nombre:
            continue

        rango = item.select_one(".views-field-nothing .field-content")
        fecha, fin = rango_es(rango.get_text(" ", strip=True) if rango else None)
        if not fecha:
            continue

        ubicacion = item.select_one(".views-field-field-ubicacion .field-content")
        tipo_txt = item.select_one(".views-field-field-tipo-de-evento .field-content")
        imagen = item.select_one("img[src]")

        eventos.append({
            "nombre": nombre,
            "fecha": fecha,
            "fecha_fin": fin,
            "lugar": limpiar(ubicacion.get_text(" ", strip=True), 120) if ubicacion else None,
            "categoria_fuente": limpiar(tipo_txt.get_text(" ", strip=True), 60) if tipo_txt else None,
            "descripcion": "",
            "url": urljoin("https://www.pozuelodealarcon.org", enlace.get("href")) if enlace else "",
            "imagen": urljoin("https://www.pozuelodealarcon.org", imagen["src"]) if imagen and imagen.get("src") else None,
        })
    return eventos


# ──────────────────────────────────────────────────────────────────────
# ARANJUEZ — WordPress + EventON (microdatos schema.org)
# ──────────────────────────────────────────────────────────────────────

def parse_aranjuez(soup: BeautifulSoup, fuente: Fuente) -> list[dict]:
    eventos = []
    for bloque in soup.select(".evo_event_schema"):
        nombre_el = bloque.select_one('[itemprop="name"]')
        nombre = limpiar(nombre_el.get_text(" ", strip=True) if nombre_el else "", 160)
        if not nombre:
            continue

        fecha = fecha_iso((bloque.select_one('[itemprop="startDate"]') or {}).get("content", "")
                          if bloque.select_one('[itemprop="startDate"]') else None)
        fin = fecha_iso((bloque.select_one('[itemprop="endDate"]') or {}).get("content", "")
                        if bloque.select_one('[itemprop="endDate"]') else None)
        if not fecha:
            continue

        enlace = bloque.select_one("a[itemprop='url']")
        url = enlace.get("href") if enlace and enlace.get("href") else ""
        imagen = bloque.select_one("meta[itemprop='image']")

        # El lugar suele estar en la tarjeta que contiene los microdatos
        contenedor = bloque.find_parent(class_=re.compile("eventon_list_event|eventon_events_list")) or bloque.parent
        lugar = None
        for sel in (".eventon_venue", ".evo_venue", "[itemprop='location']", ".eventon_location"):
            el = contenedor.select_one(sel) if contenedor else None
            if el and el.get_text(strip=True):
                lugar = limpiar(el.get_text(" ", strip=True), 120)
                break

        eventos.append({
            "nombre": nombre,
            "fecha": fecha,
            "fecha_fin": fin,
            "lugar": lugar,
            "descripcion": limpiar(bloque.get_text(" ", strip=True).replace(nombre, ""), 300),
            "url": url,
            "imagen": imagen.get("content") if imagen else None,
        })
    return eventos


# ──────────────────────────────────────────────────────────────────────
# RIVAS VACIAMADRID — WordPress M4P
# ──────────────────────────────────────────────────────────────────────

def parse_rivas(soup: BeautifulSoup, fuente: Fuente) -> list[dict]:
    eventos = []
    for card in soup.select(".kb-search--post"):
        enlace = card.select_one("h2 a") or card.select_one("a[href*='/evento/']")
        nombre = limpiar(enlace.get_text(" ", strip=True) if enlace else "", 160)
        if not nombre:
            continue

        texto = card.get_text(" ", strip=True)
        m_ini = re.search(r"Fecha inicio:\s*(\d{1,2}/\d{1,2}/\d{2,4})", texto)
        m_fin = re.search(r"Fecha fin:\s*(\d{1,2}/\d{1,2}/\d{2,4})", texto)
        fecha = fecha_ddmmyyyy(m_ini.group(1)) if m_ini else None
        fin = fecha_ddmmyyyy(m_fin.group(1)) if m_fin else None
        if not fecha:
            # respaldo: la fecha va en la URL /evento/<cat>/YYYY/MM/DD/slug/
            m = re.search(r"/evento/[^/]+/(\d{4})/(\d{2})/(\d{2})/", enlace.get("href", "") if enlace else "")
            fecha = f"{m.group(1)}-{m.group(2)}-{m.group(3)}" if m else None
        if not fecha:
            continue

        categoria = card.select_one(".m4p-item-type")
        imagen = card.select_one("img[src]")

        eventos.append({
            "nombre": nombre,
            "fecha": fecha,
            "fecha_fin": fin,
            "categoria_fuente": limpiar(categoria.get_text(" ", strip=True), 60) if categoria else None,
            "descripcion": "",
            "url": enlace.get("href") if enlace else "",
            "imagen": imagen.get("src") if imagen else None,
        })
    return eventos


def detalle_lugar_direccion(soup: BeautifulSoup) -> str | None:
    """Fichas de Rivas: 'Dirección: Avenida Parque de Asturias Nº S/N ...'."""
    patron = re.compile(r"Direcci[oó]n\s*:\s*(.{5,120})", re.I)
    texto = soup.get_text(" ", strip=True)
    m = patron.search(texto)
    if not m:
        return None
    direccion = re.split(r"\s{2,}|Rivas Vaciamadrid|\d{5}", m.group(1))[0]
    return limpiar(direccion, 100)


# ──────────────────────────────────────────────────────────────────────
# REGISTRO DE FUENTES
# ──────────────────────────────────────────────────────────────────────

def preparar_getafe(ctx: Any) -> list[dict]:
    """Getafe usa Modern Events Calendar, pero su página /agenda sólo muestra
    destacados. Vamos por la API REST de WordPress (CPT `mec-events`) y leemos
    fecha, hora y lugar de cada ficha, con caché por URL (la primera ejecución
    hace ~200 peticiones; a partir de ahí, sólo las nuevas)."""
    api = ("https://cultura.getafe.es/wp-json/wp/v2/mec-events"
           "?per_page=100&page={page}&_fields=id,link,title")
    candidatos: list[tuple[str, str]] = []
    for pagina in range(1, 3):  # 200 eventos publicados más recientemente
        datos = ctx._get_json(api.format(page=pagina))
        if not datos:
            break
        for post in datos:
            url = post.get("link")
            titulo = limpiar(re.sub(r"&#?\w+;", " ", post.get("title", {}).get("rendered", "")), 160)
            if url and titulo:
                candidatos.append((url, titulo))

    fichas = ctx.detalles_en_paralelo([u for u, _ in candidatos], extraer_ficha_mec)
    eventos: list[dict] = []
    for url, titulo in candidatos:
        ficha = fichas.get(url)
        if not ficha:
            continue
        inicio, fin, hora, lugar, direccion = ficha
        if not inicio:
            continue
        eventos.append({
            "nombre": titulo, "fecha": inicio, "fecha_fin": fin, "hora": hora,
            "lugar": lugar, "direccion": direccion, "descripcion": "", "url": url,
        })
    return eventos


def extraer_ficha_mec(soup: BeautifulSoup) -> list | None:
    """Ficha de Modern Events Calendar -> [inicio, fin, hora, lugar, direccion]."""
    if soup is None:
        return None

    def texto(sel: str) -> str:
        el = soup.select_one(sel)
        return el.get_text(" ", strip=True) if el else ""

    fecha_txt = texto(".mec-single-event-date")
    inicio = fecha_dia_mes(fecha_txt, date.today().year)
    if not inicio:
        return None
    fin = fecha_dia_mes(texto(".mec-end-date-label") or fecha_txt, date.today().year) or inicio

    m = re.search(r"(\d{1,2}:\d{2})", texto(".mec-single-event-time"))
    hora = m.group(1) if m else None
    lugar = re.sub(r"^Lugar\s*", "", texto(".mec-single-event-location"), flags=re.I).strip() or None
    return [inicio, fin, hora, limpiar(lugar, 120) if lugar else None, None]


FUENTES: list[Fuente] = [
    Fuente(
        clave="mostoles",
        municipio="Móstoles",
        url="https://www.mostoles.es/es/agenda-actividades",
        parser=parse_mostoles,
        paginas=3,
        # El listado pagina con .nodos,<desplazamiento>,12 (12 por página).
        # Con 3 páginas ya se recorre la agenda entera (la 3ª trae 1 item).
        url_pagina="https://www.mostoles.es/es/agenda-actividades.nodos,{offset},12",
        notas="listado paginado .nodos,offset,12 (12 por página, ~25 eventos)",
    ),
    Fuente(
        clave="leganes",
        municipio="Leganés",
        url="https://www.leganes.org/agenda",
        parser=parse_leganes,
        detalle=lambda soup: detalle_lugar_title(soup, sufijos=("ayuntamiento",)),
        max_detalles=60,
        notas="un solo listado con ~126 eventos; lugar desde el <title> de la ficha",
    ),
    Fuente(
        clave="getafe",
        municipio="Getafe",
        url="https://cultura.getafe.es/agenda/",
        parser=parse_getafe,
        preparar=preparar_getafe,
        notas="WP REST (CPT mec-events) + fichas MEC cacheadas",
    ),
    Fuente(
        clave="pozuelo",
        municipio="Pozuelo",
        url="https://www.pozuelodealarcon.org/agenda",
        parser=parse_pozuelo,
        paginas=6,
        url_pagina="https://www.pozuelodealarcon.org/agenda?page={page}",
        notas="Drupal views, 12 por página, con ubicación y tipo de evento",
    ),
    Fuente(
        clave="aranjuez",
        municipio="Aranjuez",
        url="https://www.aranjuez.es/agenda/",
        parser=parse_aranjuez,
        notas="EventON: microdatos schema.org con startDate/endDate",
    ),
    Fuente(
        clave="rivas",
        municipio="Rivas Vaciamadrid",
        url="https://www.rivasciudad.es/agenda/",
        parser=parse_rivas,
        paginas=3,
        url_pagina="https://www.rivasciudad.es/agenda/?fwp_paged={n}",
        max_detalles=40,
        detalle=detalle_lugar_direccion,
        notas="M4P: fechas en el listado, dirección en la ficha",
    ),
]


def construir_url_pagina(fuente: Fuente, n: int) -> str:
    """URL de la página n (1-indexada) según la plantilla de la fuente."""
    if n <= 1:
        return fuente.url
    if not fuente.url_pagina:
        return fuente.url
    if "{offset}" in fuente.url_pagina:
        # n es 1-indexado: la página 2 empieza en el elemento 12
        return fuente.url_pagina.format(offset=(n - 1) * 12)
    if "{mes}" in fuente.url_pagina:
        hoy = date.today()
        base = date(hoy.year, hoy.month, 1)
        objetivo = base + timedelta(days=31 * (n - 1))
        return fuente.url_pagina.format(mes=f"{objetivo.year}{objetivo.month:02d}")
    return fuente.url_pagina.format(page=n - 1, n=n)
