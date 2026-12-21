#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
EventosMadrid — scraper v2
==========================

Recolecta la agenda cultural de Madrid y genera `data/eventos.json` para el
frontend (mapa / lista / calendario) más `data/stats.json` con metadatos.

Cambios respecto a la v1 (importantes):

1. Parsea el JSON-LD real de datos.madrid.es: `location.latitude`,
   `event-location`, `address.district`, `address.area`, `free`/`price`,
   `@type`, `time`. La v1 buscaba esos campos anidados donde ya no están y
   acababa dejando cientos de eventos en el centro genérico de Madrid
   (40.4168, -3.7038) — de ahí la "bola" de chinchetas del mapa.
2. `zona` sale del distrito oficial (21 distritos), no de geocodificar.
3. IDs deterministas y estables: un evento conserva su `id` entre ejecuciones
   (los favoritos guardados en localStorage ya no se rompen cada semana).
4. Nombre normalizado + fecha + uid como clave de deduplicación: antes se
   deduplicaba SOLO por nombre y se perdían repeticiones legítimas.
5. Caché de geocodificación versionada (`geocode_cache.json`): no machacamos
   Nominatim en cada ejecución.
6. `coords_aprox` para que el frontend pueda distinguir ubicación exacta de
   aproximada.
7. Salvaguardas: si una ejecución produce muy pocos eventos, NO sobrescribe
   el JSON bueno (mejor datos viejos que una web vacía).
8. Eventos "zombi": los que llevan > 30 días sin aparecer en la fuente se
   eliminan aunque su fecha de fin sea futura.

Uso:
    python scraper.py                 # ejecución normal
    python scraper.py --dry-run       # no escribe ficheros
    python scraper.py --limit 40      # sólo 40 eventos (debug rápido)
    python scraper.py --no-geocode    # sin Nominatim
