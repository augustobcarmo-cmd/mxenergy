"""Ensayo temporal: corre las fuentes oficiales sobre una copia de los datos, sin tocar la rama `datos`.

Se borra antes de unir la rama.
"""
import json
import pathlib
import sys

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))

from mxenergy.recolector import correr  # noqa: E402

for vuelta in (1, 2, 3):
    r = correr(pathlib.Path("muestras"), solo=["dof", "cenace_sim", "cne", "cfe_scoee", "semarnat_gaceta"], usar_navegador=False)["registro"]
    print(vuelta, json.dumps({k: r[k] for k in ("segundos", "total", "agregados", "actualizados", "retirados", "peticiones")}))
    e = json.loads(pathlib.Path("muestras/oficiales.json").read_text(encoding="utf-8"))["semarnat"]
    print("documentos", len(e.get("documentos", {})), "revisados", len(e.get("revisados", {})))
