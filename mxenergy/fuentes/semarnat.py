"""SEMARNAT: Gaceta Ecológica de la DGIRA (portal del SINAT).

La gaceta sale los jueves (y hay extraordinarias) en PDF, con número corrido:
«Publicación No. DGIRA/0062/26». Trae los proyectos que ingresan al procedimiento de
evaluación de impacto ambiental y los que se resuelven, en la DGIRA y en las oficinas
de los estados, con clave, promovente, municipio y un resumen de la obra, más las
consultas públicas y las reuniones públicas de información. Es la primera señal pública
de un proyecto nuevo.

El SINAT no tiene una página que liste las gacetas, así que se pide el número
siguiente al último leído: mientras no se publica, responde 404. Tampoco tiene
robots.txt. De cada gaceta solo se guarda lo del sector: lo deciden la letra de la
clave (E = energía) y los términos de `oficiales.semarnat` en config/reglas.yaml.

Lo que la gaceta no dice es el sentido de los resolutivos: trae la vigencia, o
«NO APLICA». Se cuenta tal cual, sin interpretarlo.
"""

from __future__ import annotations

import io
import re
import time
from collections.abc import Iterator
from datetime import date
from itertools import chain

from mxenergy import modelo, tiempo
from mxenergy.fuentes import Contexto, Fuente
from mxenergy.fuentes import oficial
from mxenergy.red import ErrorRed
from mxenergy.texto import capitalizar, oracion, recortar, sin_acentos

BASE = "https://sinat.semarnat.gob.mx:8443/Gacetas"
FUENTE = "SEMARNAT · Gaceta Ecológica"
DEPENDENCIA = "Secretaría de Medio Ambiente y Recursos Naturales"

_CLAVE = re.compile(r"^\d{2}[A-Z]{2}\d{4}[A-Z]{1,2}\d{3,4}$")
_CLAVE_UNIFICADA = re.compile(r"^\d{2}/[A-Z0-9]")       # «22/MA-0093/12/25», «30/IPW0261/12/25»; a veces sigue en el renglón de abajo
_FECHA = re.compile(r"^(\d{2})[/-]([A-Z]{3})[/-](\d{2})$")
_MES = {m[:3].upper(): i + 1 for i, m in enumerate(tiempo.MESES)}
_NUMERO = re.compile(r"Publicaci[óo]n No\. DGIRA/(\d{4})/(\d{2})")
_DIA = re.compile(r"Ciudad de M[ée]xico,? (?:a )?(\d{1,2})[º°]? de ([a-záéíóú]+) (?:de |del )?(\d{4})", re.I)
_ENCABEZADO = re.compile(r"^(?:AÑO [XVIL]+\b|Ciudad de M[ée]xico,? (?:a )?\d{1,2}[º°]? de )", re.I)
_PIE = re.compile(r"^(?:Avenida Ejército Nacional No|(?:Página )?\d+ de \d+$)", re.I)
_SECTOR = re.compile(r"^\d{2}[A-Z]{2}\d{4}([A-Z])")
# Un resumen de obra también puede traer «1) Perforación de dos pozos…» al inicio de un renglón.
_SECCION = re.compile(r"^\d\) ?(?=.*(?:INGRESADOS|RESOLUTIVOS|TR[ÁA]MITES UNIFICADOS|\bPEIA\b))")
_CONSULTA = "CONSULTAPUBLICADELPROYECTO"       # sin espacios: en versalitas salen «C ONSULTA P ÚBLICA»
_ERRATA = re.compile(r"^(FE DE ERRATAS?|DICE|DEBE DECIR):?$", re.I)
_COLUMNAS = {"ENTIDAD": "entidad", "MUNICIPIO": "municipio", "CVE": "clave", "CLAVE": "clave", "PROMOVENTE": "promovente",
             "PROYECTO": "proyecto", "MODALIDAD": "modalidad", "VIGENCIA": "vigencia"}


def url_gaceta(numero: int, anio: int) -> str:
    return f"{BASE}/archivos{anio}/gaceta_{numero:04d}-{anio % 100:02d}.pdf"


# El estudio y el resolutivo de cada trámite están en el mismo sitio, por su clave: carpeta del estado y año de ingreso.
DOCUMENTOS = "https://sinat.semarnat.gob.mx:8443/dgiraDocs/documentos"
CARPETAS = ("ags bc bcs camp coah col chis chih df dgo gto gro hgo jal mex mich mor nay nl oax pue qro qroo slp sin son tab tamp "
            "tlax ver yuc zac").split()                                    # en el orden de ESTADOS
REVISIONES = 13            # semanas que se busca un documento que todavía no está


def url_documento(clave: str, clase: str) -> str:
    """`clase`: «estudios» o «resolutivos»."""
    return f"{DOCUMENTOS}/{CARPETAS[int(clave[:2]) - 1]}/{clase}/{clave[4:8]}/{clave}.pdf"


# --- lectura del PDF ----------------------------------------------------------------

