"""Consulta temporal: cómo se abren desde un navegador la ficha de SCOEE y los documentos de cada MIA. Se borra antes de unir la rama."""
import json
import pathlib
import sys
import time

import requests

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))

AGENTE = "Mozilla/5.0 (compatible; lector-publicaciones/1.0)"
from mxenergy.fuentes.oficial import certificados  # noqa: E402

s = requests.Session()
s.headers["User-Agent"] = AGENTE


def pedir(metodo, url, **kw):
    try:
        r = s.request(metodo, url, timeout=30, verify=certificados(), stream=True, **kw)
        cuerpo = r.raw.read(8) if metodo == "GET" else b""
        largo = r.headers.get("Content-Range", r.headers.get("Content-Length", ""))
        r.close()
        return r.status_code, r.headers.get("Content-Type", ""), largo, cuerpo[:5]
    except requests.RequestException as e:
        return (type(e).__name__,)


# 1. La ficha, como la abriría un formulario de otro sitio con rel="noreferrer".
for origen in ({"Origin": "null", "Sec-Fetch-Site": "cross-site", "Sec-Fetch-Mode": "navigate", "Sec-Fetch-Dest": "document"}, {}):
    r = s.post("https://scoee.cfe.mx/Portal/Procedure/Details", data={"id": 149}, headers=origen, timeout=30, verify=certificados())
    print("ficha", bool(origen), r.status_code, len(r.content), "COEE-0025-2026" in r.text, flush=True)
    time.sleep(2)

# 2. Los documentos de la SEMARNAT, por clave.
print("robots", s.get("https://sinat.semarnat.gob.mx:8443/robots.txt", timeout=30, verify=certificados()).status_code, flush=True)
CARPETA = {"AG": "ags", "BC": "bc", "BS": "bcs", "CA": "camp", "CH": "chis", "CI": "chih", "CL": "col", "CO": "coah", "DU": "dgo", "EM": "mex", "GU": "gto", "HI": "hgo", "JA": "jal",
           "MI": "mich", "MO": "mor", "NL": "nl", "OA": "oax", "PU": "pue", "QE": "qro", "QR": "qroo", "SI": "sin", "SL": "slp", "SO": "son", "TA": "tab", "TM": "tamp", "TX": "tlax",
           "VE": "ver", "YU": "yuc", "ZA": "zac"}
MUESTRA = json.loads('''[["AG", "resuelto", "01AG2025E0027"], ["AG", "ingreso", "01AG2026E0028"], ["BC", "resuelto", "02BC2021E0010"], ["BC", "ingreso", "02BC2026ED099"], ["BS", "resuelto", "03BS2025E0008"], ["BS", "ingreso", "03BS2026E0058"], ["CA", "resuelto", "04CA2026E0003"], ["CA", "ingreso", "04CA2026ED021"], ["CH", "resuelto", "07CH2022EW019"], ["CI", "resuelto", "08CI2019E0061"], ["CI", "ingreso", "08CI2026E0064"], ["CL", "resuelto", "06CL2021E0019"], ["CO", "resuelto", "05CO2020E0002"], ["CO", "ingreso", "05CO2026E0041"], ["DU", "resuelto", "10DU2024E0006"], ["DU", "ingreso", "10DU2026E0013"], ["EM", "resuelto", "15EM2024E0075"], ["EM", "ingreso", "15EM2026E0197"], ["GU", "resuelto", "11GU2025E0021"], ["GU", "ingreso", "11GU2026E0055"], ["HI", "resuelto", "13HI2025E0096"], ["HI", "ingreso", "13HI2026E0031"], ["JA", "resuelto", "14JA2025E0152"], ["JA", "ingreso", "14JA2026E0112"], ["MI", "resuelto", "16MI2024E0076"], ["MI", "ingreso", "16MI2026H0100"], ["MO", "ingreso", "17MO2026E0017"], ["NL", "resuelto", "19NL2024E0030"], ["NL", "ingreso", "19NL2026ED087"], ["OA", "resuelto", "20OA2026E0003"], ["OA", "ingreso", "20OA2026E0003"], ["PU", "resuelto", "21PU2026E0057"], ["PU", "ingreso", "21PU2026E0263"], ["QE", "resuelto", "22QE2026ED016"], ["QE", "ingreso", "22QE2026E0043"], ["QR", "resuelto", "23QR2026TD019"], ["QR", "ingreso", "23QR2026TD047"], ["SI", "resuelto", "25SI2025E0031"], ["SI", "ingreso", "25SI2026E0029"], ["SL", "resuelto", "24SL2024E0018"], ["SL", "ingreso", "24SL2026E0021"], ["SO", "resuelto", "26SO2024E0026"], ["SO", "ingreso", "26SO2026E0137"], ["TA", "ingreso", "27TA2026E0031"], ["TM", "resuelto", "28TM2025E0008"], ["TM", "ingreso", "28TM2026E0083"], ["TX", "resuelto", "29TX2019E0037"], ["TX", "ingreso", "29TX2026E0018"], ["VE", "resuelto", "30VE2023E0098"], ["VE", "ingreso", "30VE2026E0070"], ["YU", "resuelto", "31YU2022E0050"], ["YU", "ingreso", "31YU2026E0052"], ["ZA", "resuelto", "32ZA2025E0014"], ["ZA", "ingreso", "32ZA2026E0022"]]''')
for estado, tipo, clave in MUESTRA:
    for clase in (("resolutivos", "estudios") if tipo == "resuelto" else ("estudios", "resumenes")):
        url = f"https://sinat.semarnat.gob.mx:8443/dgiraDocs/documentos/{CARPETA[estado]}/{clase}/{clave[4:8]}/{clave}.pdf"
        print(estado, tipo, clave, clase, *pedir("GET", url, headers={"Range": "bytes=0-7"}), flush=True)
        time.sleep(1)
