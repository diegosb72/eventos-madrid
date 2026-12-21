# EventosMadrid

Plataforma web para descubrir eventos culturales y de ocio en la Comunidad de Madrid, con experiencia optimizada para movil, visualizacion en mapa, listado y calendario, y enfoque en accesibilidad e internacionalizacion.

[![Demo](https://img.shields.io/badge/Demo-Live-success?style=for-the-badge)](https://diegosb72.github.io/eventos-madrid/)
[![Vite](https://img.shields.io/badge/Vite-Frontend-646CFF?style=for-the-badge&logo=vite&logoColor=white)](https://vitejs.dev/)
[![PWA](https://img.shields.io/badge/PWA-Ready-7C3AED?style=for-the-badge)](https://diegosb72.github.io/eventos-madrid/)
[![License](https://img.shields.io/badge/License-MIT-blue?style=for-the-badge)](LICENSE)

## 🩺 Estado y diagnóstico (diciembre 2026)

Antes de tocar nada, esto es lo que encontré al auditar el proyecto:

| Síntoma | Causa real | Estado |
| --- | --- | --- |
| El mapa salía casi vacío (22 chinchetas de 618 eventos) | Los datos llevaban **desde el 13 de julio sin actualizarse**: 596 de 618 eventos estaban caducados | ✅ Corregido: **921 eventos vigentes** |
| El scraper no actualizaba nada | El workflow **fallaba cada semana desde septiembre** en el step `pip install` porque `pip-audit` detectaba CVEs en `setuptools` y devolvía `exit 1` (el scraper nunca llegaba a ejecutarse). Además GitHub lo marcó `disabled_inactivity` | ✅ Auditoría no bloqueante + workflow reactivado |
| Chinchetas apiladas en el centro de Madrid | 117 eventos sin coordenadas se enviaban al punto genérico `40.4168, -3.7038` | ✅ El scraper usa coords reales del feed (806/921) y, si no hay, el **centro del distrito** |
| Los favoritos se rompían cada semana | Los `id` se reasignaban de forma secuencial en cada ejecución | ✅ IDs deterministas y estables |

Detalles del feed que se estaban desaprovechando: `location.latitude/longitude`,
`address.district` (distrito oficial), `address.area` (barrio y calle),
`event-location` (sede), `free`/`price` (precio real) y `@type` (categoría).
La v1 los buscaba anidados dentro de `location`, donde ya no están.

## Vision

EventosMadrid nace para resolver un problema claro: la informacion de ocio en Madrid esta dispersa en muchos portales, con mala experiencia de uso en movil y poca adaptacion a turistas internacionales.

La propuesta es una unica interfaz rapida y usable para explorar eventos por ubicacion, fecha, tipo y preferencias personales.

## Posicionamiento

EventosMadrid se posiciona como una iniciativa **startup institucional**: producto digital con mentalidad de negocio y capacidad de colaboracion con administraciones, entidades culturales y partners turisticos.

## Propuesta de valor

- **Todo en un solo sitio:** mapa, lista y calendario sincronizados.
- **Mobile-first real:** interfaz pensada para uso diario en smartphone.
- **Escalable para producto:** arquitectura modular y preparada para evolucion comercial.
- **Accesible e inclusiva:** modo oscuro, alto contraste, texto grande y reduccion de animaciones.
- **Internacional:** sistema i18n con **10 idiomas** y carga modular.
- **Dato vivo:** eventos **actualizados dos veces por semana**.

## Caracteristicas principales

- **Exploracion geoespacial**
  - Mapa interactivo con `Leaflet`.
  - Cluster de marcadores para mantener claridad visual.
  - Popups enriquecidos con acciones rapidas.

- **Vistas complementarias**
  - Vista lista con filtros, ordenacion y densidad.
  - Vista calendario para navegacion por fechas.
  - Cambio de vista inmediato y consistente.

- **Personalizacion y utilidad**
  - Favoritos persistentes.
  - Panel de estadisticas con `Chart.js`.
  - Planificador de ruta para organizar visitas.
  - Heatmap para explorar concentracion de eventos.

- **Experiencia de producto**
  - PWA con soporte offline mediante `service worker`.
  - Interfaz responsive y optimizada para tactil.
  - Componentes visuales modernos (glassmorphism, microinteracciones).

- **Internacionalizacion y contenido**
  - Soporte en **10 idiomas**.
  - Arquitectura modular para ampliar idiomas sin penalizar la carga inicial.
  - Dataset de eventos con **actualizacion dos veces por semana**.

## 🗂️ Datos y scraper

```bash
cd scraper
pip install -r requirements.txt
python scraper.py             # actualiza data/eventos.json + data/stats.json
python scraper.py --dry-run   # no escribe nada
python scraper.py --limit 40  # muestra rápida
python -m pytest -q           # 33 tests offline (incluye las agendas municipales)
```

**Fuentes**

- `datos.madrid.es` — agenda cultural del Ayuntamiento (JSON-LD, ~1.000 registros
  de los que ~920 están vigentes). No requiere clave.
- Ticketmaster Discovery API — opcional, sólo si existe el secret
  `TICKETMASTER_KEY`; aporta salas de toda la Comunidad (~110 eventos).
- **Agendas municipales** (`scraper/sources_municipales.py`) — scraping HTML de
  seis ayuntamientos de la Comunidad de Madrid, sin claves:

  | Municipio | Web | Eventos |
  |---|---|---|
  | Móstoles | mostoles.es | ~70 |
  | Pozuelo de Alarcón | pozuelodealarcon.org | ~70 |
  | Getafe | cultura.getafe.es (WP REST + fichas) | ~35 |
  | Leganés | leganes.org | ~28 |
  | Rivas Vaciamadrid | rivasciudad.es | ~23 |
  | Aranjuez | aranjuez.es | ~8 |

  Cada fuente es independiente: si una cambia el HTML y devuelve 0 eventos, se
  registra en `stats.json` y el resto del run sigue adelante.
  Para añadir un municipio basta con escribir un `parse_*` que devuelva dicts
  con `nombre`, `fecha` (ISO), `url`, `lugar`, `descripcion`, `hora`,
  `fecha_fin`, `categoria_fuente` y registrarlo en `FUENTES` (con `paginas` y,
  si hace falta, `detalle` para abrir la ficha y sacar el lugar real).

**Qué hace bien el scraper v2**

- **Coordenadas**: usa las del feed; si faltan, resuelve por *venue* conocido,
  luego Nominatim (con caché versionada en `scraper/geocode_cache.json`) y, si
  no hay nada fiable, el centro del distrito/municipio marcando
  `coords_aprox: true`. Los resultados de Nominatim que caen fuera del término
  municipal pedido se descartan (evita que "Avenida de Europa, Pozuelo" acabe
  geocodificada en Getafe).
- **Zona**: sale del distrito oficial (21 distritos) o del municipio (40
  municipios de la Comunidad, con `MUNICIPIOS`/`ZONAS` en `config.py`) y se
  mapea a los nombres que espera el frontend. Nada de geocodificar para
  adivinar la zona. El campo `municipio` distingue Madrid capital del resto.
- **IDs estables**: `id` determinista a partir del `uid` de origen, así los
  favoritos y los enlaces compartidos sobreviven a cada actualización.
- **Deduplicación** por `uid` y por `nombre + fecha` (antes se deduplicaba sólo
  por nombre y se perdían repeticiones legítimas).
- **Datos vivos**: refresca precio, descripción y fechas de los eventos que
  siguen en la fuente; elimina "eventos zombi" que llevan >30 días sin aparecer.
- **Salvaguardas**: si una ejecución devuelve menos de 80 eventos o ninguna
  fuente responde, **no sobrescribe** el JSON (mejor datos viejos que una web
  vacía). La CI además valida el resultado antes de publicar.
- **Campos nuevos** en el JSON: `uid`, `hora`, `barrio`, `direccion`,
  `precio_desde`, `coords_aprox`, `en_curso`, `visto`.
- `data/stats.json`: metadatos de la última ejecución (totales por tipo/zona,
  fecha de generación). La web los usa para avisar si los datos tienen más de
  10 días.

**Automatización** — `.github/workflows/scraper.yml` corre lunes y jueves a las
06:00 UTC: tests → scraper → validación del JSON → commit y push de
`data/eventos.json`, `data/stats.json` y las dos cachés
(`scraper/geocode_cache.json` de Nominatim y `scraper/venue_cache.json` de
fichas de eventos), para que cada ejecución no vuelva a descargarlas.

## Stack tecnologico

**Frontend**
- HTML5, CSS3 modular, JavaScript (ES Modules)
- `Vite` para desarrollo y build
- `Leaflet` + `leaflet.markercluster`
- `Chart.js`
- `DOMPurify`
- `Font Awesome`

**Infra/Operacion**
- Despliegue estatico (GitHub Pages)
- Estructura preparada para pipeline de datos y automatizacion

## Arquitectura (alto nivel)

El proyecto se organiza en capas para mantener escalabilidad y mantenimiento:

- `index.html`: estructura principal de la app.
- `css/`: estilos separados por responsabilidades (`variables`, `layout`, `components`, `utilities`, `premium`, `mobile-ux`).
- `js/`: logica de aplicacion, estado, modulos y localizacion.
- `data/`: dataset de eventos.
- `sw.js`: capacidades PWA/offline.

Este enfoque permite iterar rapidamente en UI/UX sin comprometer rendimiento ni legibilidad del codigo.

## Instalacion y uso

```bash
npm install
npm run dev
```

Build de produccion:

```bash
npm run build
npm run preview
```

## Casos de uso

- **Usuario final:** encontrar planes por zona, fecha y tipo en segundos.
- **Turismo y ciudad:** facilitar acceso a oferta cultural para visitante internacional.
- **Instituciones/partners:** base digital para iniciativas de smart city y promocion local.

## CTA comercial

### Colaboracion abierta

Busco colaboraciones con:

- Ayuntamientos y organismos publicos que quieran modernizar su agenda cultural digital.
- Entidades de turismo, cultura y ocio interesadas en aumentar alcance e impacto.
- Partners tecnologicos para escalar el producto a nivel ciudad/region.

### Que ofrezco

- Producto funcional ya desplegado y demostrable.
- Base tecnica lista para pilotos institucionales.
- Rapidez de iteracion para adaptar branding, fuentes de datos y necesidades operativas.

### Contacto directo para partnership

Si quieres explorar un piloto, colaboracion o acuerdo de integracion:

- Email: [dlopeztostado09@gmail.com](mailto:dlopeztostado09@gmail.com)
- GitHub: [makaquinhojr](https://github.com/makaquinhojr)

## Roadmap sugerido

- Integraciones de ticketing y reserva.
- Recomendaciones personalizadas por comportamiento.
- Alertas geolocalizadas y notificaciones push avanzadas.
- Panel B2B para ayuntamientos, entidades y promotores.

## Diferenciales para "vender" el proyecto

- **Problema real y localizable** (ocio fragmentado en Madrid).
- **Producto visible y demostrable** con demo publica.
- **Calidad de ejecucion** en UX movil, rendimiento y accesibilidad.
- **Base tecnica solida** para evolucionar a SaaS, licenciamiento o partnership institucional.
- **Narrativa startup institucional**: innovacion de producto con aplicacion directa en sector publico.

## 📖 Documentación Técnica
Se ha elaborado un documento detallado que describe la arquitectura de 7 capas, el stack tecnológico y el flujo de datos del proyecto.

👉 **[Consultar Documentación Técnica (PDF)](./documentation/EventosMadrid_Documentacion_Tecnica%20mayo%202026-1.pdf)**

## Autor

**Diego SB**  
GitHub: [makaquinhojr](https://github.com/makaquinhojr)  
Contacto: [dlopeztostado09@gmail.com](mailto:dlopeztostado09@gmail.com)

## Licencia

Este proyecto se distribuye bajo licencia [MIT](LICENSE).