def _renglones(pagina) -> list[list[dict]]:
    """Palabras de la página agrupadas por renglón, de arriba abajo y de izquierda a derecha."""
    renglones: list[list[dict]] = []
    for p in sorted(pagina.extract_words(x_tolerance=1, y_tolerance=2), key=lambda w: (w["top"], w["x0"])):
        if renglones and abs(renglones[-1][0]["top"] - p["top"]) <= 2.5:
            renglones[-1].append(p)
        else:
            renglones.append([p])
    return [sorted(r, key=lambda w: w["x0"]) for r in renglones]


def _columnas(encabezado: list[dict], pagina) -> list[tuple[str, float, float]]:
    """Nombre y límites de cada columna. Los límites son los de las celdas del encabezado:
    rectángulos desde julio de 2026; antes, una línea debajo de cada una."""
    centro = lambda w: (w["x0"] + w["x1"]) / 2  # noqa: E731
    arriba = min(w["top"] for w in encabezado)
    celdas = [(r["x0"], r["x1"]) for r in pagina.rects + pagina.lines
              if r["x1"] - r["x0"] > 12 and arriba - 12 <= r["top"] <= arriba + 24]
    fuera, fechas = [], 0
    for i, w in enumerate(encabezado):
        nombre = _COLUMNAS.get(w["text"])
        if w["text"] == "PROYECTO" and i and encabezado[i - 1]["text"] in ("CVE", "CLAVE"):
            continue                                              # «CVE PROYECTO» es una sola columna
        if w["text"] == "FECHA":
            nombre, fechas = ("ingreso", "resolucion")[min(fechas, 1)], fechas + 1
        if w["text"] in ("No", "No."):
            nombre = "no"
        if nombre is None:
            continue
        contiene = [c for c in celdas if c[0] - 1 <= centro(w) <= c[1] + 1]
        if not contiene:
            return []
        x0, x1 = max(contiene, key=lambda c: c[1] - c[0])
        fuera.append((nombre, x0, x1))
    # Cada columna llega hasta donde empieza la siguiente: las celdas dejan huecos de un par de puntos.
    fuera.sort(key=lambda c: c[1])
    return [(n, x0, fuera[i + 1][1] if i + 1 < len(fuera) else x1 + 20) for i, (n, x0, x1) in enumerate(fuera)]


def _fecha(texto: str) -> str | None:
    m = _FECHA.match((texto or "").replace(" ", ""))
    if not m or m.group(2) not in _MES:
        return None
    anio = int(m.group(3))
    return date(2000 + anio if anio < 70 else 1900 + anio, _MES[m.group(2)], int(m.group(1))).isoformat()


def _tipo_seccion(titulo: str) -> tuple[str, str]:
    t = sin_acentos(titulo).upper()
    tipo = "resolutivo" if "RESOLUTIVO" in t else "ingreso"
    return tipo, "oficina" if "OFICINAS DE REPRESENTACION" in t else "dgira"


