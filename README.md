# Síntesis diaria del sector energético · México

Se lee en **Inteligencia MX**, la plataforma única del proyecto (acceso con invitación), que toma de aquí las reglas y los datos.
La app de Streamlit (`app.py`) es la versión anterior y se va a apagar; el recolector y la rama `datos` siguen.

Lo que publican el **Diario Oficial de la Federación**, el **CENACE**, la **CNE**, la **CFE** y la **SEMARNAT**,
y la prensa especializada del sector energético, filtrado para el desarrollo de proyectos eléctricos y de
almacenamiento en México, más la **vigilancia del grupo Canadian Solar** (Canadian Solar, CSI Solar, Recurrent Energy, e-STORAGE), de sus competidores y del
mercado de módulos y baterías, con avisos por correo. Sin IA y sin costo de API: el filtro son reglas
legibles en [`config/reglas.yaml`](config/reglas.yaml) y [`config/vigilancia.yaml`](config/vigilancia.yaml).

## Qué trae cada edición

Una edición por día hábil. La del martes cubre el lunes; la del viernes, el jueves; **la del lunes, de
viernes a domingo**. La edición en curso se va llenando a lo largo del día.

- **📜 DOF** — todas las publicaciones del día (matutina, vespertina y extraordinaria, avisos incluidos),
  con las relevantes arriba, por prioridad, y el motivo de cada una («Dependencia: CNE», «Título:
  almacenamiento de energía», «Fracción arancelaria: 8541.43 módulos fotovoltaicos»). Las demás quedan en
  «Todas las publicaciones del DOF».
- **🏛️ CENACE · avisos del SIM** — el buzón de notificaciones del Área Pública del SIM (convocatorias y avisos al
  mercado, ≈1 al mes, que casi nunca pasan por el DOF), debajo del DOF; si no hubo ninguno, una línea con el último.
- **CNE** — los asuntos de electricidad del orden del día de cada sesión de su Comité Técnico (permisos de generación,
  modificaciones, terminaciones, centros de carga, tarifas y regulación), las actas de esas sesiones, los comunicados y el
  aviso de cada lista nueva de permisos otorgados. El orden del día dice qué se pide, no qué se resuelve.
- **CFE** — todos los procedimientos del portal SCOEE («COEE-0040-2026»): cuándo se abren, documentos, cambios de fecha,
  propuestas, fallo y conclusión. Una publicación por procedimiento y día.
- **SEMARNAT** — de la Gaceta Ecológica (sale los jueves), los proyectos de energía que ingresan a evaluación de impacto
  ambiental, los que se resuelven, las consultas y las reuniones públicas, con el estudio y el resolutivo cuando se publican.
- **⚡ Energía Estratégica** — la fuente principal: su sección México y los listados de portada,
  almacenamiento, fotovoltaica y eólica, separados en México y región.
- **📰 Otras fuentes** — Global Energy, Mexico Business News, PV Magazine México, Energía a Debate,
  Energy News MX y Energy21 (y lo que la prensa internacional publica sobre México). Lo que solo es de
  hidrocarburos va aparte.
- **🏢 Grupo Canadian Solar** — arriba de todo: las alarmas de los últimos 14 días, el último cierre de la
  acción y las notas del grupo del periodo (o el aviso de que no hubo ninguna).

## 🏢 Canadian Solar y mercado

Una pestaña propia con:

- **Cotización de CSIQ**: cierres diarios desde el sitio de inversionistas de Canadian Solar, con variaciones
  y gráfica. Una caída de 8 % o más en un día se guarda como noticia del grupo con alarma.
- **Noticias del grupo**: el tema «Canadian Solar» de Google Noticias (prensa financiera), la prensa del
  sector y las fuentes de siempre, más los **comunicados oficiales** de Canadian Solar (también sus documentos
  ante la SEC), Recurrent Energy y e-STORAGE.
- **Competidores** (JinkoSolar, LONGi, Trina, JA Solar, First Solar, Tesla, Fluence, Sungrow, BYD, CATL…) y
  **mercado de módulos y baterías** (precios y cadena, baterías, aranceles y comercio) con PV Tech,
  Energy-Storage.news, pv magazine, pv magazine USA, ESS News y TaiyangNews.

