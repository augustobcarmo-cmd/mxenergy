"""Sonda temporal: ¿qué fuentes oficiales responden desde GitHub Actions?

Una petición sencilla a cada una, con un nombre de cliente genérico. Se borra antes de unir la rama.
"""
import re
import tempfile

import certifi
import requests

UA = "Mozilla/5.0 (compatible; lector-publicaciones/1.0)"

with open(certifi.where(), encoding="utf-8") as a, open("config/certificados/intermedios.pem", encoding="utf-8") as b:
    paquete = tempfile.NamedTemporaryFile("w", suffix=".pem", delete=False)
    paquete.write(a.read() + "\n" + b.read())
    paquete.close()


def pedir(nombre, url, **kw):
    try:
        r = requests.get(url, headers={"User-Agent": UA, "Accept-Language": "es-MX,es;q=0.9"},
                         timeout=(15, 60), **kw)
    except requests.RequestException as e:
        print(f"{nombre:34} FALLA {type(e).__name__}: {str(e)[:160]}")
        return None
    print(f"{nombre:34} {r.status_code} {len(r.content):>9} {r.headers.get('content-type', '')[:40]} {r.content[:60]!r}")
    return r


pedir("gob.mx/cne documentos", "https://www.gob.mx/cne/archivo/documentos")
pedir("CNE sesión (PDF)", "https://www.gob.mx/cms/uploads/attachment/file/1122313/"
      "Sesi_n_Ordinaria_del_15_de_diciembre_de_2026.pdf")
pedir("datos.gob.mx electricidad", "https://www.datos.gob.mx/dataset/electricidad")
r = pedir("repodatos robots", "https://repodatos.atdt.gob.mx/robots.txt")
pedir("CNE permisos (CSV abierto)", "https://repodatos.atdt.gob.mx/api_update/cne/electricidad/ue_per_gen_sep26.csv")
r = pedir("SINAT robots", "https://sinat.semarnat.gob.mx:8443/robots.txt")
pedir("SINAT gaceta 0062-26", "https://sinat.semarnat.gob.mx:8443/Gacetas/archivos2026/gaceta_0062-26.pdf")
r = pedir("SCOEE portal", "https://scoee.cfe.mx/Portal/", verify=paquete.name)
if r is not None and r.ok:
    print("SCOEE: trae el formulario de búsqueda:", bool(re.search(r"__AjaxAntiForgeryForm", r.text)))
