"""Ensayo temporal: corre las tres fuentes oficiales nuevas en una carpeta aparte, sin tocar la rama `datos`.

Se borra antes de unir la rama.
"""
import json
import pathlib
import sys

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))

import requests  # noqa: E402

from mxenergy.fuentes import oficial  # noqa: E402
from mxenergy.recolector import correr  # noqa: E402

SAL = pathlib.Path("muestras")
for vuelta in (1, 2):
    r = correr(SAL, solo=["cne", "cfe_scoee", "semarnat_gaceta"], usar_navegador=False)["registro"]
    print(vuelta, json.dumps({k: r[k] for k in ("segundos", "total", "agregados", "actualizados", "peticiones")}))

# ¿Se puede abrir la ficha de un procedimiento desde otra página, como la abre el propio portal (un formulario en otra pestaña)?
estado = json.loads((SAL / "oficiales.json").read_text(encoding="utf-8"))
p = (estado.get("cfe") or {}).get("procedimientos", {}).get("COEE-0025-2026") or {}
if p.get("id"):
    x = requests.post("https://scoee.cfe.mx/Portal/Procedure/Details", data={"id": p["id"]}, timeout=60, verify=oficial.certificados(),
                      headers={"User-Agent": oficial.AGENTE, "Origin": "null"})
    print("formulario suelto:", x.status_code, len(x.content), "COEE-0025-2026" in x.text)
