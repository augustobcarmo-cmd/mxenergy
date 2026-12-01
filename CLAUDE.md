# mxenergy — notas para trabajar en este repo

- Interfaz, mensajes, logs, reglas y documentación en **español** (México). Código y nombres en español.
- **Sin IA ni APIs de pago**: el filtro es `config/reglas.yaml`. No agregar llamadas a LLM.
- Toda la lógica de relevancia vive en `config/reglas.yaml` (DOF y noticias) y `config/vigilancia.yaml`
  (grupo Canadian Solar, competidores, mercado, alarmas y umbrales de la acción); el código solo la
  interpreta (`mxenergy/reglas.py`, `mxenergy/vigilancia.py`). Para un caso nuevo, primero un término o una
  exclusión en el YAML.
- Vigilancia del grupo: nunca debe volver a pasar que una noticia grave del grupo no llegue. Las alarmas
  (`alertas.alarma` o una caída diaria de la acción ≥ 8 %) se avisan por correo: la Action abre un issue con
  la etiqueta «alerta del grupo» que menciona a `avisos.mencionar`. No quitar ese paso sin reemplazo.
- Fuentes: respetar robots.txt y los términos de cada sitio. No usar la búsqueda ni el RSS de Google Noticias
  (su robots.txt los excluye; la página `/topics/` sí se permite), ni Bing News (uso personal), ni Stooq, la
  API de Yahoo o la de Nasdaq (robots.txt las excluye). Los precios salen del sitio de inversionistas.
- La app (`app.py`) solo lee la rama `datos`; el recolector (`scripts/recolectar.py`) solo escribe ahí.
  `mxenergy/vista.py`, `tiempo.py`, `texto.py`, `reglas.py` y `vigilancia.py` no deben importar nada pesado.
- Pruebas sin red: `python -m pytest` (fixtures en `tests/fixtures`, red simulada en `tests/conftest.py`).
  Toda función nueva de una fuente lleva su prueba con un fixture real recortado.
- La recolección real corre en GitHub Actions (el entorno de Claude no llega a los sitios). Para validar
  un cambio de fuentes: push a `main` → corrida automática → revisar `logs/ultima.log` de la rama `datos`.
- Contexto del proyecto (Market Intelligence): documento `05_App_Digest_mxenergy.md` del proyecto.
