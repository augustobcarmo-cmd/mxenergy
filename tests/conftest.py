"""Red simulada y utilidades comunes: ninguna prueba sale a internet."""

from __future__ import annotations

import json
import logging
import re
import sys
from datetime import date, datetime, timedelta
from pathlib import Path

import pytest
import yaml

RAIZ = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(RAIZ))

from mxenergy import tiempo  # noqa: E402
from mxenergy.fuentes import Contexto  # noqa: E402
from mxenergy.red import ErrorRed  # noqa: E402
from mxenergy.reglas import Reglas  # noqa: E402
from mxenergy.vigilancia import Vigilancia  # noqa: E402

FIX = Path(__file__).resolve().parent / "fixtures"
HOY = date(2026, 11, 24)


def fixture(nombre: str) -> bytes:
    return (FIX / nombre).read_bytes()


class Respuesta:
    def __init__(self, contenido: bytes):
        self.content = contenido
        self.status_code = 200
        self.encoding = "utf-8"

    @property
    def text(self) -> str:
        return self.content.decode("utf-8")

    def json(self):
        return json.loads(self.content)


class RedFalsa:
    """Responde según una tabla URL → bytes | Exception | callable(url).

    Los formularios (POST) se responden con `post`: URL → callable(datos)."""

    def __init__(self, tabla: dict | None = None, por_defecto=None, post: dict | None = None):
        self.tabla = dict(tabla or {})
        self.tabla_post = dict(post or {})
        self.por_defecto = por_defecto
        self.peticiones = 0
        self.pedidas: list[str] = []

    def post(self, url: str, data: dict | None = None, **kw):
        self.peticiones += 1
        self.pedidas.append(f"POST {url}")
        r = self.tabla_post.get(url, self.por_defecto)
        if callable(r):
            r = r(dict(data or {}))
        if r is None:
            raise ErrorRed(f"HTTP 404 en {url}", 404)
        if isinstance(r, Exception):
            raise r
        if isinstance(r, str):
            r = r.encode("utf-8")
        return Respuesta(r)

    def get(self, url: str, verify: bool = True, **kw):
        self.peticiones += 1
        self.pedidas.append(url)
        r = self.tabla.get(url, self.por_defecto)
        if callable(r):
            r = r(url)
        if r is None:
            raise ErrorRed(f"HTTP 404 en {url}", 404)
        if isinstance(r, Exception):
            raise r
        if isinstance(r, str):
            r = r.encode("utf-8")
        return Respuesta(r)

    def contenido(self, url, **kw):
        return self.get(url, **kw).content

    def texto(self, url, **kw):
        return self.get(url, **kw).text

    def json(self, url, **kw):
        return self.get(url, **kw).json()


def tabla_sidof() -> dict:
    """SIDOF: el 23-11-2026 con notas; cualquier otro día, sin edición."""
    vacio = json.dumps({"messageCode": 200, "response": "OK", "NotasMatutinas": [],
                        "NotasVespertinas": [], "NotasExtraordinarias": []}).encode()
    notas = json.loads(fixture("sidof_notas.json"))
    tabla = {}
    base = "https://sidof.segob.gob.mx/dof/sidof"
    for i in range(0, 200):
        d = date(2026, 8, 1).toordinal() + i
        f = date.fromordinal(d)
        tabla[f"{base}/notas/{f:%d-%m-%Y}"] = vacio
    tabla[f"{base}/notas/23-11-2026"] = fixture("sidof_dia.json")
    for cod, html in notas.items():
        if cod.startswith("_"):
            continue
        tabla[f"{base}/notas/nota/{cod}"] = json.dumps(
            {"messageCode": 200, "Nota": {"codNota": int(cod), "cadenaContenido": html}}).encode()
    return tabla


def tabla_noticias() -> dict:
    ee = "https://www.energiaestrategica.com"
    return {
        "https://medio.example/feed/": fixture("feed.xml"),
        f"{ee}/energiaestrategica/es": fixture("ee_portada.html"),
        f"{ee}/es/notes/atlas-firma-ppa-en-mexico-con-baterias-de-prueba": fixture("ee_mexico.html"),
        f"{ee}/es/notes/chile-licita-baterias-de-prueba-en-el-norte": fixture("ee_chile.html"),
        f"{ee}/es/notes/nota-vieja-republicada-de-prueba": fixture("ee_vieja.html"),
        "https://mexicobusiness.news/energy": fixture("mbn_listado.html"),
        "https://mexicobusiness.news/energy/news/cfe-awards-transmission-works-test": fixture("mbn_articulo.html"),
    }


IR = "https://investors.canadiansolar.com"
URL_PRECIOS = f"{IR}/stock/historical-price-lookup"
URL_TEMA = ("https://news.google.com/topics/CAAqJAgKIh5DQkFTRUFvS0wyMHZNR2R0WW5JemVCSUNaVzRvQUFQAQ"
            "?hl=en-US&gl=US&ceid=US:en")