def leer_gaceta(contenido: bytes) -> dict:
    """{'numero', 'anio', 'fecha', 'proyectos': [...], 'consultas': [...], 'reuniones': [...], 'avisos': [...]}"""
    import pdfplumber

    g = {"numero": None, "anio": None, "fecha": None, "proyectos": [], "consultas": [], "reuniones": [], "avisos": []}
    seccion, columnas, fila, en_texto, leyendo_titulo = None, [], None, False, False
    consulta: dict | None = None
    sueltos: list[tuple[int, str]] = []                       # lo que no está en una tabla ni en una consulta
    siguiente = 1                                             # las filas de cada tabla van numeradas desde el 1
    errata = ""                                               # «Fe de erratas»: repite una fila de otra gaceta, mal y bien
    with pdfplumber.open(io.BytesIO(contenido)) as pdf:
        for n_pagina, pagina in enumerate(pdf.pages, 1):
            for renglon in _renglones(pagina):
                texto = " ".join(w["text"] for w in renglon)
                if g["numero"] is None and (m := _NUMERO.search(texto)):
                    g["numero"], g["anio"] = int(m.group(1)), 2000 + int(m.group(2))
                if g["fecha"] is None and (m := _DIA.search(texto)):
                    mes = sin_acentos(m.group(2)).lower()
                    if mes in tiempo.MESES:
                        g["fecha"] = date(int(m.group(3)), tiempo.MESES.index(mes) + 1, int(m.group(1)))
                if _PIE.match(texto):
                    break                                     # lo que sigue es la dirección y el número de página
                if _ENCABEZADO.match(texto) or _NUMERO.search(texto):
                    continue
                if texto.startswith("AVISO A PROMOVENTES"):
                    seccion = consulta = fila = None
                    continue
                if sin_acentos(texto).upper().replace(" ", "").startswith(_CONSULTA):
                    consulta = {"pagina": n_pagina, "renglones": [texto]}
                    g["consultas"].append(consulta)
                    seccion = fila = None
                    continue
                if _SECCION.match(texto):
                    seccion, columnas, fila, consulta = texto, [], None, None
                    leyendo_titulo, siguiente, errata = True, 1, ""
                    continue
                if consulta is not None:
                    consulta["renglones"].append(texto)
                    continue
                if seccion is None:
                    sueltos.append((n_pagina, texto))
                    continue
                if m := _ERRATA.match(texto):
                    errata, fila = m.group(1).lower(), None
                    continue
                palabras = {w["text"] for w in renglon}
                if {"ENTIDAD", "PROMOVENTE", "MODALIDAD"} <= palabras:
                    columnas, fila, leyendo_titulo = _columnas(renglon, pagina), None, False
                    if not columnas:
                        g["avisos"].append(f"No se reconocieron las columnas de la tabla en la página {n_pagina}")
                    continue
                if leyendo_titulo:
                    seccion += " " + texto
                    continue
                if not columnas:
                    continue
                por_columna: dict[str, list[str]] = {}
                for w in renglon:
                    x = (w["x0"] + w["x1"]) / 2
                    nombre = next((n for n, x0, x1 in columnas if x0 <= x < x1), columnas[-1][0] if x > columnas[-1][2] else "no")
                    por_columna.setdefault(nombre, []).append(w["text"])
                clave = "".join(por_columna.get("clave", []))
                if ("".join(por_columna.get("no", [])).isdigit() and por_columna.get("entidad")
                        and (_CLAVE.match(clave) or _CLAVE_UNIFICADA.match(clave))):
                    tipo, lugar = _tipo_seccion(seccion)
                    fila = {"tipo": tipo, "lugar": lugar, "pagina": n_pagina, "texto": [], "_c": por_columna}
                    if errata:
                        fila["corrige"] = True
                    else:
                        n = int("".join(por_columna["no"]))
                        if n != siguiente:
                            g["avisos"].append(f"Página {n_pagina}: después de la fila {siguiente - 1} viene la {n}")
                        siguiente = n + 1
                    if errata != "dice":
                        g["proyectos"].append(fila)
                    en_texto = False
                    continue
                if fila is None or texto == "-":
                    continue
                # El resumen de la obra empieza en el margen izquierdo, debajo de la columna «No».
                if en_texto or renglon[0]["x0"] < columnas[1][1] - 1:
                    en_texto = True
                    fila["texto"].append(texto)
                else:
                    for k, v in por_columna.items():
                        fila["_c"].setdefault(k, []).extend(v)
    for f in g["proyectos"]:
        c = {k: " ".join(v) for k, v in f.pop("_c").items()}
        f.update({"clave": (c.get("clave") or "").replace(" ", ""), "entidad": c.get("entidad", ""),
                  "municipio": c.get("municipio", ""), "promovente": c.get("promovente", ""),
                  "proyecto": c.get("proyecto", ""), "modalidad": " ".join(re.sub(r"[.\-]", " ", c.get("modalidad", "")).split()),
                  "ingreso": _fecha(c.get("ingreso", "")), "resolucion": _fecha(c.get("resolucion", "")),
                  "vigencia": c.get("vigencia", ""), "texto": " ".join(f["texto"])})
    hojas, g["consultas"] = g["consultas"], []
    for hoja in hojas:
        consulta = leer_consulta(hoja["renglones"])
        if consulta["clave"]:
            g["consultas"].append({"pagina": hoja["pagina"], **consulta})
        else:
            g["avisos"].append(f"La consulta pública de la página {hoja['pagina']} no trae la clave del proyecto")
    g["reuniones"] = leer_reuniones(sueltos)
    return g


ESTADOS = ("Aguascalientes", "Baja California", "Baja California Sur", "Campeche", "Coahuila", "Colima", "Chiapas", "Chihuahua",
           "Ciudad de México", "Durango", "Guanajuato", "Guerrero", "Hidalgo", "Jalisco", "México", "Michoacán", "Morelos", "Nayarit",
           "Nuevo León", "Oaxaca", "Puebla", "Querétaro", "Quintana Roo", "San Luis Potosí", "Sinaloa", "Sonora", "Tabasco",
           "Tamaulipas", "Tlaxcala", "Veracruz", "Yucatán", "Zacatecas")          # los dos primeros dígitos de la clave

_COMILLAS = re.compile(r"[“”„‟«»]|[‘’']{2}")
# Lo que va entre comillas; a veces falta la que cierra. Con una consulta de un nombre dentro de otro se queda el de adentro.
_NOMBRE = re.compile(r'(?=PROYECTO:? (DENOMINADO )?"\s*([^"]{4,}?)\s*(?:"|,? QUE SE (?:LOCALI|UBIC|PRETEND)))', re.I)
_SOLO_FORMULA = re.compile(r"^(?:LA )?MANIFESTACI[ÓO]N DE IMPACTO AMBIENTAL\b.*\bPROYECTO,?$", re.I)
_PROMOVIDO = re.compile(r"PROMOVID[OA] POR (?:LA EMPRESA |LA MORAL |LA |EL |LOS )?(?!REGISTRAD)(.+?)\s*(?:\(L[AO]S? PROMOVENTES?\))?[,.]*\s*"
                        r"(?:Y )?(?:REGISTRAD[OA]|AS[IÍ] ?MISMO|EN ESTE SENTIDO|QUE SE CELEBRAR[ÁA]|DE CONFORMIDAD|$)", re.I)
