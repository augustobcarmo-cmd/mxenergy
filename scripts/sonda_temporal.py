"""Sonda temporal: muestras reales de SCOEE y de la Gaceta Ecológica para construir los lectores.

Se borra antes de unir la rama. Todo lo que baja son publicaciones oficiales abiertas.
"""
import json
import pathlib
import re
import tempfile
import time

import certifi
import requests

UA = "Mozilla/5.0 (compatible; lector-publicaciones/1.0)"
CAB = {"User-Agent": UA, "Accept-Language": "es-MX,es;q=0.9"}
SAL = pathlib.Path("muestras")
SAL.mkdir(exist_ok=True)

with open(certifi.where(), encoding="utf-8") as a, open("config/certificados/intermedios.pem", encoding="utf-8") as b:
    paquete = tempfile.NamedTemporaryFile("w", suffix=".pem", delete=False)
    paquete.write(a.read() + "\n" + b.read())
    paquete.close()


def guardar(nombre, r):
    (SAL / nombre).write_bytes(r.content)
    print(f"{nombre:32} {r.status_code} {len(r.content):>9} {r.headers.get('content-type', '')[:40]}")


# --- SCOEE: la búsqueda de la propia página y el detalle de tres procedimientos
s = requests.Session()
s.headers.update(CAB)
B = "https://scoee.cfe.mx/Portal/"
r = s.get(B, timeout=(15, 60), verify=paquete.name)
guardar("scoee_portal.html", r)
if r.ok:
    m = re.search(r'id="__AjaxAntiForgeryForm".*?name="__RequestVerificationToken"[^>]*value="([^"]+)"', r.text, re.S)
    ficha = m.group(1) if m else ""
    print("token:", bool(ficha))
    time.sleep(2)
    datos = {"__RequestVerificationToken": ficha, "TipoProcedimientoClave": "", "TipoContratacionClave": "",
             "IdEntidadFederativa": "0", "Numero": "COEE-", "Descripcion": "",
             "EstadoProcedimientoContratacionClave": "0", "FechaPublicacion": "", "FechaPublicacionIni": "",
             "FechaPublicacionFin": "", "TestigoSocial": "0", "idCaracterProcedimiento": "0", "Modalidad": "0"}
    p = s.post(B + "Procedure/getProcBusqueda", data=datos, timeout=(15, 60), verify=paquete.name,
               headers={"X-Requested-With": "XMLHttpRequest", "Referer": B})
    guardar("scoee_lista.json", p)
    try:
        lista = p.json()
        print("procedimientos:", len(lista), json.dumps(lista[:1], ensure_ascii=False)[:500])
        for num in ("COEE-0040-2026", "COEE-0031-2026", "COEE-0025-2026"):
            fila = next((x for x in lista if (x.get("Numero") or "").strip() == num), None)
            if not fila:
                print("no está", num)
                continue
            time.sleep(3)
            d = s.post(B + "Procedure/Details", data={"id": fila["Id"]}, timeout=(15, 60),
                       verify=paquete.name, headers={"Referer": B})
            guardar(f"scoee_detalle_{num}.html", d)
    except ValueError:
        print("la búsqueda no devolvió JSON:", p.text[:300])

# --- SEMARNAT: ¿hay un índice de Gacetas? y las últimas
G = "https://sinat.semarnat.gob.mx:8443/"
for nombre, ruta in [("sinat_gacetas_indice.html", "Gacetas/"), ("sinat_raiz.html", "")] + [
        (f"gaceta_{n:04d}-26.pdf", f"Gacetas/archivos2026/gaceta_{n:04d}-26.pdf") for n in (58, 60, 61, 62, 63)]:
    time.sleep(3)
    try:
        r = requests.get(G + ruta, headers=CAB, timeout=(15, 90))
    except requests.RequestException as e:
        print(f"{nombre:32} FALLA {type(e).__name__}: {str(e)[:140]}")
        continue
    guardar(nombre, r)
