# Rama `datos`

La escribe la GitHub Action «Recolectar DOF y noticias» en cada corrida (un solo
commit, sin historial). **No editar a mano**: la siguiente corrida la reemplaza.

| Archivo | Contenido |
|---|---|
| `items.parquet` | Todas las publicaciones (DOF, CENACE, CNE, CFE, SEMARNAT, noticias y vigilancia del grupo) con su clasificación; en `datos`, lo propio de cada publicación de la CNE, la CFE y la SEMARNAT (JSON) |
| `meta.json` | Última actualización y totales (lo lee la app) |
| `estado.json` | Salud de cada fuente y cobertura del DOF por día |
| `oficiales.json` | Lo que ya se leyó de la CNE, la CFE y la SEMARNAT, los documentos de cada trámite ambiental y las actas de la CNE |
| `cache.json` | Fechas ya leídas de Energía Estratégica y Mexico Business News |
| `cotizaciones.json` | Cierres diarios de la acción CSIQ (sitio de inversionistas de Canadian Solar) |
| `avisos.json` | Avisos por correo enviados (alarmas del grupo Canadian Solar) |
| `ejecuciones.jsonl` | Una línea por corrida (las últimas 1,000) |
| `logs/` | Log completo de las últimas 40 corridas (`ultima.log` = la más reciente) |