_CLAVE_SUELTA = re.compile(r"CLAVE (?:DEL? PROYECTO )?(\d{2}[A-Z]{2}\d{4}[A-Z]{1,2}\d{3,4})", re.I)
_MUNICIPIO = [re.compile(p, re.I) for p in (
    r"MUNICIPIOS? (?:DE )?(?!L )(.+?),? (?:EN |DEL )?(?:EL )?ESTADO DE ([^,.;]+)", r"MUNICIPIOS? DE ([^,.;]+)")]
_FECHA_LARGA = r"(\d{1,2})[º°]?(?: DE ([A-ZÁÉÍÓÚ]+))?(?: DEL? (\d{4}))?"
_PERIODO = re.compile(r"PER[IÍ]ODO DEL " + _FECHA_LARGA + r" AL " + _FECHA_LARGA, re.I)
_CELEBRA = re.compile(r"LLEVAR[ÁA] A CABO (?:EL )?(?:D[ÍI]A )?(?:[A-ZÁÉÍÓÚ]+,? )?(\d{1,2})[º°]? DE ([A-ZÁÉÍÓÚ]+) DEL? (\d{4})(?: EN (?:EL |LA )?\"\s*([^\"]+?)\s*\")?", re.I)


def _dia_largo(dia: str, mes: str | None, anio: str | None) -> str | None:
    m = sin_acentos(mes or "").lower()
    if m not in tiempo.MESES or not anio:
        return None
    return date(int(anio), tiempo.MESES.index(m) + 1, int(dia)).isoformat()


def _partidas(nombre: str) -> int:
    """Cuántas palabras salieron partidas: «D ESALADORA M ARINA»."""
    return len(re.findall(r"(?<!\w)[B-DF-HJ-NP-TV-XZ] (?=[A-ZÁÉÍÓÚÑ]{2})", nombre))


def estado_de(clave: str) -> str:
    """La clave de una MIA empieza con el número del estado: «03BS2026E0064»."""
    n = int(clave[:2]) if clave[:2].isdigit() else 0
    return ESTADOS[n - 1] if 0 < n <= len(ESTADOS) else ""


def _aviso(texto: str) -> dict:
    """Clave, nombre, promovente y lugar de un aviso escrito en prosa, en mayúsculas o en minúsculas."""
    t = _COMILLAS.sub('"', " ".join(texto.split()))
    m = _CLAVE_SUELTA.search(t)
    clave = m.group(1).upper() if m else ""
    inicio = t[:m.start() if m and m.start() < 2500 else 2500]       # después de la clave puede empezar otro aviso
    nombres = [(_partidas(m.group(2)), -len(m.group(2).split()), m.end(2), m.group(2)) for m in _NOMBRE.finditer(inicio)
               if not _SOLO_FORMULA.match(m.group(2))]
    nombre = min(nombres, default=(0, 0, 0, ""))              # el encabezado suele salir partido, y el cuerpo, pegado
    promovente = _PROMOVIDO.search(t[:2500])
    promovente = promovente.group(1).strip(" ,.;") if promovente else ""
    promovente += "." if re.search(r"\.\s?[A-Z]$", promovente) else ""
    tramo = re.split(r"\b(?:PROMOVID|REGISTRAD)[OA]\b", inicio[max((n[2] for n in nombres), default=0):], maxsplit=1, flags=re.I)[0]
    municipio = next((m for p in _MUNICIPIO if (m := p.search(tramo))), None)
    entidad = municipio.group(2) if municipio and municipio.re.groups > 1 else estado_de(clave)
    return {"clave": clave, "proyecto": nombre[3].strip(" ."), "promovente": "" if promovente.upper() in ("EL", "LA", "LOS") else promovente,
            "municipio": municipio.group(1).strip() if municipio else "", "entidad": entidad.strip(), "_texto": t}


def leer_consulta(renglones: list[str]) -> dict:
    """Los datos del aviso de consulta pública de un proyecto."""
    c = _aviso(" ".join(renglones))
    periodo = _PERIODO.search(c.pop("_texto"))
    desde = hasta = None
    if periodo:
        d1, m1, a1, d2, m2, a2 = periodo.groups()
        hasta = _dia_largo(d2, m2, a2 or a1)
        desde = _dia_largo(d1, m1 or m2, a1 or a2)
        if desde and hasta and desde > hasta and not a1:      # «del 18 de diciembre al 3 de febrero de 2027»
            desde = _dia_largo(d1, m1, str(int(a2) - 1))
    return {**c, "desde": desde, "hasta": hasta}