def semana_csiq(datos: dict) -> bytes:
    """El formulario de precios: devuelve la semana (lunes a viernes) de la fecha pedida."""
    campo = {k.rsplit("[", 1)[-1].rstrip("]"): v for k, v in datos.items() if "[date_" in k}
    d = date(int(campo["date_year"]), int(campo["date_month"]), int(campo["date_day"]))
    lunes = d - timedelta(days=d.weekday())
    ruta = FIX / f"csiq_semana_{lunes.isoformat()}.html"
    if ruta.exists():
        return ruta.read_bytes()
    base = fixture("csiq_historico.html").decode("utf-8")
    if lunes == date(2026, 11, 30):
        return base.encode("utf-8")
    return re.sub(r"<tbody>.*?</tbody>", "<tbody>\n</tbody>", base, flags=re.S).encode("utf-8")


URL_CENACE = "https://www.cenace.gob.mx/APSIM.aspx"


def tabla_vigilancia() -> dict:
    return {
        URL_CENACE: fixture("cenace_apsim.html"),
        f"{IR}/rss/news-releases.xml": fixture("csiq_comunicados.xml"),
        f"{IR}/rss/sec-filings.xml": fixture("csiq_sec.xml"),
        "https://csestorage.com/feed/": fixture("estorage_feed.xml"),
        URL_TEMA: fixture("gnoticias_tema.html"),
        "https://www.pv-tech.org/feed/": fixture("pvtech_feed.xml"),
        URL_PRECIOS: fixture("csiq_historico.html"),
    }


VIGILANCIA_PRUEBA = {
    "ventana_dias": 4, "ventana_inicial_dias": 30,
    "fuentes": [
        {"id": "csiq_comunicados", "nombre": "Canadian Solar · comunicados", "tipo": "rss",
         "url": f"{IR}/rss/news-releases.xml", "empresa": "Canadian Solar", "oficial": True,
         "paginar": False, "ventana_inicial_dias": 120},
        {"id": "csiq_sec", "nombre": "Canadian Solar · SEC", "tipo": "rss",
         "url": f"{IR}/rss/sec-filings.xml", "empresa": "Canadian Solar", "oficial": True,
         "paginar": False, "ventana_inicial_dias": 120},
        {"id": "estorage", "nombre": "e-STORAGE", "tipo": "rss", "url": "https://csestorage.com/feed/",
         "empresa": "e-STORAGE", "oficial": True, "ventana_inicial_dias": 120},
        {"id": "gnoticias_canadian_solar", "nombre": "Google Noticias · Canadian Solar",
         "tipo": "google_noticias", "url": URL_TEMA, "ventana_dias": 365, "ventana_inicial_dias": 365},
        {"id": "pv_tech", "nombre": "PV Tech", "tipo": "rss", "url": "https://www.pv-tech.org/feed/",
         "paginar": False},
    ],
    "cotizaciones": [
        {"simbolo": "CSIQ", "id": "cotizacion_csiq", "nombre": "Cotización CSIQ (Nasdaq)",
         "empresa": "Canadian Solar", "url": URL_PRECIOS, "semanas_historial": 6, "espera": 0},
    ],
}

CONFIG_PRUEBA = {
    "dof": {"activa": True, "inicio_historial": "2026-11-18", "dias_revision": 3,
            "max_dias_por_corrida": 10, "max_notas_por_corrida": 100, "descargas_simultaneas": 2},
    "noticias": {"ventana_dias": 4, "fuentes": [
        {"id": "energia_estrategica", "nombre": "Energía Estratégica", "tipo": "energia_estrategica",
         "prioridad": 1, "listados": [{"url": "https://www.energiaestrategica.com/es/articles/mexico",
                                       "region": "México"}]},
        {"id": "medio", "nombre": "Medio de prueba", "tipo": "rss", "url": "https://medio.example/feed/",
         "prioridad": 2},
        {"id": "mbn", "nombre": "Mexico Business News", "tipo": "mbn",
         "url": "https://mexicobusiness.news/energy", "prioridad": 2},
    ]},
    "cenace": {"activa": True, "id": "cenace_sim", "url": URL_CENACE, "ventana_dias": 60,
               "ventana_inicial_dias": 3650},
    "vigilancia": VIGILANCIA_PRUEBA,
    "alertas": {"dof": 2},
}


@pytest.fixture
def reglas() -> Reglas:
    return Reglas.cargar()


@pytest.fixture
def config(tmp_path) -> Path:
    ruta = tmp_path / "fuentes.yaml"
    ruta.write_text(yaml.safe_dump(CONFIG_PRUEBA, allow_unicode=True), encoding="utf-8")
    return ruta


@pytest.fixture
def vigilancia() -> Vigilancia:
    return Vigilancia.cargar()


@pytest.fixture
def red() -> RedFalsa:
    return RedFalsa({**tabla_sidof(), **tabla_noticias(), **tabla_vigilancia()},
                    post={URL_PRECIOS: semana_csiq})


def contexto(reglas: Reglas, red, existentes=None, estado=None, hoy: date = HOY,
             vigilancia: Vigilancia | None = None) -> Contexto:
    return Contexto(red=red, reglas=reglas, hoy=hoy,
                    ahora=datetime(hoy.year, hoy.month, hoy.day, 5, 17, tzinfo=tiempo.TZ),
                    estado=estado if estado is not None else {}, existentes=existentes or {},
                    ventana_desde=date(2026, 11, 21), log=logging.getLogger("prueba"),
                    usar_navegador=False, vigilancia=vigilancia)
