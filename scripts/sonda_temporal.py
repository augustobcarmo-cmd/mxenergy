"""Ensayo temporal: corre las tres fuentes oficiales nuevas sobre una copia de los datos, sin tocar la rama `datos`.

Se borra antes de unir la rama.
"""
import json
import pathlib
import sys

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))

from mxenergy.recolector import correr  # noqa: E402

for vuelta in (1, 2):
    r = correr(pathlib.Path("muestras"), solo=["cne", "cfe_scoee", "semarnat_gaceta"], usar_navegador=False)["registro"]
    print(vuelta, json.dumps({k: r[k] for k in ("segundos", "total", "agregados", "actualizados", "peticiones")}))