def leer_reuniones(renglones: list[tuple[int, str]]) -> list[dict]:
    """La convocatoria a una reunión pública de información (o su cambio de fecha): ocupa toda una gaceta extraordinaria."""
    texto = " ".join(t for _, t in renglones)
    if "REUNIONPUBLICADEINFORMACION" not in sin_acentos(texto).upper().replace(" ", ""):
        return []
    r = _aviso(texto)
    t = r.pop("_texto")
    if not r["proyecto"]:
        return []
    m = _CELEBRA.search(t)
    cambia = re.search(r"SE REPROGRAMA|SE CANCELA|SE DIFIERE|SE SUSPENDE|SE POSPONE", t, re.I)
    cambio = cambia.group(0).lower() if cambia else ""
    if cambio in ("se cancela", "se suspende"):
        m = None                                              # la fecha que diga es la de la reunión que ya no se hace
    return [{"pagina": renglones[0][0], **r, "dia": _dia_largo(*m.groups()[:3]) if m else None, "sede": (m.group(4) or "") if m else "", "cambio": cambio}]


# --- de la gaceta a la publicación ----------------------------------------------------

# «ELABORACIÓN DE LA MANIFESTACIÓN DE IMPACTO AMBIENTAL, EN SU MODALIDAD PARTICULAR DE LA…» no dice nada.
_RELLENO = re.compile(r"^(?:ELABORACI[ÓO]N DE LA )?(?:MANIFESTACI[ÓO]N DE IMPACTO AMBIENTAL|MIA)\b,?(?: (?:EN SU )?MODALIDAD (?:PARTICULAR|REGIONAL)\b,?)?"
                      r"(?: (?:DEL|DE|PARA)(?: LA| EL)?\b)?(?: PROYECTO\b)?(?: DENOMINADO\b)?:?\s*", re.I)
_UBICACION = re.compile(r",?\s*(?:(?:UBICAD[OA]|LOCALIZAD[OA]|A UBICARSE)S?\s+EN(?! LAS? (?:CENTRAL|SUBESTACI))|CON FOLIO DE ACUSE)\b.*$", re.I)
_OBRA = re.compile(r"^(?:[PM]\d{2}-[A-Z]{2,3}\d{0,2}:? )?(?:CONSTRU|OPERACI|INSTALACI|AMPLIACI|REHABILITACI|MODERNIZACI|SUMINISTRO|MANTENIMIENTO|"
                   r"DESARROLLO|CAMBIO DE USO|REFORZAMIENTO|INCREMENTO|AUMENTO)", re.I)
_MODALIDAD = {"MIA REGIONAL": "MIA regional", "MIA PARTICULAR": "MIA particular", "MIA REGIONAL CON RIESGO": "MIA regional con riesgo",
              "MIA PARTICULAR CON RIESGO": "MIA particular con riesgo", "INFORME PREVENTIVO": "informe preventivo",
              "TRÁMITE UNIFICADO A": "trámite unificado A", "TRÁMITE UNIFICADO B": "trámite unificado B"}


def nombre_proyecto(proyecto: str, propios: tuple[str, ...] = ()) -> str:
    """Nombre legible: sin la fórmula de la MIA ni la dirección, con mayúsculas normales."""
    s = " ".join((proyecto or "").split())
    corto = _UBICACION.sub("", _RELLENO.sub("", s)).strip(" .,;:")
    s = corto if len(corto) >= 8 else s.strip(" .")
    if _OBRA.match(s):
        s = re.sub(r"\(([^)]{3,30})\)", lambda m: f"({capitalizar(m.group(1).upper())})", oracion(s, propios))
    else:
        s = capitalizar(s)
    return recortar(s[:1].upper() + s[1:], 150)


# «Con fecha 9 de diciembre, la empresa X sometió al procedimiento… el proyecto denominado “Y”, que consiste en la…»
_ENTRADAS = [re.compile(p, re.I) for p in (
    r"^Con fecha (?:de )?\d.*?\bsometió al procedimiento de evaluación.*?\bel proyecto(?: denominado)? (?:[“\"][^”\"]+[”\"],? |[^,.;]+[,.;] )",
    r"^que tiene (?:como|por) (?:finalidad|objeto|objetivo) ",
    r"^Proyecto \S+ denominado [“\"][^”\"]+[”\"],?[^.]*\. ",
    r"^(?:Respecto al mismo, )?(?:que |el proyecto |la obra )?(?:consiste|consistirá)(?: estrictamente)? en (?:la |el |las |los |una? )?",
    r"^(?:que |el proyecto )(?:pretende|contempla|considera|comprende)(?: llevar a cabo)? (?:la |el |las |los |una? )?")]


def obra(texto: str, propios: tuple[str, ...] = ()) -> str:
    """El resumen de la obra sin las fórmulas con que empieza."""
    s = oracion(texto, propios)
    for patron in _ENTRADAS:
        corto = patron.sub("", s, count=1)
        if len(corto) >= 60:
            s = corto
    return s[:1].upper() + s[1:]


def lugar(municipio: str, entidad: str) -> str:
    return ", ".join(x for x in (capitalizar(municipio), capitalizar(entidad)) if x)


