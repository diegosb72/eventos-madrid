"""
Tests del scraper (offline, sin red).

Ejecutar:
    cd scraper && python -m pytest -q
"""

from __future__ import annotations

import json
import sys
from datetime import date, timedelta
from pathlib import Path

import pytest

RAIZ = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(RAIZ))

import scraper as S  # noqa: E402


# ── utilidades ────────────────────────────────────────────────────────

def test_parsear_fecha_formatos():
    assert S.parsear_fecha("2027-01-27 18:00:00.0") == "2027-01-27"
    assert S.parsear_fecha("2027-01-27T18:00:00Z") == "2027-01-27"
    assert S.parsear_fecha("27/01/2027") == "2027-01-27"
    assert S.parsear_fecha("2027-01-27") == "2027-01-27"
    assert S.parsear_fecha("") is None
    assert S.parsear_fecha(None) is None
    assert S.parsear_fecha("no es una fecha") is None
    assert S.parsear_fecha("2027-13-45") is None  # fecha imposible


def test_parsear_hora():
    assert S.parsear_hora("18:00") == "18:00"
    assert S.parsear_hora("2027-01-27 09:05:00.0") == "09:05"
    assert S.parsear_hora("00:00:00") is None      # todo el día
    assert S.parsear_hora("") is None


def test_parsear_precio_desde():
    assert S.parsear_precio_desde("Desde 27 euros") == "27€"
    assert S.parsear_precio_desde("4 euros por persona.") == "4€"
    assert S.parsear_precio_desde("10-15 euros") == "10€"
    assert S.parsear_precio_desde("Hasta completar aforo") is None
    assert S.parsear_precio_desde("gratis") is None
    assert S.parsear_precio_desde("") is None


def test_limpiar_texto():
    assert S.limpiar_texto("<p>Hola&nbsp;mundo</p>") == "Hola mundo"
    assert S.limpiar_texto("Texto\r\ncon   espacios") == "Texto con espacios"
    assert S.limpiar_texto(None) == ""
    assert len(S.limpiar_texto("x" * 500, 50)) == 50


def test_id_estable_es_determinista():
    assert S.id_estable("esmadrid:123") == S.id_estable("esmadrid:123")
    assert S.id_estable("esmadrid:123") != S.id_estable("esmadrid:124")
    assert 0 < S.id_estable("x") < 4_000_000_000


def test_coords_validas():
    assert S.coords_validas(40.41, -3.70)
    assert not S.coords_validas(0, 0)
    assert not S.coords_validas(None, -3.7)
    assert not S.coords_validas("abc", 1)


# ── normalización del feed municipal ──────────────────────────────────

def _item_valido(**overrides):
    hoy = date.today()
    base = {
        "@id": "https://datos.madrid.es/egob/catalogo/tipo/evento/50430455-x.json",
        "@type": "https://datos.madrid.es/egob/kos/actividades/Exposiciones",
        "id": "50430455",
        "uid": "50430455",
        "title": "1927. Lorca y la culminación del teatro poético",
        "description": "Exposición sobre <b>Lorca</b>",
        "free": 0,
        "price": "3 euros",
        "dtstart": f"{(hoy + timedelta(days=10)).isoformat()} 18:00:00.0",
        "dtend": f"{(hoy + timedelta(days=10)).isoformat()} 23:59:00.0",
        "time": "18:00",
        "link": "https://www.madrid.es/evento",
        "event-location": "Teatro Español",
        "address": {
            "district": {"@id": "https://datos.madrid.es/egob/Provincia/Madrid/Municipio/Madrid/Distrito/Centro"},
            "area": {
                "@id": "https://datos.madrid.es/egob/Provincia/Madrid/Municipio/Madrid/Distrito/Centro/Barrio/Cortes",
                "street-address": "CALLE PRINCIPE 25",
            },
        },
        "location": {"latitude": 40.414828, "longitude": -3.700164},
        "organization": {"organization-name": "Teatro Español"},
    }
    base.update(overrides)
    return base


@pytest.fixture()
def sc(tmp_path):
    return S.EventosScraper(
        raiz=tmp_path, dry_run=True, geocodificar=False,
        eventos_path=tmp_path / "eventos.json",
        stats_path=tmp_path / "stats.json",
    )


def test_normalizar_esmadrid_completo(sc):
    evento = sc._normalizar_esmadrid(_item_valido())
    assert evento is not None
    assert evento["nombre"].startswith("1927")
    assert evento["zona"] == "Centro"
    assert evento["barrio"] == "Cortes"
    assert evento["direccion"] == "Calle Principe 25"
    assert evento["precio"] == "pago"
    assert evento["precio_desde"] == "3€"
    assert evento["hora"] == "18:00"
    assert evento["tipo"] == "cultural"          # @type = Exposiciones
    assert evento["lat"] == pytest.approx(40.414828)
    assert evento["uid"] == "esmadrid:50430455"
    assert "coords_aprox" not in evento


def test_normalizar_esmadrid_tipo_por_actividad(sc):
    evento = sc._normalizar_esmadrid(
        _item_valido(**{"@type": "https://datos.madrid.es/egob/kos/actividades/Musica"})
    )
    assert evento["tipo"] == "concierto"


def test_normalizar_esmadrid_tipo_por_keywords_si_actividad_es_generica(sc):
    evento = sc._normalizar_esmadrid(_item_valido(**{
        "@type": "https://datos.madrid.es/egob/kos/actividades/ProgramacionDestacadaAgendaCultura",
        "title": "Concierto de gospel en el Retiro",
    }))
    assert evento["tipo"] == "concierto"


