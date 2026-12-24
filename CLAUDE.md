# mxenergy — notas para trabajar en este repo

- Interfaz, mensajes, logs, reglas y documentación en **español** (México). Código y nombres en español.
- **Sin IA ni APIs de pago**: el filtro es `config/reglas.yaml`. No agregar llamadas a LLM.
- Toda la lógica de relevancia vive en `config/reglas.yaml` (DOF y noticias) y `config/vigilancia.yaml`
  (grupo Canadian Solar, competidores, mercado, alarmas y umbrales de la acción); el código solo la
  interpreta (`mxenergy/reglas.py`, `mxenergy/vigilancia.py`). Para un caso nuevo, primero un término o una
  exclusión en el YAML. En la CNE, la CFE y la SEMARNAT qué entra y con qué prioridad lo dice el bloque
  `oficiales` de `reglas.yaml`, por tipo de documento.
- CNE, CFE (SCOEE) y SEMARNAT (`mxenergy/fuentes/oficial.py` tiene lo común): lo ya leído va en `oficiales.json`; lo
  que sale tarde se guarda con la fecha de una síntesis que todavía no se ha leído (`fecha_visible`) y la fecha oficial
  va en `datos`; cada una tiene `MINUTOS` por corrida, para no dejar sin tiempo a los avisos del grupo. Piden con un
  cliente genérico, sin datos del proyecto. El orden del día de la CNE no dice qué se resolvió: nunca escribir «aprobó».
- Vigilancia del grupo: nunca debe volver a pasar que una noticia grave del grupo no llegue. Las alarmas
  (`alertas.alarma` o una caída diaria de la acción ≥ 8 %) se avisan por correo: la Action abre un issue con
  la etiqueta «alerta del grupo» que menciona a `avisos.mencionar`. No quitar ese paso sin reemplazo.
- Fuentes: respetar robots.txt y los términos de cada sitio. No usar la búsqueda ni el RSS de Google Noticias
  (su robots.txt los excluye; la página `/topics/` sí se permite), ni Bing News (uso personal), ni Stooq, la
  API de Yahoo o la de Nasdaq (robots.txt las excluye). Los precios salen del sitio de inversionistas. El registro de
  permisos y el de acuerdos de cne.gob.mx piden una comprobación contra robots: no se pasa ni se rodea. Tampoco la API de
  datos.gob.mx (`/api/` está excluida en su robots.txt).
- La app (`app.py`) solo lee la rama `datos`; el recolector (`scripts/recolectar.py`) solo escribe ahí.
  `mxenergy/vista.py`, `tiempo.py`, `texto.py`, `reglas.py` y `vigilancia.py` no deben importar nada pesado.
- Pruebas sin red: `python -m pytest` (fixtures en `tests/fixtures`, red simulada en `tests/conftest.py`).
  Toda función nueva de una fuente lleva su prueba con un fixture real recortado.
- La recolección real corre en GitHub Actions. El entorno de Claude llega a algunos sitios y a otros no (el SCOEE a veces le
  responde 403). Para validar un cambio de fuentes sin tocar los datos: en la rama, una Action temporal que corra
  `recolector.correr` sobre una copia de la rama `datos` y deje el resultado como artefacto; se borra antes de unir. Ya en
  `main`: corrida automática → revisar `logs/ultima.log` de la rama `datos`.
- `modelo.COLUMNAS` y `vista.py` los lee también Inteligencia MX (`panorama-generacion-mx/plataforma`), que construye con el
  `main` y la rama `datos` de aquí: un cambio en ellos se prueba también allá.
- Contexto del proyecto (Market Intelligence): documento `05_App_Digest_mxenergy.md` del proyecto.