**Avisos por correo.** Si aparece una alarma del grupo (una nota con «chapter 11», «quiebra», «concurso
mercantil», «strategic alternatives»… o la caída fuerte de la acción), la corrida abre un
[issue](../../issues?q=label%3A%22alerta+del+grupo%22) con la etiqueta «alerta del grupo» que menciona a las
personas de `avisos.mencionar`: GitHub les manda el correo. Para recibirlos también: **Watch → Custom →
Issues** en este repositorio. Para probarlos: *Actions → Recolectar DOF y noticias → Run workflow* con
«probar_aviso».

Además: búsqueda en todo el historial (con exportación a Excel), estado de cada fuente y registro de
corridas.

## Cómo funciona

```
GitHub Action «Recolectar»  ──►  rama datos (items.parquet, estado, logs)  ──►  Inteligencia MX
 5:17 · 9:17 · 13:17 · 17:17 · 21:17 (CDMX)          un solo commit                lee la rama
```

| Pieza | Dónde |
|---|---|
| Recolector | `mxenergy/recolector.py`, fuentes en `mxenergy/fuentes/` |
| DOF | API del SIDOF (`sidof.segob.gob.mx`); si falla un día, el índice clásico de dof.gob.mx |
| CNE | `mxenergy/fuentes/cne.py`: páginas de gob.mx/cne. El registro de permisos de cne.gob.mx pide una comprobación contra robots: no se usa |
| CFE | `mxenergy/fuentes/cfe.py`: el portal SCOEE. Su cortafuegos rechaza de vez en cuando; se completa en la corrida siguiente |
| SEMARNAT | `mxenergy/fuentes/semarnat.py`: la gaceta en PDF, por su número, y los documentos de cada trámite en el SINAT |
| Energía Estratégica | listados con Chromium sin ventana (Playwright); cada nota se lee del HTML del servidor |
| Reglas del filtro | `config/reglas.yaml` (motor en `mxenergy/reglas.py`) |
| Vigilancia del grupo | `config/vigilancia.yaml` (motor en `mxenergy/vigilancia.py`; avisos en `mxenergy/avisos.py`) |
| Cotización y Google Noticias | `mxenergy/fuentes/cotizaciones.py`, `mxenergy/fuentes/google_noticias.py` |
| Fuentes | `config/fuentes.yaml` |
| App | `app.py` (+ `mxenergy/vista.py`) |
| Datos | rama [`datos`](../../tree/datos): `items.parquet`, `estado.json`, `oficiales.json`, `cotizaciones.json`, `avisos.json`, `ejecuciones.jsonl`, `logs/` |

**Nada se pierde en silencio.** Cada corrida deja su log completo en `logs/` de la rama `datos` y una línea
en `ejecuciones.jsonl`; la pestaña *Estado* de la app muestra la salud de cada fuente y qué días del DOF
están completos. Si el DOF falla dos corridas seguidas (o Energía Estratégica, la CNE o la SEMARNAT tres, o la CFE
diez), la corrida sale en rojo y GitHub manda un correo. El recolector completa solo los días del DOF que falten desde
`inicio_historial`. Una gaceta o un orden del día que no se puede leer se anuncia completo, para abrirlo a mano. Cada
portal tiene unos minutos por corrida: si va lento, lo que falta se lee en la siguiente y los demás no esperan.

## Cómo mejorarla

- **Algo importante no aparece o sobra algo** → editar [`config/reglas.yaml`](config/reglas.yaml) (términos
  por categoría, dependencias, exclusiones). Al guardar en `main`, una corrida reclasifica todo el historial.
- **La prioridad de un tipo de documento de la CNE, la CFE o la SEMARNAT** → el bloque `oficiales` del mismo archivo.
- **Otro competidor, otra empresa del grupo o una alarma nueva** → [`config/vigilancia.yaml`](config/vigilancia.yaml)
  (también quién recibe los avisos y los umbrales de la acción).
- **Agregar o apagar una fuente** → [`config/fuentes.yaml`](config/fuentes.yaml).
- **Volver a bajar el DOF de unos días** (por ejemplo, tras agregar términos que solo aparecen en el
  cuerpo) → *Actions → Recolectar DOF y noticias → Run workflow*, con «reprocesar_dof_dias».
- **Pruebas** (sin red): `pip install -r requirements-dev.txt && python -m pytest`.

## En local

```bash
pip install -r requirements-dev.txt
python -m playwright install chromium
python scripts/recolectar.py --datos datos_local          # una corrida completa
MXENERGY_DATOS=datos_local streamlit run app.py            # la app con esos datos
```

`scripts/migrar_sqlite.py` trajo las noticias de agosto a noviembre de 2026 de la versión local anterior
(con IA); el DOF se completó desde el SIDOF.
