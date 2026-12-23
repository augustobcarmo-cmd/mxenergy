"""SEMARNAT: Gaceta Ecológica de la DGIRA (portal del SINAT).

La gaceta sale los jueves (y hay extraordinarias) en PDF, con número corrido:
«Publicación No. DGIRA/0062/26». Trae los proyectos que ingresan al procedimiento de
evaluación de impacto ambiental y los que se resuelven, en la DGIRA y en las oficinas
de los estados, con clave, promovente, municipio y un resumen de la obra, más las
consultas públicas. Es la primera señal pública de un proyecto nuevo.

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
from datetime import date

from mxenergy import modelo, tiempo
from mxenergy.fuentes import Contexto, Fuente
from mxenergy.fuentes import oficial
from mxenergy.red import ErrorRed
from mxenergy.texto import capitalizar, oracion, recortar, sin_acentos

BASE = "https://sinat.semarnat.gob.mx:8443/Gacetas"
FUENTE = "SEMARNAT · Gaceta Ecológica"
DEPENDENCIA = "Secretaría de Medio Ambiente y Recursos Naturales"

_CLAVE = re.compile(r"^\d{2}[A-Z]{2}\d{4}[A-Z]{1,2}\d{3,4}$")
_CLAVE_UNIFICADA = re.compile(r"^\d{2}/[A-Z0-9]+-")
_FECHA = re.compile(r"^(\d{2})/([A-Z]{3})/(\d{2})$")
_MES = {m[:3].upper(): i + 1 for i, m in enumerate(tiempo.MESES)}
_NUMERO = re.compile(r"Publicaci[óo]n No\. DGIRA/(\d{4})/(\d{2})")
_DIA = re.compile(r"Ciudad de M[ée]xico,? (\d{1,2}) de ([a-záéíóú]+) de (\d{4})", re.I)
_ENCABEZADO = re.compile(r"^(?:AÑO [XVIL]+\b|Ciudad de M[ée]xico,? \d{1,2} de )", re.I)
_PIE = re.compile(r"^(?:Avenida Ejército Nacional No|Página \d+ de \d+)", re.I)
_SECTOR = re.compile(r"^\d{2}[A-Z]{2}\d{4}([A-Z])")
_SECCION = re.compile(r"^\d\) ")
_CONSULTA = "CONSULTA PÚBLICA DEL PROYECTO"
_COLUMNAS = {"ENTIDAD": "entidad", "MUNICIPIO": "municipio", "CVE": "clave", "PROMOVENTE": "promovente",
             "PROYECTO": "proyecto", "MODALIDAD": "modalidad", "VIGENCIA": "vigencia"}


def url_gaceta(numero: int, anio: int) -> str:
    return f"{BASE}/archivos{anio}/gaceta_{numero:04d}-{anio % 100:02d}.pdf"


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
    """Nombre y límites de cada columna. Los límites son los de las celdas del encabezado."""
    centro = lambda w: (w["x0"] + w["x1"]) / 2  # noqa: E731
    arriba = min(w["top"] for w in encabezado)
    celdas = [(r["x0"], r["x1"]) for r in pagina.rects
              if r["x1"] - r["x0"] > 12 and arriba - 12 <= r["top"] <= arriba + 24]
    fuera, fechas = [], 0
    for i, w in enumerate(encabezado):
        nombre = _COLUMNAS.get(w["text"])
        if w["text"] == "PROYECTO" and i and encabezado[i - 1]["text"] == "CVE":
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
    """{'numero', 'anio', 'fecha', 'proyectos': [...], 'consultas': [...], 'avisos': [...]}"""
    import pdfplumber

    g = {"numero": None, "anio": None, "fecha": None, "proyectos": [], "consultas": [], "avisos": []}
    seccion, columnas, fila, en_texto, leyendo_titulo = None, [], None, False, False
    consulta: dict | None = None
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
                if texto.startswith(_CONSULTA):
                    consulta = {"pagina": n_pagina, "renglones": []}
                    g["consultas"].append(consulta)
                    seccion = fila = None
                    continue
                if _SECCION.match(texto):
                    seccion, columnas, fila, consulta = texto, [], None, None
                    leyendo_titulo = True
                    continue
                if consulta is not None:
                    consulta["renglones"].append(texto)
                    continue
                if seccion is None:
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
                  "proyecto": c.get("proyecto", ""), "modalidad": c.get("modalidad", ""),
                  "ingreso": _fecha(c.get("ingreso", "")), "resolucion": _fecha(c.get("resolucion", "")),
                  "vigencia": c.get("vigencia", ""), "texto": " ".join(f["texto"])})
    g["consultas"] = [c for c in (leer_consulta(x) for x in g["consultas"]) if c]
    return g


_FECHA_LARGA = r"(\d{1,2})[º°]? DE ([A-ZÁÉÍÓÚ]+)(?: DEL? (\d{4}))?"
_PERIODO = re.compile(r"PERIODO DEL " + _FECHA_LARGA + r" AL " + _FECHA_LARGA)
_LUGAR = re.compile(r"SE LOCALIZAR[ÁA] EN (?:EL|LOS) MUNICIPIOS?(?: DE)? (.+?),? (?:EN )?(?:EL )?ESTADO DE (.+?)(?:,| EL CUAL| PROMOVIDO| REGISTRADO|\.)")
_PROMOVIDO = re.compile(r"PROMOVID[OA] POR (?:LA EMPRESA |LA |EL )?(.+?),?\.? REGISTRAD[OA] CON LA CLAVE")
_CLAVE_CONSULTA = re.compile(r"CLAVE DE(?:L)? PROYECTO (\d{2}[A-Z]{2}\d{4}[A-Z]{1,2}\d{3,4})")


def _dia_largo(dia: str, mes: str, anio: str | None, por_defecto: str | None = None) -> str | None:
    m = sin_acentos(mes).lower()
    anio = anio or por_defecto
    if m not in tiempo.MESES or not anio:
        return None
    return date(int(anio), tiempo.MESES.index(m) + 1, int(dia)).isoformat()


def leer_consulta(consulta: dict) -> dict | None:
    """Los datos del aviso de consulta pública de un proyecto."""
    t = " ".join(" ".join(consulta["renglones"]).split())
    clave = _CLAVE_CONSULTA.search(t)
    nombre = re.match(r"[“\"«]?(.+?)[”\"»]?\s*DE CONFORMIDAD CON", t)
    if not clave or not nombre:
        return None
    lugar, promovente, periodo = _LUGAR.search(t), _PROMOVIDO.search(t), _PERIODO.search(t)
    desde = hasta = None
    if periodo:
        d1, m1, a1, d2, m2, a2 = periodo.groups()
        desde, hasta = _dia_largo(d1, m1, a1, a2), _dia_largo(d2, m2, a2, a1)
    return {"pagina": consulta["pagina"], "clave": clave.group(1), "proyecto": nombre.group(1).strip(" “”\"«»"),
            "municipio": lugar.group(1) if lugar else "", "entidad": lugar.group(2) if lugar else "",
            "promovente": promovente.group(1) if promovente else "", "desde": desde, "hasta": hasta}


# --- de la gaceta a la publicación ----------------------------------------------------

# «ELABORACIÓN DE LA MANIFESTACIÓN DE IMPACTO AMBIENTAL, EN SU MODALIDAD PARTICULAR DE LA…» no dice nada.
_RELLENO = re.compile(r"^(?:ELABORACI[ÓO]N DE LA )?(?:MANIFESTACI[ÓO]N DE IMPACTO AMBIENTAL|MIA)\b,?(?: (?:EN SU )?MODALIDAD (?:PARTICULAR|REGIONAL)\b,?)?"
                      r"(?: (?:DEL|DE|PARA)(?: LA| EL)?\b)?(?: PROYECTO\b)?(?: DENOMINADO\b)?:?\s*", re.I)
_UBICACION = re.compile(r",?\s*(?:UBICAD[OA]|LOCALIZAD[OA]|A UBICARSE)S?\s+EN\b.*$", re.I)
_OBRA = re.compile(r"^(?:CONSTRU|OPERACI|INSTALACI|AMPLIACI|REHABILITACI|MODERNIZACI|SUMINISTRO|MANTENIMIENTO|DESARROLLO|CAMBIO DE USO)", re.I)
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
        self.inicio = self.cfg.get("inicio") or {}           # {anio, numero}: una gaceta que ya existe

    def recolectar(self, ctx: Contexto) -> list[dict]:
        estado = oficial.leer_estado(ctx, "semarnat")
        leidas = estado.setdefault("leidas", {})             # año → número → fecha de la gaceta
        faltan = estado.setdefault("sin_publicar", {})       # huecos en la numeración: año → número → intentos
        self.conocidas = {i.split(":")[1] for i in ctx.existentes if i.startswith("semarnat:")}
        items: list[dict] = []
        self._bajadas = self.por_leer = 0
        try:
            # En enero todavía puede salir la última gaceta del año anterior.
            for anio in ([ctx.hoy.year - 1] if ctx.hoy.month == 1 else []) + [ctx.hoy.year]:
                items += self._nuevas(ctx, anio, leidas.setdefault(str(anio), {}), faltan.setdefault(str(anio), {}))
            items += self._historial(ctx, leidas, faltan)
        except ErrorRed as e:
            if not self._bajadas:
                raise
            self.avisos.append(f"Se interrumpió la lectura de la gaceta: {e}")
        oficial.guardar_estado(ctx, "semarnat", {k: {a: v for a, v in estado[k].items() if v} for k in ("leidas", "sin_publicar")})
        ultima = max(((f, n, a) for a, x in leidas.items() for n, f in x.items() if f), default=None)
        self.detalles = {"gacetas_leidas": self._bajadas, "guardadas": len(items),
                         "ultima": f"DGIRA/{int(ultima[1]):04d}/{ultima[2][-2:]}" if ultima else None,
                         "ultima_fecha": ultima[0] if ultima else None,
                         "del_anio": len(leidas.get(str(ctx.hoy.year), {})), "por_leer": self.por_leer}
        return items

    def _nuevas(self, ctx: Contexto, anio: int, leidas: dict, faltan: dict) -> list[dict]:
        """Las que siguen a la última leída. Tres números seguidos sin publicar: se acabó."""
        items, primera = [], not leidas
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
                items += self._items(ctx, g, historial=primera and not ctx.fuentes_con_datos & {self.id})
            n += 1
        return items

    def _historial(self, ctx: Contexto, leidas: dict, faltan: dict) -> list[dict]:
        """Completa el año en curso hacia atrás, unas cuantas gacetas por corrida."""
        anio = str(ctx.hoy.year)
        hechas, huecos = leidas.get(anio, {}), faltan.setdefault(anio, {})
        ultimo = max((int(x) for x in hechas), default=0)
        pendientes = [n for n in range(1, ultimo) if str(n) not in hechas and huecos.get(str(n), 0) < 10]
        items = []
        for n in pendientes[::-1][:self.historial]:
            g = self._leer(ctx, n, int(anio))
            if g is None:
                huecos[str(n)] = huecos.get(str(n), 0) + 1
                continue
            huecos.pop(str(n), None)
            hechas[str(n)] = g["fecha"].isoformat() if g["fecha"] else ""
            reciente = g["fecha"] is not None and (ctx.hoy - g["fecha"]).days <= 10
            items += self._items(ctx, g, historial=not reciente)
        self.por_leer = max(0, len(pendientes) - self.historial)
        return items

    def _leer(self, ctx: Contexto, numero: int, anio: int) -> dict | None:
        """La gaceta leída, o None si todavía no se publica."""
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
        self._bajadas += 1
        g = leer_gaceta(contenido)
        g["url"] = url
        g["nombre"] = f"DGIRA/{numero:04d}/{anio % 100:02d}"
        g["numero"], g["anio"] = numero, anio
        if g["fecha"] is None:
            self.avisos.append(f"La gaceta {g['nombre']} no trae fecha legible")
        self.avisos += [f"{g['nombre']}: {a}" for a in g["avisos"]]
        if not g["proyectos"] and not g["consultas"]:
            self.avisos.append(f"La gaceta {g['nombre']} no trajo proyectos ni consultas (¿cambió el formato?)")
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
        for p in g["proyectos"] + [{**c, "tipo": "consulta", "lugar": "dgira"} for c in g["consultas"]]:
            if not self._interesa(ctx, p):
                continue
            self.conocidas.add(p["clave"])
            items.append(self._item(ctx, g, p, visible))
        return items

    def _item(self, ctx: Contexto, g: dict, p: dict, visible: date) -> dict:
        nombre = nombre_proyecto(p["proyecto"], (p["municipio"], p["entidad"], p["promovente"]))
        donde, promovente = lugar(p["municipio"], p["entidad"]), capitalizar(p["promovente"])
        modalidad = _MODALIDAD.get(p.get("modalidad", ""), (p.get("modalidad") or "").lower())
        tipo_doc = {"ingreso": "Ingreso", "resolutivo": "Resolutivo", "consulta": "Consulta pública"}[p["tipo"]]
        gaceta = f"Gaceta Ecológica {g['nombre']}, del {oficial.fecha_texto(g['fecha'])}" if g["fecha"] else f"Gaceta Ecológica {g['nombre']}"
        ficha = f"{modalidad[:1].upper() + modalidad[1:]}, clave {p['clave']}" if modalidad else f"Clave {p['clave']}"
        if p["tipo"] == "ingreso":
            titulo = f"Ingresa a evaluación ambiental: {nombre}"
            detalle = obra(p["texto"], (p["municipio"], p["entidad"], p["proyecto"], p["promovente"]))
            ficha += f"; ingresó el {oficial.fecha_texto(p['ingreso'])}" if p["ingreso"] else ""
        elif p["tipo"] == "resolutivo":
            titulo = f"Se resuelve la evaluación ambiental: {nombre}"
            vigencia = p["vigencia"].lower()
            detalle = "La gaceta no dice el sentido del resolutivo"
            detalle += ("; en vigencia pone «no aplica»" if vigencia == "no aplica" else f"; da una vigencia de {vigencia}" if vigencia else "")
            ficha += f"; ingresó el {oficial.fecha_texto(p['ingreso'])}" if p["ingreso"] else ""
            ficha += f" y se resolvió el {oficial.fecha_texto(p['resolucion'])}" if p["resolucion"] else ""
        else:
            titulo = f"Abre consulta pública: {nombre}"
            detalle = "Cualquier interesado puede ver el estudio y mandar observaciones"
            detalle += f" del {oficial.fecha_texto(p['desde'])} al {oficial.fecha_texto(p['hasta'])}" if p["desde"] and p["hasta"] else ""
        if donde:
            titulo += f" ({donde})"
        cola = oficial.frase(ficha, gaceta)
        resumen = oficial.frase(f"Promovente: {promovente}" if promovente else None, recortar(detalle, 1100 - len(cola)), cola)
        item = oficial.nuevo(
            "semarnat", f"{p['clave']}:{p['tipo']}:{g['numero']:04d}-{g['anio'] % 100:02d}", titulo=titulo,
            url=f"{g['url']}#page={p['pagina']}", fecha=visible, resumen=resumen, dependencia=DEPENDENCIA,
            sigla="SEMARNAT", fuente_id=self.id, fuente=self.nombre, tipo_doc=tipo_doc,
            etiquetas=f"{p['clave']} · {g['nombre']}",
            datos={"clave": p["clave"], "proyecto": nombre, "empresa": promovente, "municipio": capitalizar(p["municipio"]),
                   "estado": capitalizar(p["entidad"]), "lugar": p["lugar"], "gaceta": g["nombre"],
                   "fecha_oficial": g["fecha"].isoformat() if g["fecha"] else None, "ingreso": p.get("ingreso"),
                   "resolucion": p.get("resolucion"), "vigencia": p.get("vigencia"), "desde": p.get("desde"), "hasta": p.get("hasta")})
        return modelo.aplicar(item, oficial.clasificar(item, ctx.reglas))