class FuenteSEMARNAT(Fuente):
    tipo = "semarnat"

    def __init__(self, cfg: dict | None = None):
        super().__init__(cfg)
        self.id = self.cfg.get("id", "semarnat_gaceta")
        self.nombre = self.cfg.get("nombre", FUENTE)
        self.prioridad = int(self.cfg.get("prioridad", 1))
        self.espera = float(self.cfg.get("espera", 1))
        self.historial = int(self.cfg.get("historial_por_corrida", 12))
        self.tope_documentos = int(self.cfg.get("documentos_por_corrida", 25))
        self.inicio = self.cfg.get("inicio") or {}           # {anio, numero}: una gaceta que ya existe
        self.conocidas: set[str] = set()                     # claves de los trámites que ya se guardaron
        self._bajadas = self._ilegibles = self.por_leer = 0

    def recolectar(self, ctx: Contexto) -> list[dict]:
        estado = oficial.empezar(ctx, "semarnat")
        leidas = estado.setdefault("leidas", {})             # año → número → fecha de la gaceta
        faltan = estado.setdefault("sin_publicar", {})       # huecos en la numeración: año → número → intentos
        self.conocidas = {i.split(":")[1] for i in ctx.existentes if i.startswith("semarnat:")}
        items: list[dict] = []
        # En enero todavía puede salir la última gaceta del año anterior.
        anios = ([ctx.hoy.year - 1] if ctx.hoy.month == 1 else []) + [ctx.hoy.year]
        nuevas = (self._nuevas(ctx, a, leidas.setdefault(str(a), {}), faltan.setdefault(str(a), {})) for a in anios)
        try:
            # Cada gaceta se guarda en cuanto se lee: si el sitio se cae a la mitad, solo falta lo que no se alcanzó a leer.
            for de_una in chain(chain.from_iterable(nuevas), self._historial(ctx, leidas, faltan)):
                items += de_una
        except ErrorRed as e:
            if not self._bajadas:
                raise
            self.avisos.append(f"Se interrumpió la lectura de la gaceta: {e}")
        else:
            if self._ilegibles and not self._bajadas:
                raise RuntimeError(f"No se pudo leer ninguna gaceta ({self.avisos[0]})")
            self._documentos(ctx, estado, items)
        oficial.guardar_estado(ctx, "semarnat", {k: {a: v for a, v in estado[k].items() if v} for k in ("leidas", "sin_publicar", "documentos", "revisados") if k in estado})
        ultima = max(((f, n, a) for a, x in leidas.items() for n, f in x.items() if f), default=None)
        self.detalles = {"gacetas_leidas": self._bajadas, "guardadas": len(items),
                         "ultima": f"DGIRA/{int(ultima[1]):04d}/{ultima[2][-2:]}" if ultima else None,
                         "ultima_fecha": ultima[0] if ultima else None,
                         "del_anio": len(leidas.get(str(ctx.hoy.year), {})), "por_leer": self.por_leer,
                         "con_documentos": len(estado.get("documentos", {}))}
        return items

    def _documentos(self, ctx: Contexto, estado: dict, nuevos: list[dict]) -> None:
        """Anota dónde está el estudio y el resolutivo de cada trámite, unos cuantos por corrida y los más recientes primero. Lo que
        aún no se publica se busca cada semana durante tres meses; si el sitio lo niega, no se insiste."""
        hay, revisados = estado.setdefault("documentos", {}), estado.setdefault("revisados", {})
        tramites: dict[str, dict] = {}
        for ident, item in [*ctx.existentes.items(), *((x["id"], x) for x in nuevos)]:
            tipo, clave, clase = [*ident.split(":"), "", ""][:3]
            if tipo == "semarnat" and _CLAVE.match(clave) and 1 <= int(clave[:2]) <= len(CARPETAS):
                t = tramites.setdefault(clave, {"clases": {"estudios"}, "fecha": ""})
                t["clases"] |= {"resolutivos"} if clase == "resolutivo" else set()
                t["fecha"] = max(t["fecha"], (item or {}).get("fecha") or "")
        pendientes = []
        for clave, t in tramites.items():
            r = revisados.get(clave, {})
            faltan = sorted(t["clases"] - set(hay.get(clave, {})) - set(r.get("negados", [])))
            hace_poco = r.get("visto") and (ctx.hoy - date.fromisoformat(r["visto"])).days < 7
            if faltan and not hace_poco and r.get("veces", 0) < REVISIONES:
                pendientes.append((clave, t["fecha"], faltan))
        pendientes.sort(key=lambda p: p[1], reverse=True)                  # los más recientes…
        pendientes.sort(key=lambda p: p[0] in revisados)                   # …y antes los que nunca se han buscado
        try:
            for clave, _, faltan in pendientes[:self.tope_documentos]:
                r = revisados.setdefault(clave, {})
                for clase in faltan:
                    time.sleep(self.espera)
                    esta = oficial.pdf_publicado(ctx, url_documento(clave, clase))
                    if esta:
                        hay.setdefault(clave, {})[clase] = url_documento(clave, clase)
                    elif esta is None:
                        r["negados"] = [*r.get("negados", []), clase]
                r["visto"], r["veces"] = ctx.hoy.isoformat(), r.get("veces", 0) + 1
        except ErrorRed as e:
            ctx.log.info("SEMARNAT: se interrumpió la búsqueda de estudios y resolutivos: %s", e)

    def _nuevas(self, ctx: Contexto, anio: int, leidas: dict, faltan: dict) -> Iterator[list[dict]]:
        """Las que siguen a la última leída. Tres números seguidos sin publicar: se acabó."""
        primera = not leidas
        n = max((int(x) for x in leidas), default=0) + 1
        if primera and int(self.inicio.get("anio", 0)) == anio:
            n = int(self.inicio["numero"])
        vacias: list[int] = []
        while len(vacias) < 3:
            g = self._leer(ctx, n, anio)
            if g is None:
                vacias.append(n)
            else:
                for x in vacias:                              # hueco entre dos gacetas publicadas
                    faltan.setdefault(str(x), 0)
                vacias = []
                leidas[str(n)] = g["fecha"].isoformat() if g["fecha"] else ""
                yield self._items(ctx, g, historial=primera and not ctx.fuentes_con_datos & {self.id})
            n += 1

    def _historial(self, ctx: Contexto, leidas: dict, faltan: dict) -> Iterator[list[dict]]:
        """Completa el año en curso hacia atrás, unas cuantas gacetas por corrida."""
        anio = str(ctx.hoy.year)
        hechas, huecos = leidas.get(anio, {}), faltan.setdefault(anio, {})
        ultimo = max((int(x) for x in hechas), default=0)
        pendientes = [n for n in range(1, ultimo) if str(n) not in hechas and huecos.get(str(n), 0) < 10]
        self.por_leer = max(0, len(pendientes) - self.historial)
        for n in pendientes[::-1][:self.historial]:
            g = self._leer(ctx, n, int(anio))
            if g is None:
                huecos[str(n)] = huecos.get(str(n), 0) + 1
                continue
            huecos.pop(str(n), None)
            hechas[str(n)] = g["fecha"].isoformat() if g["fecha"] else ""
            reciente = g["fecha"] is not None and (ctx.hoy - g["fecha"]).days <= 10
            yield self._items(ctx, g, historial=not reciente)

    def _leer(self, ctx: Contexto, numero: int, anio: int) -> dict | None:
        """La gaceta leída, o None si todavía no se publica o no se entiende: se vuelve a pedir en las corridas siguientes."""
        if self.espera:
            time.sleep(self.espera)
        url = url_gaceta(numero, anio)
        try:
            contenido = oficial.pedir(ctx, url).content
        except ErrorRed as e:
            if e.codigo == 404:
                return None
            raise
        if not contenido.startswith(b"%PDF"):
            return None
        nombre = f"DGIRA/{numero:04d}/{anio % 100:02d}"
        try:
            g = leer_gaceta(contenido)
        except Exception as e:  # noqa: BLE001 — un archivo dañado no detiene a los demás
            self._ilegibles += 1
            self.avisos.append(f"No se pudo leer la gaceta {nombre}: {type(e).__name__}: {e}"[:300])
            return None
        self._bajadas += 1
        g["url"], g["nombre"] = url, nombre
        g["numero"], g["anio"] = numero, anio
        if g["fecha"] is None:
            self.avisos.append(f"La gaceta {g['nombre']} no trae fecha legible")
        if not g["proyectos"] and not g["consultas"] and not g["reuniones"]:
            g["avisos"].append("no trajo proyectos, consultas ni reuniones (¿cambió el formato?)")
        self.avisos += [f"{g['nombre']}: {a}" for a in g["avisos"]]
        ctx.log.debug("Gaceta %s (%s): %d proyectos, %d consultas", g["nombre"], g["fecha"], len(g["proyectos"]), len(g["consultas"]))
        return g

    def _interesa(self, ctx: Contexto, p: dict) -> bool:
        reglas = ctx.reglas.oficial("semarnat")
        sector = _SECTOR.match(p["clave"])
        return (p["clave"] in self.conocidas or bool(sector and sector.group(1) in (reglas.datos.get("sectores") or []))
                or reglas.motivo(proyecto=p["proyecto"], promovente=p["promovente"], texto=p.get("texto")) is not None)

    def _items(self, ctx: Contexto, g: dict, historial: bool) -> list[dict]:
        fecha = g["fecha"] or ctx.hoy
        visible = oficial.fecha_visible(ctx, fecha, historial)
        items = []
        for p in (g["proyectos"] + [{**c, "tipo": "consulta", "lugar": "dgira"} for c in g["consultas"]]
                  + [{**r, "tipo": "reunion", "lugar": "dgira"} for r in g["reuniones"]]):
            if not self._interesa(ctx, p):
                continue
            if p["clave"]:
                self.conocidas.add(p["clave"])
            items.append(self._item(ctx, g, p, visible))
        if g["avisos"]:
            items.append(self._entera(ctx, g, visible))
        return items

    def _entera(self, ctx: Contexto, g: dict, visible: date) -> dict:
        """Una gaceta con partes que no se pudieron leer: se anuncia completa, para que nada pase en silencio."""
        item = oficial.nuevo(
            "semarnat", f"gaceta:revisar:{g['numero']:04d}-{g['anio'] % 100:02d}", titulo=f"Gaceta Ecológica {g['nombre']}: hay partes que no se pudieron leer",
            url=g["url"], fecha=visible, resumen=oficial.frase("Conviene abrirla completa", "Detalle: " + "; ".join(g["avisos"])), dependencia=DEPENDENCIA,
            sigla="SEMARNAT", fuente_id=self.id, fuente=self.nombre, tipo_doc="Gaceta", etiquetas=g["nombre"],
            datos={"gaceta": g["nombre"], "fecha_oficial": g["fecha"].isoformat() if g["fecha"] else None})
        return modelo.aplicar(item, oficial.clasificar(item, ctx.reglas))

    def _item(self, ctx: Contexto, g: dict, p: dict, visible: date) -> dict:
        nombre = nombre_proyecto(p["proyecto"], (p["municipio"], p["entidad"], p["promovente"]))
        donde, promovente = lugar(p["municipio"], p["entidad"]), capitalizar(p["promovente"])
        modalidad = _MODALIDAD.get(p.get("modalidad", ""), (p.get("modalidad") or "").lower())
        tipo_doc = {"ingreso": "Ingreso", "resolutivo": "Resolutivo", "consulta": "Consulta pública", "reunion": "Reunión pública"}[p["tipo"]]
        gaceta = f"Gaceta Ecológica {g['nombre']}, del {oficial.fecha_texto(g['fecha'])}" if g["fecha"] else f"Gaceta Ecológica {g['nombre']}"
        ficha = f"{modalidad[:1].upper() + modalidad[1:]}, clave {p['clave']}" if modalidad else f"Clave {p['clave']}" if p["clave"] else ""
        if p["tipo"] == "ingreso":
            titulo = f"{'Corrige los datos del ingreso' if p.get('corrige') else 'Ingresa'} a evaluación ambiental: {nombre}"
            detalle = obra(p["texto"], (p["municipio"], p["entidad"], p["proyecto"], p["promovente"]))
            ficha += f"; ingresó el {oficial.fecha_texto(p['ingreso'])}" if p["ingreso"] else ""
        elif p["tipo"] == "resolutivo":
            titulo = f"{'Corrige los datos del resolutivo de' if p.get('corrige') else 'Se resuelve'} la evaluación ambiental: {nombre}"
            vigencia = p["vigencia"].lower()
            detalle = "La gaceta no dice el sentido del resolutivo"
            detalle += ("; en vigencia pone «no aplica»" if vigencia == "no aplica" else f"; da una vigencia de {vigencia}" if vigencia else "")
            ficha += f"; ingresó el {oficial.fecha_texto(p['ingreso'])}" if p["ingreso"] else ""
            ficha += f" y se resolvió el {oficial.fecha_texto(p['resolucion'])}" if p["resolucion"] else ""
        elif p["tipo"] == "reunion":
            titulo = f"Reunión pública de información{', que ' + p['cambio'] if p['cambio'] else ''}: {nombre}"
            detalle = "Es parte de la consulta pública: la empresa explica el proyecto y cualquiera puede opinar"
            if p["dia"]:
                detalle = f"Se hace el {oficial.fecha_texto(p['dia'])}{' en ' + p['sede'] if p['sede'] else ''}. " + detalle
        else:
            titulo = f"Abre consulta pública: {nombre}"
            detalle = "Cualquier interesado puede ver el estudio y mandar observaciones"
            detalle += f" del {oficial.fecha_texto(p['desde'])} al {oficial.fecha_texto(p['hasta'])}" if p["desde"] and p["hasta"] else ""
        if donde:
            titulo += f" ({donde})"
        cola = oficial.frase(ficha, gaceta)
        resumen = oficial.frase(f"Promovente: {promovente}" if promovente else None, recortar(detalle, 1100 - len(cola)), cola)
        item = oficial.nuevo(
            "semarnat", f"{p['clave'] or 'sin-clave'}:{p['tipo']}:{g['numero']:04d}-{g['anio'] % 100:02d}", titulo=titulo,
            url=f"{g['url']}#page={p['pagina']}", fecha=visible, resumen=resumen, dependencia=DEPENDENCIA,
            sigla="SEMARNAT", fuente_id=self.id, fuente=self.nombre, tipo_doc=tipo_doc,
            etiquetas=" · ".join(filter(None, [p["clave"], g["nombre"]])),
            datos={"clave": p["clave"], "proyecto": nombre, "empresa": promovente, "municipio": capitalizar(p["municipio"]),
                   "estado": capitalizar(p["entidad"]), "lugar": p["lugar"], "gaceta": g["nombre"],
                   "fecha_oficial": g["fecha"].isoformat() if g["fecha"] else None, "ingreso": p.get("ingreso"),
                   "resolucion": p.get("resolucion"), "vigencia": p.get("vigencia"), "desde": p.get("desde"), "hasta": p.get("hasta"), "dia": p.get("dia")})
        return modelo.aplicar(item, oficial.clasificar(item, ctx.reglas))
