"""Ensayo temporal: corre las tres fuentes oficiales nuevas sobre una copia de los datos, sin tocar la rama `datos`.

Se borra antes de unir la rama.
"""
import json
import pathlib
import sys

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))

from mxenergy.fuentes import semarnat  # noqa: E402
from mxenergy.recolector import correr  # noqa: E402

inicial = semarnat.FuenteSEMARNAT.__init__


def con_todo(self, cfg=None):
    inicial(self, cfg)
    self.tope_documentos = 400            # en el ensayo, los estudios de todo el año de una vez


semarnat.FuenteSEMARNAT.__init__ = con_todo
for vuelta in (1, 2):
    r = correr(pathlib.Path("muestras"), solo=["cne", "cfe_scoee", "semarnat_gaceta"], usar_navegador=False)["registro"]
    print(vuelta, json.dumps({k: r[k] for k in ("segundos", "total", "agregados", "actualizados", "peticiones")}))
    e = json.loads(pathlib.Path("muestras/oficiales.json").read_text(encoding="utf-8"))["semarnat"]
    print("documentos", len(e.get("documentos", {})), "revisados", len(e.get("revisados", {})))