def test_normalizar_esmadrid_descarta_caducados(sc):
    ayer = (date.today() - timedelta(days=3)).isoformat()
    assert sc._normalizar_esmadrid(_item_valido(dtstart=f"{ayer} 18:00:00.0",
                                                dtend=f"{ayer} 23:59:00.0")) is None
    assert sc.stats["descartados_fecha"] == 1


def test_normalizar_esmadrid_en_curso(sc):
    hace = (date.today() - timedelta(days=30)).isoformat()
    dentro = (date.today() + timedelta(days=30)).isoformat()
    evento = sc._normalizar_esmadrid(_item_valido(dtstart=f"{hace} 00:00:00.0",
                                                  dtend=f"{dentro} 00:00:00.0"))
    assert evento["en_curso"] is True


def test_normalizar_esmadrid_sin_coords_usa_distrito(sc):
    evento = sc._normalizar_esmadrid(_item_valido(location={}, **{
        "event-location": "Centro Cultural Desconocido del Barrio",
        "address": {
            "district": {"@id": "https://datos.madrid.es/egob/Provincia/Madrid/"
                                "Municipio/Madrid/Distrito/Arganzuela"},
        },
    }))
    assert evento.get("coords_aprox") is True
    assert evento["zona"] == "Arganzuela"
    # Centro del distrito, no el centro genérico de Madrid
    assert (evento["lat"], evento["lng"]) != S.COORD_CENTRO_MADRID


def test_normalizar_esmadrid_venue_conocido(sc):
    evento = sc._normalizar_esmadrid(_item_valido(location={}, **{
        "event-location": "Matadero Madrid",
        "address": {},
    }))
    assert not evento.get("coords_aprox")
    assert evento["lat"] == pytest.approx(40.3936)


def test_normalizar_esmadrid_gratis(sc):
    evento = sc._normalizar_esmadrid(_item_valido(free=1, price=""))
    assert evento["precio"] == "gratis"
    assert "precio_desde" not in evento


# ── deduplicación, fusión y validación ────────────────────────────────

def test_deduplicar_por_uid_y_por_nombre_fecha(sc):
    a = {"nombre": "Concierto X", "fecha": "2027-01-01", "uid": "u1"}
    b = {"nombre": "concierto x ", "fecha": "2027-01-01", "uid": "u2"}   # mismo evento
    c = {"nombre": "Concierto X", "fecha": "2027-02-01", "uid": "u3"}   # otra fecha legítima
    unicos = sc.eliminar_duplicados([a, b, c])
    assert len(unicos) == 2


def test_fusionar_conserva_ids_existentes(tmp_path):
    previo = [{
        "id": 777, "nombre": "Concierto X", "fecha": "2027-01-01",
        "lat": 40.4, "lng": -3.7, "zona": "Centro", "precio": "gratis",
        "tipo": "concierto", "descripcion": "", "url": "", "lugar": "Madrid",
        "fuente": "esmadrid", "visto": date.today().isoformat(),
    }]
    (tmp_path / "eventos.json").write_text(json.dumps(previo), encoding="utf-8")

    sc = S.EventosScraper(raiz=tmp_path, dry_run=True, geocodificar=False,
                          eventos_path=tmp_path / "eventos.json")
    nuevos = [{"nombre": "Concierto X", "fecha": "2027-01-01", "uid": "esmadrid:1",
               "lat": 40.4, "lng": -3.7, "zona": "Centro", "precio": "pago",
               "tipo": "concierto", "descripcion": "nueva", "url": "", "lugar": "Madrid",
               "fuente": "esmadrid"}]
    fusionados = sc.fusionar(nuevos)
    assert len(fusionados) == 1
    assert fusionados[0]["id"] == 777          # el favorito del usuario sigue vivo
    assert fusionados[0]["precio"] == "pago"   # y los datos se refrescan


def test_fusionar_descarta_zombis(tmp_path):
    viejo = (date.today() - timedelta(days=60)).isoformat()
    previo = [{
        "id": 1, "nombre": "Evento fantasma", "fecha": (date.today() + timedelta(days=5)).isoformat(),
        "lat": 40.4, "lng": -3.7, "zona": "Centro", "precio": "gratis", "tipo": "cultural",
        "descripcion": "", "url": "", "lugar": "Madrid", "fuente": "esmadrid", "visto": viejo,
    }]
    (tmp_path / "eventos.json").write_text(json.dumps(previo), encoding="utf-8")
    sc = S.EventosScraper(raiz=tmp_path, dry_run=True, geocodificar=False,
                          eventos_path=tmp_path / "eventos.json")
    assert sc.fusionar([]) == []
    assert sc.stats["zombis_eliminados"] == 1


def test_validar_rellena_zona_y_tipo(sc):
    eventos = sc.validar([{
        "nombre": "Algo", "fecha": (date.today() + timedelta(days=1)).isoformat(),
        "lat": 40.4168, "lng": -3.7038, "tipo": "raro", "id": 1,
    }])
    assert eventos[0]["tipo"] == "cultural"
    assert eventos[0]["zona"] == "Centro"


def test_guardar_no_sobrescribe_con_pocos_eventos(tmp_path):
    sc = S.EventosScraper(raiz=tmp_path, dry_run=False, geocodificar=False,
                          eventos_path=tmp_path / "eventos.json",
                          stats_path=tmp_path / "stats.json")
    assert sc.guardar([]) is False
    assert not (tmp_path / "eventos.json").exists()
    sc_force = S.EventosScraper(raiz=tmp_path, dry_run=False, geocodificar=False, force=True,
                                eventos_path=tmp_path / "eventos.json",
                                stats_path=tmp_path / "stats.json")
    assert sc_force.guardar([]) is True
