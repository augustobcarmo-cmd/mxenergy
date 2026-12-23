"""Muestras temporales: las gacetas de 2026 que faltan por leer y un anexo de SCOEE. No toca la rama `datos`.

Se borra antes de unir la rama.
"""
import pathlib
import sys
import time

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))

import requests  # noqa: E402

from mxenergy.fuentes import oficial, semarnat  # noqa: E402

SAL = pathlib.Path("muestras")
SAL.mkdir(exist_ok=True)
sesion = requests.Session()
sesion.headers["User-Agent"] = oficial.AGENTE
seguidas = 0
for n in list(range(1, 62)) + [63]:
    try:
        r = sesion.get(semarnat.url_gaceta(n, 2026), timeout=60, verify=oficial.certificados())
        print(n, r.status_code, len(r.content), r.headers.get("Last-Modified"), flush=True)
        seguidas = 0
        if r.ok and r.content.startswith(b"%PDF"):
            (SAL / f"gaceta_{n:04d}-26.pdf").write_bytes(r.content)
    except requests.RequestException as e:
        seguidas += 1
        print(n, type(e).__name__, flush=True)
        if seguidas == 4:
            break
    time.sleep(1)

for anexo in sys.argv[1:]:
    x = requests.get("https://scoee.cfe.mx/Portal/Procedure/GetAnexo", params={"id": anexo}, timeout=60, verify=oficial.certificados(),
                     headers={"User-Agent": oficial.AGENTE})
    print("anexo suelto:", anexo, x.status_code, len(x.content), x.headers.get("Content-Type"), x.headers.get("Content-Disposition"), x.content[:4])