"""

from __future__ import annotations

import argparse
from collections import Counter
import hashlib
import json
import logging
import math
import os
import re
import sys
import time
import unicodedata
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Any, Iterable

import requests
from bs4 import BeautifulSoup

# Permite tanto `python scraper.py` como `python -m scraper.scraper`.
sys.path.insert(0, str(Path(__file__).resolve().parent))
try:  # pragma: no cover - depende de cómo se invoque
    from . import config
    from . import sources_municipales as municipal
except ImportError:  # pragma: no cover
    import config  # type: ignore
    import sources_municipales as municipal  # type: ignore

LOG = logging.getLogger("eventos-madrid")

TIPOS_VALIDOS = ("concierto", "fiesta", "mercado", "cultural", "gastronomia", "deporte", "infantil")
RANGO_LAT = (39.8, 41.2)
RANGO_LNG = (-4.6, -3.0)
COORD_CENTRO_MADRID = (40.4168, -3.7038)

# "Lugares" que en realidad no son una dirección: geocodificarlos devolvería
# el centro del municipio (o de otro municipio cercano con el mismo nombre).
GENERICOS_SIN_DIRECCION = {
    "centro", "el centro", "varios", "varios lugares", "por determinar",
    "municipio", "plaza", "calle", "parque", "auditorio", "biblioteca",
    "centro cultural", "casa de cultura", "espacio joven", "polideportivo",
}

ZONA_POR_DEFECTO = "Madrid"


# ──────────────────────────────────────────────────────────────────────
# Utilidades de texto / fechas
# ──────────────────────────────────────────────────────────────────────

def slug(texto: str) -> str:
    """'Chamartín' -> 'chamartin' (sin acentos, minúsculas, sin símbolos)."""
    if not texto:
        return ""
    normalizado = unicodedata.normalize("NFKD", str(texto))
    sin_acentos = "".join(c for c in normalizado if not unicodedata.combining(c))
    return re.sub(r"[^a-z0-9]+", "-", sin_acentos.lower()).strip("-")


def norm_key(texto: str) -> str:
    """Clave de comparación de nombres: minúsculas, sin acentos ni símbolos."""
    if not texto:
        return ""
    normalizado = unicodedata.normalize("NFKD", str(texto))
    sin_acentos = "".join(c for c in normalizado if not unicodedata.combining(c))
    return re.sub(r"\s+", " ", re.sub(r"[^\w\s]", " ", sin_acentos.lower())).strip()


_ENTIDADES = (
    ("&nbsp;", " "), ("&amp;", "&"), ("&lt;", "<"), ("&gt;", ">"),
    ("&quot;", '"'), ("&#34;", '"'), ("&#39;", "'"), ("&apos;", "'"),
    ("&aacute;", "á"), ("&eacute;", "é"), ("&iacute;", "í"),
    ("&oacute;", "ó"), ("&uacute;", "ú"), ("&ntilde;", "ñ"),
)


def limpiar_texto(texto: Any, max_length: int = 400) -> str:
    """Quita HTML/entidades, normaliza espacios y recorta."""
    if texto is None:
        return ""
    limpio = str(texto)
    limpio = re.sub(r"<[^>]+>", " ", limpio)
    for entidad, reemplazo in _ENTIDADES:
        limpio = limpio.replace(entidad, reemplazo)
    limpio = limpio.replace("\r", " ").replace("\n", " ").replace("\t", " ")
    limpio = " ".join(limpio.split()).strip()
    if len(limpio) > max_length:
        limpio = limpio[: max_length - 1].rstrip() + "…"
    return limpio


def parsear_fecha(valor: Any) -> str | None:
    """Devuelve 'YYYY-MM-DD' a partir de los formatos que usan las fuentes."""
    if valor is None:
        return None
    s = str(valor).strip()
    if not s:
        return None

    s = s.replace("Z", "").strip()
    candidatos = [
        r"^(\d{4})-(\d{2})-(\d{2})",          # 2027-01-27 / 2027-01-27T18:00
        r"^(\d{2})/(\d{2})/(\d{4})",          # 27/01/2027
        r"^(\d{2})-(\d{2})-(\d{4})",          # 27-01-2027
    ]
    for patron in candidatos:
        m = re.match(patron, s)
        if not m:
            continue
        if patron.startswith(r"^(\d{4})"):
            y, mth, d = m.group(1), m.group(2), m.group(3)
        else:
            d, mth, y = m.group(1), m.group(2), m.group(3)
        try:
            return date(int(y), int(mth), int(d)).isoformat()
        except ValueError:
            return None
    return None


def parsear_hora(valor: Any) -> str | None:
    """Hora 'HH:MM' si la fuente la trae y no es medianoche (todo el día)."""
    if not valor:
        return None
    s = str(valor).strip()
    m = re.search(r"(\d{1,2}):(\d{2})", s)
    if not m:
        return None
    hh, mm = int(m.group(1)), int(m.group(2))
    if (hh, mm) == (0, 0):
        return None
    if not (0 <= hh <= 23 and 0 <= mm <= 59):
        return None
    return f"{hh:02d}:{mm:02d}"


def parsear_precio_desde(texto: Any) -> str | None:
    """'Desde 27 euros' -> '27€'; 'Hasta completar aforo' -> None."""
    if not texto:
        return None
    s = str(texto).lower().replace("\u00a0", " ")
    if any(p in s for p in ("gratis", "gratuito", "entrada libre", "free")):
        return None
    numeros = re.findall(r"\d+(?:[.,]\d+)?", s)
    valores = []
    for n in numeros:
        try:
            v = float(n.replace(",", "."))
        except ValueError:
            continue
        if v > 0:
            valores.append(v)
    if not valores:
        return None
    minimo = min(valores)
    if minimo >= 1000:  # años, teléfonos, aforos…
        return None
    entero = f"{minimo:.2f}".rstrip("0").rstrip(".")
    return f"{entero}€"


def humanizar_id(valor: str) -> str:
    """'LosJeronimos' -> 'Los Jeronimos'; 'SanBlas-Canillejas' -> 'San Blas Canillejas'."""
    if not valor:
        return ""
    separado = re.sub(r"(?<=[a-z])(?=[A-Z])", " ", str(valor))
    separado = separado.replace("-", " ").replace("_", " ")
    return " ".join(separado.split()).title()


def distancia_km(lat1: float, lng1: float, lat2: float, lng2: float) -> float:
    """Haversine."""
    r = 6371.0
    dlat = math.radians(lat2 - lat1)
    dlng = math.radians(lng2 - lng1)
    a = (math.sin(dlat / 2) ** 2
         + math.cos(math.radians(lat1)) * math.cos(math.radians(lat2)) * math.sin(dlng / 2) ** 2)
    return r * 2 * math.atan2(math.sqrt(a), math.sqrt(1 - a))


def coords_validas(lat: Any, lng: Any) -> bool:
    try:
        lat_f, lng_f = float(lat), float(lng)
    except (TypeError, ValueError):
        return False
    return RANGO_LAT[0] <= lat_f <= RANGO_LAT[1] and RANGO_LNG[0] <= lng_f <= RANGO_LNG[1]


def id_estable(semilla: str) -> int:
    """ID numérico determinista (32 bits) a partir de un identificador de origen."""
    return int(hashlib.sha1(semilla.encode("utf-8")).hexdigest()[:8], 16) or 1


# ──────────────────────────────────────────────────────────────────────
# Caché de geocodificación (se versiona en el repo)
# ──────────────────────────────────────────────────────────────────────

class CacheJson:
    def __init__(self, ruta: Path, activa: bool = True):
        self.ruta = ruta
        self.activa = activa
        self.datos: dict[str, Any] = {}
        self.sucios = False
        self.nuevas_consultas = 0
        if ruta.exists():
            try:
                self.datos = json.loads(ruta.read_text(encoding="utf-8"))
            except (json.JSONDecodeError, OSError):
                LOG.warning("Caché de geocoding ilegible, se recrea: %s", ruta)
                self.datos = {}

    def get(self, clave: str) -> Any:
        return self.datos.get(clave)

    def set(self, clave: str, valor: Any) -> None:
        if self.datos.get(clave, "___") != valor:
            self.datos[clave] = valor
            self.sucios = True

    def guardar(self) -> None:
        if not self.activa or not self.sucios:
            return
        self.ruta.parent.mkdir(parents=True, exist_ok=True)
        self.ruta.write_text(
            json.dumps(dict(sorted(self.datos.items())), ensure_ascii=False, indent=1),
            encoding="utf-8",
        )
        LOG.info("Caché de geocoding guardada: %s (%d entradas)", self.ruta.name, len(self.datos))


# Alias por compatibilidad con la v1 del módulo
CacheGeocoding = CacheJson


# ──────────────────────────────────────────────────────────────────────
# Scraper
# ──────────────────────────────────────────────────────────────────────

class EventosScraper:
    def __init__(
        self,
        raiz: Path | None = None,
        *,
        dry_run: bool = False,
        limit: int | None = None,
        geocodificar: bool = True,
        force: bool = False,
        eventos_path: Path | None = None,
        stats_path: Path | None = None,
    ):
        self.raiz = raiz or Path(__file__).resolve().parent
        self._eventos_path = eventos_path
        self._stats_path = stats_path
        self.dry_run = dry_run
        self.limit = limit
        self.force = force

        self.eventos: list[dict] = []
        self.existentes: list[dict] = []

        self.stats = {
            "esmadrid": 0,
            "ticketmaster": 0,
            "municipales": 0,
            "por_municipio": {},
            "descartados_fecha": 0,
            "descartados_incompletos": 0,
            "duplicados": 0,
            "geocodificados": 0,
            "geocoding_fallido": 0,
            "coords_aprox": 0,
            "nuevos": 0,
            "actualizados": 0,
            "recuperados": 0,
            "zombis_eliminados": 0,
            "errores": 0,
        }

        cache_path = self.raiz / config.GEOCODE_CACHE_PATH
        self.cache = CacheJson(cache_path, activa=not dry_run)
        self.venue_cache = CacheJson(self.raiz / config.VENUE_CACHE_PATH, activa=not dry_run)
        self._detalles_fetch = 0
        self._detalles_max = 170  # tope global de fichas por ejecución

        self.geocodificar = geocodificar and config.GEOCODING_ENABLED
        self._geolocator = None
        self._nominatim_llamadas = 0
        self._nominatim_max = 120  # techo por ejecución (el resto sale de caché)

        self.hoy = date.today()
        self.horizonte = self.hoy + timedelta(days=365 * config.MAX_ANIOS_FUTURO)

        self._cargar_existentes()

    # ── persistencia ──────────────────────────────────────────────

    def _rutas(self) -> tuple[Path, Path]:
        eventos = self._eventos_path or (self.raiz / config.EVENTOS_JSON_PATH).resolve()
        stats = self._stats_path or (self.raiz / config.STATS_JSON_PATH).resolve()
        return Path(eventos), Path(stats)

    def _cargar_existentes(self) -> None:
        eventos_path, _ = self._rutas()
        if not eventos_path.exists():
            LOG.info("No hay eventos previos: se generará un archivo nuevo")
            return
        try:
            datos = json.loads(eventos_path.read_text(encoding="utf-8"))
            if isinstance(datos, list):
                self.existentes = datos
                LOG.info("Cargados %d eventos existentes de %s", len(datos), eventos_path.name)
        except (json.JSONDecodeError, OSError) as exc:
            LOG.warning("No se pudo leer %s (%s)", eventos_path, exc)

    # ── red ───────────────────────────────────────────────────────

    def _get_json(self, url: str, params: dict | None = None) -> dict | None:
        for intento in range(1, config.MAX_RETRIES + 1):
            try:
                resp = requests.get(
                    url,
                    headers=config.HEADERS,
                    params=params,
                    timeout=config.REQUEST_TIMEOUT,
                )
                if resp.status_code == 429:
                    espera = 30 * intento
                    LOG.warning("Rate limit (429) en %s, esperando %ss", url, espera)
                    time.sleep(espera)
                    continue
                resp.raise_for_status()
                time.sleep(config.DELAY_BETWEEN_REQUESTS)
                return resp.json()
            except requests.exceptions.HTTPError as exc:
                codigo = exc.response.status_code if exc.response is not None else "?"
                LOG.warning("HTTP %s en %s (intento %d/%d)", codigo, url, intento, config.MAX_RETRIES)
                if codigo in (401, 403, 404):
                    return None
            except (requests.RequestException, json.JSONDecodeError) as exc:
                LOG.warning("Fallo de red/JSON en %s (intento %d/%d): %s",
                            url, intento, config.MAX_RETRIES, exc)
            if intento < config.MAX_RETRIES:
                time.sleep(3 * intento)
        return None

    def _get_soup(self, url: str) -> BeautifulSoup | None:
        """Descarga HTML con reintentos. `None` si no se puede."""
        for intento in range(1, config.MAX_RETRIES + 1):
            try:
                resp = requests.get(url, headers=config.HTML_HEADERS,
                                    timeout=config.REQUEST_TIMEOUT)
                if resp.status_code == 429:
                    time.sleep(10 * intento)
                    continue
                if resp.status_code >= 400:
                    LOG.warning("HTTP %s en %s", resp.status_code, url)
                    return None
                resp.encoding = resp.encoding or "utf-8"
                time.sleep(config.HTML_DELAY)
                return BeautifulSoup(resp.text, "html.parser")
            except requests.RequestException as exc:
                LOG.warning("Fallo de red en %s (intento %d/%d): %s", url, intento, config.MAX_RETRIES, exc)
                if intento < config.MAX_RETRIES:
                    time.sleep(3 * intento)
        return None

    # ── normalización de campos ───────────────────────────────────

    def _tipo_desde_actividad(self, tipo_url: str, nombre: str, descripcion: str) -> str:
        if tipo_url:
            clave = slug(tipo_url.rsplit("/", 1)[-1]).replace("-", "")
            mapeado = config.ACTIVIDAD_MAP.get(clave)
            if mapeado in TIPOS_VALIDOS:
                return mapeado
        return self._tipo_por_keywords(nombre, descripcion)

    def _tipo_por_keywords(self, nombre: str, descripcion: str = "") -> str:
        texto = norm_key(f"{nombre} {descripcion}")
        for categoria, palabras in config.KEYWORDS.items():
            if any(norm_key(p) in texto for p in palabras):
                return categoria
        return "cultural"

    def _zona_desde_distrito(self, distrito_raw: str | None) -> str | None:
        if not distrito_raw:
            return None
        return config.DISTRITO_MAP.get(slug(distrito_raw).replace("-", ""))

    def _zona_desde_coords(self, lat: float, lng: float) -> str | None:
        mejor, mejor_dist = None, float("inf")
        for zona, datos in config.ZONAS.items():
            d = distancia_km(lat, lng, datos["lat"], datos["lng"])
            if d <= datos["radio"] and d < mejor_dist:
                mejor, mejor_dist = zona, d
        return mejor

    def _resolver_coords(
        self, lugar: str, distrito: str | None, municipio: str | None = None,
        preferir_geocoding: bool = False
    ) -> tuple[float, float, bool]:
        """Devuelve (lat, lng, aprox).

        `distrito` es la zona (distrito de Madrid o municipio) que se usa como
        respaldo; `municipio` da contexto a la geocodificación externa.
        """
        lugar_norm = (lugar or "").lower().strip()

        # 1) Venue conocido (coincidencia más larga primero). El listado es de
        #    Madrid capital: aplicarlo a un evento de Getafe mandaba "Plaza de
        #    España" a la de Madrid.
        es_madrid_capital = (municipio or "madrid").strip().lower() == "madrid"
        if es_madrid_capital:
            for venue in sorted(config.KNOWN_VENUES, key=len, reverse=True):
                if venue in lugar_norm:
                    c = config.KNOWN_VENUES[venue]
                    return c["lat"], c["lng"], False

        # 2) Municipio conocido (se excluye "madrid": es demasiado genérico y
        #    apilaría cientos de eventos en el centro; para Madrid capital se
        #    usa el centro del distrito, que es muchísimo más útil).
        #    (ojo: la variable del bucle NO puede llamarse `municipio`, o tapa
        #    el parámetro y las geocodificaciones acaban consultando otro
        #    término municipal, p. ej. Parla en vez de Móstoles.)
        for municipio_clave in sorted(config.MUNICIPIOS, key=len, reverse=True):
            if municipio_clave == "madrid" or len(municipio_clave) < 5:
                continue
            if re.search(rf"\b{re.escape(municipio_clave)}\b", lugar_norm):
                c = config.MUNICIPIOS[municipio_clave]
                # El nombre del municipio sin más no es una ubicación exacta:
                # se marca aproximado para que el mapa lo distinga.
                return c["lat"], c["lng"], True

        # 4) Nominatim con caché (antes del centroide si es un municipio:
        #    en Madrid capital hay ~900 eventos y el distrito es suficiente,
        #    pero en un municipio el centroide es demasiado grueso).
        if preferir_geocoding:
            coords = self._geocodificar_con_cache(lugar, municipio)
            if coords:
                return coords[0], coords[1], False

        # 3) Centro del distrito/municipio (aproximado, sin llamadas externas)
        if distrito and distrito in config.ZONAS:
            c = config.ZONAS[distrito]
            return c["lat"], c["lng"], True

        # 4b) Nominatim con caché (último recurso)
        coords = self._geocodificar_con_cache(lugar, municipio)
        if coords:
            return coords[0], coords[1], False

        return COORD_CENTRO_MADRID[0], COORD_CENTRO_MADRID[1], True

    def _geocodificar_con_cache(self, lugar: str, municipio: str | None = None):
        """Nominatim con caché versionada. Devuelve (lat, lng) o None."""
        lugar_norm = (lugar or "").strip().lower()
        if not self.geocodificar or not lugar_norm or lugar_norm == "madrid":
            return None
        # Si el "lugar" es en realidad el nombre del municipio (o uno muy
        # genérico) geocodificar no aporta nada: devolvería el centro del
        # municipio como si fuese una dirección exacta.
        municipio_norm = (municipio or "").strip().lower()
        if municipio_norm and (
            lugar_norm == municipio_norm
            or lugar_norm in GENERICOS_SIN_DIRECCION
        ):
            return None

        clave = f"{lugar}|{municipio or 'madrid'}|es"
        if clave in self.cache.datos:
            valor = self.cache.get(clave)
            return tuple(valor) if valor else None

        if self._nominatim_llamadas >= self._nominatim_max:
            return None

        coords = self._nominatim(lugar, municipio)
        self.cache.set(clave, list(coords) if coords else None)
        return coords

    def _nominatim(self, lugar: str, municipio: str | None = None) -> tuple[float, float] | None:
        if self._geolocator is None:
            try:
                from geopy.geocoders import Nominatim
            except ImportError:
                LOG.info("geopy no instalado: se omite la geocodificación externa")
                self.geocodificar = False
                return None
            self._geolocator = Nominatim(user_agent="eventos-madrid-scraper/2.0")
        self._nominatim_llamadas += 1
        consulta = f"{lugar}, {municipio}, Comunidad de Madrid, España" if municipio else f"{lugar}, Madrid, España"
        try:
            loc = self._geolocator.geocode(consulta, timeout=10, country_codes="es")
        except Exception as exc:  # geopy lanza varios tipos
            LOG.debug("Nominatim falló para %s: %s", lugar, exc)
            self.stats["geocoding_fallido"] += 1
            return None
        finally:
            time.sleep(config.GEOCODING_DELAY)
        if loc and coords_validas(loc.latitude, loc.longitude):
            # Nominatim "arregla" consultas: "Avenida de Europa, Pozuelo" puede
            # devolver la Avenida de Europa de Getafe (20 km más al sur). Se
            # descarta todo resultado que caiga fuera del municipio pedido.
            if not self._coords_dentro_municipio(loc.latitude, loc.longitude, municipio):
                LOG.debug(
                    "Geocoding descartado '%s': %s,%s cae fuera de %s",
                    lugar, loc.latitude, loc.longitude, municipio or "Madrid",
                )
                self.stats["geocoding_fallido"] += 1
                return None
            LOG.debug("Geocodificado '%s' -> %s,%s", lugar, loc.latitude, loc.longitude)
            self.stats["geocodificados"] += 1
            return round(loc.latitude, 6), round(loc.longitude, 6)
        self.stats["geocoding_fallido"] += 1
        return None

    @staticmethod
    def _coords_dentro_municipio(lat: float, lng: float, municipio: str | None) -> bool:
        """Comprueba que el punto cae cerca del centro del municipio indicado."""
        nombre = (municipio or "madrid").strip().lower()
        centro = config.MUNICIPIOS.get(nombre)
        if not centro:
            return True
        # Madrid capital es enorme; el resto son términos de 3-10 km.
        radio = 30.0 if nombre == "madrid" else 7.5
        return distancia_km(lat, lng, centro["lat"], centro["lng"]) <= radio

    # ── fuente 1: datos.madrid.es ─────────────────────────────────

    def scrape_esmadrid(self) -> list[dict]:
        LOG.info("── Fuente: agenda cultural del Ayuntamiento (datos.madrid.es)")
        data = self._get_json(config.ESMADRID_URL)
        if not data:
            LOG.error("No se pudo obtener la agenda municipal")
            self.stats["errores"] += 1
            return []

        items = data.get("@graph", [])
        LOG.info("Registros recibidos: %d", len(items))
        if self.limit:
            items = items[: self.limit]

        eventos: list[dict] = []
        for item in items:
            try:
                evento = self._normalizar_esmadrid(item)
            except Exception as exc:  # un registro roto no debe tumbar la fuente
                LOG.debug("Registro descartado: %s", exc)
                self.stats["errores"] += 1
                continue
            if evento:
                eventos.append(evento)

        LOG.info("Válidos y vigentes: %d", len(eventos))
        self.stats["esmadrid"] = len(eventos)
        return eventos

    def _normalizar_esmadrid(self, item: dict) -> dict | None:
        nombre = limpiar_texto(item.get("title"), 140)
        if len(nombre) < 3:
            self.stats["descartados_incompletos"] += 1
            return None

        fecha_inicio = parsear_fecha(item.get("dtstart"))
        fecha_fin = parsear_fecha(item.get("dtend"))
        if not fecha_inicio and not fecha_fin:
            self.stats["descartados_incompletos"] += 1
            return None

        inicio = fecha_inicio or fecha_fin
        fin = fecha_fin or fecha_inicio
        if fin < self.hoy.isoformat():
            self.stats["descartados_fecha"] += 1
            return None
        if inicio > self.horizonte.isoformat():
            self.stats["descartados_fecha"] += 1
            return None

        direccion = item.get("address") or {}
        area = direccion.get("area") or {}
        distrito_raw = ((direccion.get("district") or {}).get("@id") or "").rsplit("/", 1)[-1]
        barrio = (area.get("@id") or "").rsplit("/", 1)[-1]
        calle = limpiar_texto(area.get("street-address"), 120)
        distrito = self._zona_desde_distrito(distrito_raw)

        organizacion = (item.get("organization") or {}).get("organization-name")
        lugar = limpiar_texto(item.get("event-location") or organizacion or calle, 120)
        if not lugar:
            lugar = "Madrid"

        location = item.get("location") or {}
        lat_raw, lng_raw = location.get("latitude"), location.get("longitude")
        if coords_validas(lat_raw, lng_raw):
            lat, lng = round(float(lat_raw), 6), round(float(lng_raw), 6)
            aprox = False
        else:
            lat, lng, aprox = self._resolver_coords(
                f"{lugar} {calle}".strip(), distrito
            )
            if aprox:
                self.stats["coords_aprox"] += 1

        precio_texto = limpiar_texto(item.get("price"), 80)
        es_gratis = str(item.get("free", "")).strip() in ("1", "true", "True")
        if not es_gratis and not precio_texto:
            es_gratis = True  # el feed municipal es mayoritariamente gratuito
        precio = "gratis" if es_gratis else "pago"
        precio_desde = None if es_gratis else parsear_precio_desde(precio_texto)

        descripcion = limpiar_texto(item.get("description"), 400)
        tipo = self._tipo_desde_actividad(str(item.get("@type") or ""), nombre, descripcion)

        zona = distrito or (self._zona_desde_coords(lat, lng) if not aprox else None) or ZONA_POR_DEFECTO

        uid = str(item.get("uid") or item.get("id") or item.get("@id") or nombre)

        evento = {
            "nombre": nombre,
            "fecha": inicio,
            "tipo": tipo,
            "lat": lat,
            "lng": lng,
            "lugar": lugar,
            "zona": zona,
            "precio": precio,
            "descripcion": descripcion,
            "url": limpiar_texto(item.get("link") or item.get("@id"), 500),
            "fuente": "esmadrid",
            "municipio": "Madrid",
            "uid": f"esmadrid:{uid}",
        }
        if fin and fin != inicio:
            evento["fecha_fin"] = fin
        if inicio < self.hoy.isoformat() <= fin:
            evento["en_curso"] = True
        hora = parsear_hora(item.get("time")) or parsear_hora(item.get("dtstart"))
        if hora:
            evento["hora"] = hora
        if precio_desde:
            evento["precio_desde"] = precio_desde
        if barrio and slug(barrio) not in ("madrid", ""):
            evento["barrio"] = humanizar_id(barrio)
        if calle:
            evento["direccion"] = calle.title()
        if aprox:
            evento["coords_aprox"] = True

        return evento

    # ── fuente 2: Ticketmaster ────────────────────────────────────

    def scrape_ticketmaster(self) -> list[dict]:
        api_key = os.environ.get("TICKETMASTER_KEY", "").strip()
        if not api_key:
            LOG.info("── Fuente: Ticketmaster — omitida (sin TICKETMASTER_KEY)")
            return []

        LOG.info("── Fuente: Ticketmaster")
        eventos: list[dict] = []
        pagina = 0
        total_paginas = 1

        while pagina < min(total_paginas, config.TICKETMASTER_MAX_PAGES):
            params = {
                "apikey": api_key,
                "latlong": "40.4168,-3.7038",
                "radius": "50",
                "unit": "km",
                "size": 100,
                "page": pagina,
                "sort": "date,asc",
                "startDateTime": datetime.now().strftime("%Y-%m-%dT%H:%M:%SZ"),
                "locale": "*",
            }
            data = self._get_json(config.TICKETMASTER_URL, params=params)
            if not data:
                break

            bloque = (data.get("_embedded") or {}).get("events") or []
            total_paginas = (data.get("page") or {}).get("totalPages", 1) or 1
            LOG.info("Ticketmaster página %d/%d: %d eventos",
                     pagina + 1, min(total_paginas, config.TICKETMASTER_MAX_PAGES), len(bloque))
            if not bloque:
                break

            for item in bloque:
                evento = self._normalizar_ticketmaster(item)
                if evento:
                    eventos.append(evento)

            pagina += 1

        LOG.info("Ticketmaster válidos: %d", len(eventos))
        self.stats["ticketmaster"] = len(eventos)
        return eventos

    def _normalizar_ticketmaster(self, item: dict) -> dict | None:
        nombre = limpiar_texto(item.get("name"), 140)
        if len(nombre) < 3:
            return None

        fecha = parsear_fecha(((item.get("dates") or {}).get("start") or {}).get("localDate"))
        if not fecha or fecha < self.hoy.isoformat():
            self.stats["descartados_fecha"] += 1
            return None

        venues = ((item.get("_embedded") or {}).get("venues") or [])
        venue = venues[0] if venues else {}
        lugar = limpiar_texto(venue.get("name"), 120) or "Madrid"
        ciudad = ((venue.get("city") or {}).get("name") or "").strip()
        if ciudad and ciudad.lower() not in lugar.lower():
            lugar = f"{lugar} ({ciudad})"

        lat_raw = (venue.get("location") or {}).get("latitude")
        lng_raw = (venue.get("location") or {}).get("longitude")
        distrito = ((venue.get("city") or {}).get("name") or "").strip()
        distrito = self._zona_desde_distrito(distrito.replace(" ", "")) or None

        if coords_validas(lat_raw, lng_raw):
            lat, lng = round(float(lat_raw), 6), round(float(lng_raw), 6)
            aprox = False
        else:
            lat, lng, aprox = self._resolver_coords(lugar, distrito)
            if aprox:
                self.stats["coords_aprox"] += 1

        precio = "pago"
        precio_desde = None
        rangos = item.get("priceRanges") or []
        if rangos:
            minimo = rangos[0].get("min", 0) or 0
            if float(minimo) == 0:
                precio = "gratis"
            else:
                precio_desde = f"{float(minimo):.0f}€"
        elif str(item.get("dates", {}).get("status", {}).get("code", "")).upper() == "FREE":
            precio = "gratis"

        descripcion = limpiar_texto(item.get("info") or item.get("pleaseNote"), 400)
        segmento = ""
        genero = ""
        clasificaciones = item.get("classifications") or []
        if clasificaciones:
            segmento = ((clasificaciones[0].get("segment") or {}).get("name") or "")
            genero = ((clasificaciones[0].get("genre") or {}).get("name") or "")
        tipo = self._tipo_por_keywords(nombre, f"{descripcion} {segmento} {genero}")

        zona = self._zona_desde_distrito(segmento) or self._zona_desde_coords(lat, lng) or ZONA_POR_DEFECTO

        evento = {
            "nombre": nombre,
            "fecha": fecha,
            "tipo": tipo,
            "lat": lat,
            "lng": lng,
            "lugar": lugar,
            "zona": zona,
            "precio": precio,
            "descripcion": descripcion,
            "url": item.get("url", ""),
            "fuente": "ticketmaster",
            "municipio": "Madrid",
            "uid": f"tm:{item.get('id') or nombre}",
        }
        if precio_desde:
            evento["precio_desde"] = precio_desde
        hora = parsear_hora(((item.get("dates") or {}).get("start") or {}).get("localTime"))
        if hora:
            evento["hora"] = hora
        if aprox:
            evento["coords_aprox"] = True
        return evento

    # ── fuente 3: agendas municipales (una por ayuntamiento) ──────

    def scrape_municipales(self) -> list[dict]:
        """Recorre las agendas municipales de la Comunidad de Madrid.

        Cada ayuntamiento es una `Fuente` con su propio parser. Si una web
        cambia y devuelve 0 eventos, se registra y el resto continúa.
        """
        eventos: list[dict] = []
        for fuente in municipal.FUENTES:
            try:
                obtenidos = self._scrape_fuente_municipal(fuente)
            except Exception as exc:  # una fuente rota no tumba el resto
                LOG.warning("   ❌ %s: error inesperado (%s)", fuente.municipio, exc)
                self.stats["errores"] += 1
                obtenidos = []
            if obtenidos:
                self.stats["por_municipio"][fuente.municipio] = len(obtenidos)
                LOG.info("   🏙️  %-22s %3d eventos", fuente.municipio, len(obtenidos))
            else:
                LOG.warning("   ⚠️  %-22s sin eventos (¿cambió la web?)", fuente.municipio)
            eventos.extend(obtenidos)
        self.stats["municipales"] = len(eventos)
        return eventos

    def _scrape_fuente_municipal(self, fuente: municipal.Fuente) -> list[dict]:
        # Fuentes con API propia (p.ej. Getafe): construyen la lista directamente
        if fuente.preparar is not None:
            crudos = fuente.preparar(self) or []
            return [e for e in (self._normalizar_municipal(c, fuente) for c in crudos) if e]

        crudos: list[dict] = []
        for n in range(1, max(1, fuente.paginas) + 1):
            url = municipal.construir_url_pagina(fuente, n)
            soup = self._get_soup(url)
            if soup is None:
                if n == 1:
                    return []
                break
            pagina = fuente.parser(soup, fuente)
            LOG.debug("      %s página %d: %d eventos", fuente.clave, n, len(pagina))
            if not pagina:
                break
            crudos.extend(pagina)
            if n > 1 and len(pagina) < 5:  # última página
                break

        # el lugar puede estar sólo en la ficha de detalle
        if fuente.detalle:
            pendientes = [c["url"] for c in crudos if not c.get("lugar") and c.get("url")]
            lugares = self.detalles_en_paralelo(pendientes[: fuente.max_detalles], fuente.detalle)
            for crudo in crudos:
                if not crudo.get("lugar") and crudo.get("url") in lugares:
                    crudo["lugar"] = lugares[crudo["url"]]

        return [e for e in (self._normalizar_municipal(c, fuente) for c in crudos) if e]

    def detalles_en_paralelo(self, urls: list[str], extractor) -> dict[str, Any]:
        """Descarga un lote de fichas con concurrencia limitada (cacheando cada
        resultado). Devuelve {url: resultado}.

        Martillear en serie 100+ fichas tardaba 7 minutos; con 3 hilos baja a
        menos de dos y sigue siendo respetuoso con el servidor municipal.
        """
        resultado: dict[str, Any] = {}
        pendientes: list[str] = []
        for url in dict.fromkeys(urls):
            cacheado = self.venue_cache.get(url)
            if cacheado is not None:
                resultado[url] = cacheado
            elif url not in pendientes:
                pendientes.append(url)

        disponibles = max(0, self._detalles_max - self._detalles_fetch)
        pendientes = pendientes[:disponibles]
        if not pendientes:
            return resultado

        self._detalles_fetch += len(pendientes)

        def tarea(u: str):
            soup = self._get_soup(u)
            return u, (extractor(soup) if soup is not None else None)

        with ThreadPoolExecutor(max_workers=config.HTML_WORKERS) as pool:
            for url, valor in pool.map(tarea, pendientes):
                self.venue_cache.set(url, valor)
                resultado[url] = valor
        return resultado

    def detalle_cacheado(self, url: str, extractor) -> Any:
        """Descarga una ficha UNA vez y guarda el resultado en `venue_cache.json`."""
        cacheado = self.venue_cache.get(url)
        if cacheado is not None:
            return cacheado or None
        if self._detalles_fetch >= self._detalles_max:
            return None
        self._detalles_fetch += 1
        soup = self._get_soup(url)
        valor = extractor(soup) if soup is not None else None
        self.venue_cache.set(url, valor)
        return valor

    def _lugar_desde_detalle(self, fuente: municipal.Fuente, url: str) -> str | None:
        if not fuente.detalle:
            return None
        return self.detalle_cacheado(url, fuente.detalle)

    def _normalizar_municipal(self, crudo: dict, fuente: municipal.Fuente) -> dict | None:
        nombre = limpiar_texto(crudo.get("nombre"), 160)
        fecha = crudo.get("fecha")
        fin = crudo.get("fecha_fin") or fecha
        if len(nombre) < 3 or not fecha:
            self.stats["descartados_incompletos"] += 1
            return None
        if (fin or fecha) < self.hoy.isoformat():
            self.stats["descartados_fecha"] += 1
            return None
        if fecha > self.horizonte.isoformat():
            self.stats["descartados_fecha"] += 1
            return None

        lugar = limpiar_texto(crudo.get("lugar"), 120) or fuente.municipio
        direccion = limpiar_texto(crudo.get("direccion"), 120)

        # Coordenadas: venue conocido -> geocodificación (con caché) -> centro
        # del municipio marcado como aproximado.
        consulta = f"{lugar} {direccion}".strip()
        lat, lng, aprox = self._resolver_coords(
            consulta, fuente.municipio, fuente.municipio, preferir_geocoding=True
        )
        if aprox:
            self.stats["coords_aprox"] += 1

        descripcion = limpiar_texto(crudo.get("descripcion"), 400)
        categoria = crudo.get("categoria_fuente") or ""
        tipo = self._tipo_por_keywords(f"{nombre} {categoria}", f"{descripcion} {categoria}")

        precio = "gratis"
        if re.search(r"\b(entrada|precio|taquilla|euros?|€)\b", descripcion, re.I):
            precio = "pago"

        evento = {
            "nombre": nombre,
            "fecha": fecha,
            "tipo": tipo,
            "lat": lat,
            "lng": lng,
            "lugar": lugar,
            "zona": fuente.municipio,
            "municipio": fuente.municipio,
            "precio": precio,
            "descripcion": descripcion,
            "url": crudo.get("url") or fuente.url,
            "fuente": f"municipal:{fuente.clave}",
            "uid": "municipal:{0}:{1}".format(
                fuente.clave,
                (crudo.get("url") or (nombre + fecha)),
            )[:400],
        }
        if fin and fin != fecha:
            evento["fecha_fin"] = fin
        hora = parsear_hora(crudo.get("hora"))
        if hora:
            evento["hora"] = hora
        if crudo.get("hora") is None:
            m = re.search(r"\b(\d{1,2})[:.h](\d{2})\s*h?", descripcion)
            if m and parsear_hora(f"{m.group(1)}:{m.group(2)}"):
                evento["hora"] = parsear_hora(f"{m.group(1)}:{m.group(2)}")
        if fecha < self.hoy.isoformat() <= (fin or fecha):
            evento["en_curso"] = True
        if direccion:
            evento["direccion"] = direccion
        if crudo.get("imagen"):
            evento["imagen"] = crudo["imagen"]
        if aprox:
            evento["coords_aprox"] = True
        return evento

    # ── deduplicación / fusión ────────────────────────────────────

    @staticmethod
    def _clave_evento(evento: dict) -> tuple[str, str]:
        return (norm_key(evento.get("nombre", ""))[:80], (evento.get("fecha") or "")[:10])

    def eliminar_duplicados(self, eventos: Iterable[dict]) -> list[dict]:
        vistos_uid: set[str] = set()
        vistos_clave: set[str] = set()
        unicos: list[dict] = []
        for evento in eventos:
            clave_uid = evento.get("uid") or ""
            clave = f"{self._clave_evento(evento)[0]}|{self._clave_evento(evento)[1]}"
            if clave_uid and clave_uid in vistos_uid:
                self.stats["duplicados"] += 1
                continue
            if clave in vistos_clave:
                self.stats["duplicados"] += 1
                continue
            vistos_uid.add(clave_uid)
            vistos_clave.add(clave)
            unicos.append(evento)
        return unicos

    def fusionar(self, nuevos: list[dict]) -> list[dict]:
        """Fusiona con lo ya publicado: refresca datos y conserva IDs estables."""
        hoy_iso = self.hoy.isoformat()
        limite_zombi = (self.hoy - timedelta(days=30)).isoformat()

        por_uid: dict[str, dict] = {}
        por_clave: dict[tuple[str, str], dict] = {}
        for viejo in self.existentes:
            if viejo.get("uid"):
                por_uid[viejo["uid"]] = viejo
            por_clave[self._clave_evento(viejo)] = viejo

        ids_usados: set[int] = set()
        resultado: list[dict] = []
        claves_resultado: set[tuple[str, str]] = set()

        for evento in nuevos:
            previo = por_uid.get(evento.get("uid", "")) or por_clave.get(self._clave_evento(evento))
            if previo and isinstance(previo.get("id"), int):
                evento["id"] = previo["id"]
                self.stats["actualizados"] += 1
            else:
                evento["id"] = id_estable(evento.get("uid") or self._clave_evento(evento)[0])
                self.stats["nuevos"] += 1
            # Sin colisiones de ID dentro del JSON
            while evento["id"] in ids_usados:
                evento["id"] = (evento["id"] + 1) % 4_000_000_000 or 1
            ids_usados.add(evento["id"])
            evento["visto"] = hoy_iso
            resultado.append(evento)
            claves_resultado.add(self._clave_evento(evento))

        # Conserva los que ya estaban y la fuente no ha devuelto (p.ej. fuente caída)
        for viejo in self.existentes:
            clave = self._clave_evento(viejo)
            if clave in claves_resultado:
                continue
            fin = (viejo.get("fecha_fin") or viejo.get("fecha") or "")[:10]
            if fin and fin < hoy_iso:
                continue  # ya caducado
            visto = (viejo.get("visto") or hoy_iso)[:10]
            if visto < limite_zombi:
                self.stats["zombis_eliminados"] += 1
                continue
            if not isinstance(viejo.get("id"), int) or viejo["id"] in ids_usados:
                viejo["id"] = id_estable((viejo.get("uid") or clave[0]) + "|legacy")
            ids_usados.add(viejo["id"])
            claves_resultado.add(clave)
            self.stats["recuperados"] += 1
            resultado.append(viejo)

        resultado.sort(key=lambda e: (e.get("fecha") or "9999-12-31", e.get("nombre") or ""))
        return resultado

    # ── validación ────────────────────────────────────────────────

    def validar(self, eventos: list[dict]) -> list[dict]:
        validos: list[dict] = []
        ids: set[int] = set()
        for e in eventos:
            if not e.get("nombre") or not e.get("fecha"):
                continue
            if e["fecha"] < self.hoy.isoformat() and (e.get("fecha_fin") or "")[:10] < self.hoy.isoformat():
                continue
            if e.get("fecha") < self.hoy.isoformat() <= (e.get("fecha_fin") or e.get("fecha")):
                e["en_curso"] = True
            else:
                e.pop("en_curso", None)
            if e.get("tipo") not in TIPOS_VALIDOS:
                e["tipo"] = "cultural"
            if not coords_validas(e.get("lat"), e.get("lng")):
                LOG.debug("Evento sin coordenadas válidas: %s", e.get("nombre"))
                e["lat"], e["lng"] = COORD_CENTRO_MADRID
                e["coords_aprox"] = True
            if not e.get("zona"):
                e["zona"] = self._zona_desde_coords(e["lat"], e["lng"]) or ZONA_POR_DEFECTO
            if not isinstance(e.get("id"), int) or e["id"] in ids:
                e["id"] = id_estable(e.get("uid") or e["nombre"] + e["fecha"])
                while e["id"] in ids:
                    e["id"] += 1
            ids.add(e["id"])
            validos.append(e)
        return validos

    # ── salida ────────────────────────────────────────────────────

    def _resumen_stats(self, eventos: list[dict]) -> dict:
        from collections import Counter

        por_tipo: dict[str, int] = {}
        por_zona: dict[str, int] = {}
        por_fuente: dict[str, int] = {}
        contador_municipios: Counter = Counter(e.get("municipio") for e in eventos if e.get("municipio"))
        for e in eventos:
            por_tipo[e.get("tipo", "?")] = por_tipo.get(e.get("tipo", "?"), 0) + 1
            por_zona[e.get("zona", "?")] = por_zona.get(e.get("zona", "?"), 0) + 1
            por_fuente[e.get("fuente", "?")] = por_fuente.get(e.get("fuente", "?"), 0) + 1

        hoy = self.hoy.isoformat()
        en_7 = (self.hoy + timedelta(days=7)).isoformat()
        return {
            "generated_at": datetime.now().astimezone().isoformat(timespec="seconds"),
            "total": len(eventos),
            "por_tipo": dict(sorted(por_tipo.items(), key=lambda kv: -kv[1])),
            "por_zona": dict(sorted(por_zona.items(), key=lambda kv: -kv[1])),
            "por_fuente": dict(sorted(por_fuente.items(), key=lambda kv: -kv[1])),
            "por_municipio": dict(contador_municipios.most_common()),
            "sin_coordenadas_exactas": sum(1 for e in eventos if e.get("coords_aprox")),
            "hoy": sum(1 for e in eventos if e.get("fecha") == hoy),
            "proximos_7_dias": sum(1 for e in eventos if hoy <= e.get("fecha", "") <= en_7),
            "rango": {
                "desde": min((e.get("fecha") for e in eventos), default=None),
                "hasta": max(((e.get("fecha_fin") or e.get("fecha")) for e in eventos), default=None),
            },
            "run": dict(self.stats),
        }

    def guardar(self, eventos: list[dict]) -> bool:
        eventos_path, stats_path = self._rutas()
        total = len(eventos)

        if total < config.MIN_EVENTOS_PARA_GUARDAR and not self.force:
            LOG.error(
                "Sólo %d eventos (mínimo %d). NO se sobrescribe %s para no romper la web. "
                "Usa --force si es intencionado.",
                total, config.MIN_EVENTOS_PARA_GUARDAR, eventos_path.name,
            )
            return False

        if self.dry_run:
            LOG.info("[dry-run] Se habrían guardado %d eventos en %s", total, eventos_path.name)
            return True

        eventos_path.parent.mkdir(parents=True, exist_ok=True)
        eventos_path.write_text(
            json.dumps(eventos, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
        )
        stats_path.write_text(
            json.dumps(self._resumen_stats(eventos), ensure_ascii=False, indent=2) + "\n",
            encoding="utf-8",
        )
        self.cache.guardar()
        self.venue_cache.guardar()
        LOG.info("Guardados %d eventos → %s", total, eventos_path)
        LOG.info("Metadatos → %s", stats_path)
        return True

    # ── orquestación ──────────────────────────────────────────────

    def ejecutar(self) -> int:
        inicio = time.time()
        LOG.info("=" * 62)
        LOG.info("EventosMadrid · scraper v2 · %s", date.today().isoformat())
        LOG.info("=" * 62)

        recolectados: list[dict] = []
        fuentes_ok = 0

        for nombre, funcion in (
            ("esmadrid", self.scrape_esmadrid),
            ("ticketmaster", self.scrape_ticketmaster),
            ("municipales", self.scrape_municipales),
        ):
            try:
                obtenidos = funcion()
                if obtenidos:
                    fuentes_ok += 1
                recolectados.extend(obtenidos)
            except Exception as exc:  # pragma: no cover - defensivo
                LOG.exception("Error inesperado en la fuente %s: %s", nombre, exc)
                self.stats["errores"] += 1

        if fuentes_ok == 0 and not self.force:
            LOG.error("Ninguna fuente devolvió datos. Se aborta sin tocar el JSON.")
            return 1

        total = self.eliminar_duplicados(recolectados)
        LOG.info("Tras deduplicar: %d eventos (%d duplicados)",
                 len(total), self.stats["duplicados"])

        total = self.fusionar(total)
        total = self.validar(total)

        LOG.info("-" * 62)
        LOG.info("Resultado: %d eventos · %d nuevos · %d actualizados · %d recuperados",
                 len(total), self.stats["nuevos"], self.stats["actualizados"],
                 self.stats["recuperados"])
        municipales_final = Counter(
            e.get("municipio") for e in total if str(e.get("fuente", "")).startswith("municipal:")
        )
        if municipales_final:
            LOG.info("Agendas municipales (tras deduplicar): %s",
                     " · ".join(f"{k} {v}" for k, v in sorted(municipales_final.items())))
        LOG.info("Ubicación aproximada: %d · sin geocodificar: %d · zombis fuera: %d",
                 sum(1 for e in total if e.get("coords_aprox")),
                 self.stats["geocoding_fallido"], self.stats["zombis_eliminados"])
        LOG.info("Duración: %.1fs", time.time() - inicio)

        ok = self.guardar(total)
        if not ok:
            return 1
        LOG.info("✅ Proceso completado")
        return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Scraper de eventos de Madrid")
    parser.add_argument("--dry-run", action="store_true", help="no escribir ficheros")
    parser.add_argument("--limit", type=int, default=None, help="limitar nº de registros de la fuente")
    parser.add_argument("--no-geocode", action="store_true", help="no usar Nominatim")
    parser.add_argument("--force", action="store_true", help="guardar aunque haya pocos eventos")
    parser.add_argument("-v", "--verbose", action="store_true", help="log detallado")
    args = parser.parse_args(argv)

    logging.basicConfig(
        level=logging.DEBUG if args.verbose else logging.INFO,
        format="%(message)s",
    )

    scraper = EventosScraper(
        dry_run=args.dry_run,
        limit=args.limit,
        geocodificar=not args.no_geocode,
        force=args.force,
    )
    return scraper.ejecutar()


if __name__ == "__main__":
    sys.exit(main())
