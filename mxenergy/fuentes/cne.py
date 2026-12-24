"""CNE: sesiones del Comité Técnico, comunicados, documentos y listas de permisos.

El registro de permisos (cne.gob.mx/Permisos) y el de acuerdos piden pasar una
verificación antirrobots en cada visita: el recolector no la pasa ni la rodea. Lo que
sí publica la CNE para cualquiera, y se lee aquí, está en gob.mx/cne:

- **Sesiones.** Cada mes tiene una página («Sesión del mes de Diciembre de 2026») con un
  PDF por sesión: el orden del día, con cada solicitud de permiso, migración,
  modificación o terminación, quién la presenta y el número de permiso. Es una lista de
  temas, no de resultados: aquí nunca se escribe que algo «se aprobó». La página del mes
  no cambia de fecha cuando le agregan un PDF, así que se vuelve a abrir en cada corrida.
- **Actas**, que sí dicen qué se resolvió: salen meses después, escaneadas, y se agregan
  a la página de su mes (que a veces nace vacía). Se revisan una vez al día durante un año.
- **Comunicados y documentos** (convocatorias, resultados): los que hablan de
  electricidad, según `oficiales.cne.filtro.publicacion` en config/reglas.yaml.
- **Listas de permisos otorgados**, que salen cada mes en datos.gob.mx: se avisa cuando
  aparece una nueva. El archivo no se descarga (el servidor lo niega a los programas).
"""

from __future__ import annotations

import hashlib
import io
import re
import time
from datetime import date, timedelta
from html import unescape
from urllib.parse import urljoin

from mxenergy import modelo, tiempo
from mxenergy.fuentes import Contexto, Fuente
from mxenergy.fuentes import oficial
from mxenergy.red import ErrorRed
from mxenergy.texto import empresa, html_a_texto, normalizar, oracion, recortar, sin_acentos

SITIO = "https://www.gob.mx"
DATOS_ABIERTOS = "https://www.datos.gob.mx/dataset/electricidad"
FUENTE = "CNE"
DEPENDENCIA = "Comisión Nacional de Energía"

_MES_SESION = re.compile(r"^Sesi[óo]n(?:es)? del mes de ([a-záéíóú]+) (?:de |del )?(\d{4})", re.I)
_MES_ACTA = re.compile(r"^Actas? de las? sesi[óo]n(?:es)? del mes de ", re.I)
_ACTA = re.compile(r"ACT[\W_]*(\d+)[\W_]*S([OE])[\W_]*(\d{4})", re.I)             # «CNE-ACT-6.SO-2026.pdf», «CNE_ACT_8.SO_2025.pdf»
_SESION = re.compile(r"(\d+)\s*(?:[ªa°º.]|er|da|ra|ta|va)*\s+Sesi[óo]n (Ordinaria|Extraordinaria) del (\d{1,2})[º°]? de ([a-záéíóú]+) (?:de |del )?(\d{4})", re.I)
_MATERIA = re.compile(r"^Temas? en Materia (?:de )?(.+?)\.?$", re.I)
_TEMA = re.compile(r"^([IVXLC]+)\.\s+(\S.*)$")
_PUNTO = re.compile(r"^(\d{1,2})\.\s+(\S.*)$")
_PIE = re.compile(r"^(?:P[áa]gina \d+ de \d+|Avenida Insurgentes|(?:https?://)?www\.gob\.mx/cne|Comit[ée] T[ée]cnico de la|Orden del D[íi]a$)", re.I)
_PERMISO = re.compile(r"\b(?:CNE/|CRE/)?E/\d+/?[A-Z]+(?:/[A-Z]+)*/\d{2,4}\b")
# Dónde termina el nombre de quien presenta la solicitud.
_CORTE = (r"(?=,?\s+(?:para (?:su|la|el|un|una|prestar|realizar|que)|respecto (?:al?|del?)|con relación al?|en la figura|en representación|por un permiso|"
          r"relacionad[oa]|a ubicarse|en contra)\b|,\s+(?:en|del?|el|la|entre)\s|[.;:]?$)")
_EMPRESA = [re.compile(p, re.I) for p in (
    r"presentad[oa]s? por (?:el |la )?(.+?)" + _CORTE,
    r"(?:revocación|sanción|terminación|caducidad) a (.+?)" + _CORTE,
    r"resolver a (.+?)" + _CORTE,
    r"promovid[oa]s? por (.+?)" + _CORTE)]
_REPRESENTA = re.compile(r"en representación de (.+?)" + _CORTE, re.I)
_CENTRAL = re.compile(r"(?:para (?:su|la) )(?:central(?: el[ée]ctrica)?|proyecto|planta|parque)(?: denominad[oa])? (.+?)(?:,|\.$|$| respecto| en la figura)", re.I)
_FIGURA = re.compile(r"en la figura de (.+?)(?:\.|,|$)", re.I)
_DE_CONTENIDO = ("Regulación", "Tarifas")     # en estos importa lo que se pide, no quién lo pide
_LISTA = re.compile(r"Lista de permisos otorgados de (generación de energía eléctrica|suministro eléctrico) \(actualización a ([a-záéíóú]+) de (\d{4})\)", re.I)


def romano(s: str) -> int:
    valores = {"I": 1, "V": 5, "X": 10, "L": 50, "C": 100}
    n = 0
    for i, c in enumerate(s):
        v = valores[c]
        n += -v if i + 1 < len(s) and valores[s[i + 1]] > v else v
    return n


def _mes(nombre: str) -> int | None:
    n = sin_acentos(nombre).lower()
    return tiempo.MESES.index(n) + 1 if n in tiempo.MESES else None


# --- gob.mx -------------------------------------------------------------------------

def leer_listado(js: str, base: str = SITIO) -> list[dict]:
    """Fichas del archivo de gob.mx: `?page=N` responde JavaScript que agrega el HTML."""
    from selectolax.lexbor import LexborHTMLParser

    html = re.sub(r"\\n", "\n", js).replace('\\"', '"').replace("\\/", "/").replace("\\'", "'")
    fichas = []
    for a in LexborHTMLParser(html).css("article"):
        titulo, enlace, hora = a.css_first("h2"), a.css_first("a.small-link") or a.css_first("a[href]"), a.css_first("time")
        cuando = (hora.attributes.get("date") or hora.attributes.get("datetime") or "") if hora is not None else ""
        if titulo is None or enlace is None or not re.match(r"\d{4}-\d{2}-\d{2}", cuando):
            continue
        fichas.append({"titulo": " ".join(unescape(titulo.text()).split()), "url": urljoin(base, enlace.attributes.get("href") or ""),
                       "fecha": date.fromisoformat(cuando[:10]), "hora": cuando[11:16] or None})
    return fichas


def leer_pdfs(html: str, base: str = SITIO) -> list[dict]:
    """Los PDF de una página de gob.mx: casi todos están ahí mismo; algunas actas, en cne.gob.mx."""
    from selectolax.lexbor import LexborHTMLParser

    vistos, out = set(), []
    for a in LexborHTMLParser(html).css("a[href]"):
        url = urljoin(base, a.attributes.get("href") or "")
        if url in vistos or not url.lower().endswith(".pdf"):
            continue
        vistos.add(url)
        out.append({"url": url, "nombre": url.rsplit("/", 1)[-1]})
    return out


def leer_articulo(html: str) -> str:
    """El resumen de un comunicado: su bajada y los primeros párrafos."""
    from selectolax.lexbor import LexborHTMLParser

    arbol = LexborHTMLParser(html)
    meta = arbol.css_first('meta[name="description"]')
    cuerpo = arbol.css_first(".article-body")
    bajada = " ".join(((meta.attributes.get("content") if meta is not None else "") or "").split())
    texto = " ".join(html_a_texto(cuerpo.html).split()) if cuerpo is not None else ""
    if not texto or (bajada and texto.startswith(bajada[:60])):
        return texto or bajada
    return oficial.frase(bajada, texto) if bajada else texto


def leer_listas(html: str, base: str = DATOS_ABIERTOS) -> list[dict]:
    """Las listas mensuales de permisos otorgados que hay en datos.gob.mx."""
    from selectolax.lexbor import LexborHTMLParser

    out = []
    for a in LexborHTMLParser(html).css("a[title]"):
        m = _LISTA.search(a.attributes.get("title") or "")
        mes = _mes(m.group(2)) if m else None
        if mes:
            out.append({"clase": m.group(1).lower(), "mes": f"{m.group(3)}-{mes:02d}", "url": urljoin(base, a.attributes.get("href") or "")})
    return out


# --- orden del día --------------------------------------------------------------------

def leer_orden(paginas: list[str]) -> dict:
    """Temas de una sesión: {'sesion', 'fecha', 'temas': [{materia, tema, grupo, texto, pagina}]}."""
    orden: dict = {"sesion": None, "clase": None, "fecha": None, "temas": []}
    materia, tema, punto, siguiente, n_punto = "", None, None, 1, 1
    temas: list[dict] = []
    for n_pagina, texto in enumerate(paginas, 1):
        for renglon in texto.splitlines():
            renglon = " ".join(renglon.split())
            if not renglon:
                continue
            if orden["fecha"] is None and (m := _SESION.search(renglon)):
                mes = _mes(m.group(4))
                if mes:
                    orden["fecha"] = date(int(m.group(5)), mes, int(m.group(3)))
                orden["clase"] = m.group(2).capitalize()
                orden["sesion"] = f"{m.group(1)}ª Sesión {orden['clase']}"
                continue
            if _PIE.match(renglon):
                continue
            if m := _MATERIA.match(renglon):
                materia, tema, punto = normalizar(m.group(1)), None, None
                continue
            if (m := _TEMA.match(renglon)) and romano(m.group(1)) == siguiente:
                tema = {"materia": materia, "tema": m.group(1), "texto": m.group(2), "pagina": n_pagina, "puntos": []}
                temas.append(tema)
                punto, n_punto, siguiente = None, 1, siguiente + 1
                continue
            if tema is None:
                continue
            if (m := _PUNTO.match(renglon)) and int(m.group(1)) == n_punto and (punto is not None or tema["texto"].endswith((":", "."))):
                punto = {"n": n_punto, "texto": m.group(2), "pagina": n_pagina}
                tema["puntos"].append(punto)
                n_punto += 1
                continue
            destino = punto if punto is not None else tema
            destino["texto"] += " " + renglon
    for t in temas:
        for p in t["puntos"] or [{"n": None, "texto": t["texto"], "pagina": t["pagina"]}]:
            orden["temas"].append({"materia": t["materia"], "tema": t["tema"] + (f".{p['n']}" if p["n"] else ""),
                                   "grupo": t["texto"].rstrip(":. ") if p["n"] else "", "texto": p["texto"].strip(), "pagina": p["pagina"]})
    return orden


def paginas_pdf(contenido: bytes) -> list[str]:
    import pdfplumber

    with pdfplumber.open(io.BytesIO(contenido)) as pdf:
        return [p.extract_text() or "" for p in pdf.pages]


def ficha_tema(t: dict, tramite: str | None, contexto: str | None = None) -> dict:
    """Quién pide qué: empresa, central, permisos y un título corto."""
    texto = t["texto"]
    hallada = next((m for p in _EMPRESA if (m := p.search(texto))), None)
    quien = empresa(hallada.group(1)) if hallada and len(hallada.group(1)) < 140 else None
    representa = _REPRESENTA.search(texto)
    if quien and representa:
        quien = f"{empresa(representa.group(1))}, por medio de {quien}"
    central = _CENTRAL.search(texto)
    central = central.group(1).strip(" .,") if central else None
    permisos = list(dict.fromkeys(_PERMISO.findall(texto)))
    figura = _FIGURA.search(texto)
    if quien and tramite and tramite not in _DE_CONTENIDO:
        titulo = f"{tramite}: {quien}"
        if central and normalizar(central) not in normalizar(quien):
            titulo += f", central {central}"
        extra = permisos[:2] or ([figura.group(1).strip()] if figura else [])
        if extra or contexto:
            titulo += f" ({'; '.join(filter(None, [', '.join(extra), contexto]))})"
    elif quien:
        resto = texto[hallada.end():].strip(" ,.")
        antes = texto[:hallada.start(1)].lower()
        de = "del" if antes.endswith(" el ") else "de la" if antes.endswith(" la ") else "de"
        titulo = f"Solicitud {de} {quien}" + (f" {resto}" if resto else "")
        titulo = f"{tramite}: {titulo[:1].lower() + titulo[1:]}" if tramite else titulo
    else:
        titulo = re.sub(r"^(?:Una|Dos|Tres|Cuatro|Cinco) solicitud(?:es)? ", "Solicitud ", texto)
        if tramite and normalizar(tramite.split(" ")[0]) not in normalizar(titulo):
            titulo = f"{tramite}: {titulo}"
    titulo = recortar(titulo if titulo.endswith("V.") else titulo.rstrip("."), 190)
    return {"titulo": titulo, "empresa": quien, "central": central, "permisos": permisos}


class FuenteCNE(Fuente):
    tipo = "cne"

    def __init__(self, cfg: dict | None = None):
        super().__init__(cfg)
        self.id = self.cfg.get("id", "cne")
        self.nombre = self.cfg.get("nombre", FUENTE)
        self.prioridad = int(self.cfg.get("prioridad", 1))
        self.espera = float(self.cfg.get("espera", 1.5))
        self.documentos = self.cfg.get("documentos", f"{SITIO}/cne/archivo/documentos")
        self.prensa = self.cfg.get("prensa", f"{SITIO}/cne/archivo/prensa")
        self.listas = self.cfg.get("listas_de_permisos", DATOS_ABIERTOS)
        self.paginas_iniciales = int(self.cfg.get("paginas_iniciales", 12))
        self.desde = str(self.cfg.get("desde", "2026-01-01"))

    # --- corrida ---

    def _pausa(self) -> None:
        if self.espera:
            time.sleep(self.espera)

    def _texto(self, ctx: Contexto, url: str) -> str:
        self._pausa()
        return oficial.pedir(ctx, url).content.decode("utf-8", "replace")

    def recolectar(self, ctx: Contexto) -> list[dict]:
        self.reglas = ctx.reglas.oficial("cne")
        estado = oficial.empezar(ctx, "cne")
        self.primera = not estado.get("historial_completo")      # lo que ya estaba publicado conserva sus fechas
        self.vistos: dict = estado.setdefault("documentos", {})   # url → fecha en que se leyó
        self.fallas: dict = estado.setdefault("fallas", {})       # url → veces que no abrió
        self.actas: dict = estado.setdefault("actas", {"paginas": {}, "pdf": {}, "al": ""})     # las páginas de cada mes y el acta de cada sesión
        self.cuenta = {"sesiones": 0, "temas": 0, "omitidas": 0}
        self.abiertas, self.caidas, self.cortada = 0, 0, False
        items = self._documentos(ctx)
        for paso in (self._comunicados, self._actas, self._listas):            # lo principal son las sesiones: lo demás no las tumba
            try:
                items += paso(ctx, estado)
            except (ErrorRed, ValueError) as e:
                self.avisos.append(f"{paso.__name__.strip('_')}: {e}")
        if self.caidas and not self.abiertas and not self.cortada:
            raise RuntimeError(f"No abrió ninguna página ({self.avisos[0]})")
        estado["historial_completo"] = not self.primera or not (self.fallas or self.cortada)
        sesiones = [d["fecha_oficial"] for i in items if (d := oficial.datos_de(i)).get("sesion")]
        estado["ultima_sesion"] = max([*sesiones, estado.get("ultima_sesion") or ""]) or None
        oficial.guardar_estado(ctx, "cne", estado)
        self.detalles = {**self.cuenta, "guardadas": len(items), "ultima_sesion": estado["ultima_sesion"]}
        return items

    def _abrir(self, ctx: Contexto, url: str, leer):
        """`leer()`, o None si la página no abrió o no se entendió: se vuelve a intentar en las corridas siguientes, hasta diez veces."""
        try:
            resultado = leer()
        except oficial.SinTiempo:
            self.cortada = True                                   # no es falla de la página
            return None
        except Exception as e:  # noqa: BLE001 — un archivo dañado no detiene a los demás
            self.caidas += 1
            self.fallas[url] = self.fallas.get(url, 0) + 1
            self.avisos.append(f"No abrió {url}: {e}"[:300])
            if self.fallas[url] >= 10:
                self.vistos[url] = ctx.hoy.isoformat()
                self.fallas.pop(url)
            return None
        self.fallas.pop(url, None)
        self.abiertas += 1
        return resultado

    def _fichas(self, ctx: Contexto, archivo: str) -> list[dict]:
        """La primera carga recorre el archivo hacia atrás hasta `desde`; después basta su primera página."""
        fichas: list[dict] = []
        for n in range(1, (self.paginas_iniciales if self.primera else 1) + 1):
            try:
                pagina = leer_listado(self._texto(ctx, f"{archivo}?page={n}"))
            except ErrorRed as e:
                self.cortada = True                               # la primera carga sigue abierta: se vuelve a recorrer
                if n == 1:
                    raise
                self.avisos.append(f"No abrió la página {n} de {archivo}: {e}"[:300])
                break
            if not pagina and n == 1:
                raise RuntimeError(f"{archivo} no trajo publicaciones (¿cambió la página?)")
            fichas += pagina
            if not pagina or min(f["fecha"] for f in pagina).isoformat() < self.desde:
                break
        return [f for f in fichas if f["fecha"].isoformat() >= self.desde]

    def _documentos(self, ctx: Contexto) -> list[dict]:
        items = []
        for f in self._fichas(ctx, self.documentos):
            if m := _MES_SESION.match(f["titulo"]):
                mes = _mes(m.group(1))
                antiguedad = (ctx.hoy.year - int(m.group(2))) * 12 + ctx.hoy.month - (mes or 0)
                if mes and (self.primera or antiguedad <= 2):
                    items += self._abrir(ctx, f["url"], lambda f=f: self._sesiones(ctx, f["url"])) or []
            elif _MES_ACTA.match(f["titulo"]):
                self.actas["paginas"].setdefault(f["url"], f["fecha"].isoformat())
            elif f["url"] not in self.vistos:
                items += self._abrir(ctx, f["url"], lambda f=f: self._publicacion(ctx, f, "documento")) or []
        return items

    def _comunicados(self, ctx: Contexto, estado: dict) -> list[dict]:
        items = []
        for f in self._fichas(ctx, self.prensa):
            if f["url"] not in self.vistos:
                items += self._abrir(ctx, f["url"], lambda f=f: self._publicacion(ctx, f, "comunicado")) or []
        return items

    def _publicacion(self, ctx: Contexto, f: dict, clase: str) -> list[dict]:
        """Un comunicado o un documento suelto, si habla de electricidad."""
        cuerpo = ""
        if clase == "comunicado" or self.reglas.motivo(publicacion=f["titulo"]):
            cuerpo = leer_articulo(self._texto(ctx, f["url"]))
        self.vistos[f["url"]] = ctx.hoy.isoformat()
        bajada = cuerpo[:300]
        if not self.reglas.motivo(publicacion=f"{f['titulo']} {bajada}"):
            self.cuenta["omitidas"] += 1
            return []
        titulo = " ".join(f["titulo"].split())
        titulo = oracion(titulo) if titulo.isupper() else titulo
        tipo_doc = "Comunicado" if clase == "comunicado" else self.reglas.tipo(titulo) or "Documento"
        fecha = oficial.fecha_visible(ctx, f["fecha"], self.primera)
        item = oficial.nuevo("cne", "p" + modelo.id_noticia(f["url"])[2:], titulo=titulo, url=f["url"], fecha=fecha,
                             resumen=recortar(cuerpo, 900), dependencia=DEPENDENCIA, sigla="CNE", fuente_id=self.id, fuente=self.nombre,
                             tipo_doc=tipo_doc, datos={"fecha_oficial": f["fecha"].isoformat(), "clase": clase})
        if fecha == f["fecha"]:
            item["hora"] = f["hora"]
        return [modelo.aplicar(item, oficial.clasificar(item, ctx.reglas))]

    # --- actas ---

    def _actas(self, ctx: Contexto, estado: dict) -> list[dict]:
        items, hoy, desde = [], ctx.hoy.isoformat(), (ctx.hoy - timedelta(days=365)).isoformat()
        if self.actas["al"] == hoy:
            return items
        for pagina in [u for u, f in self.actas["paginas"].items() if f >= desde]:
            for pdf in self._abrir(ctx, pagina, lambda u=pagina: leer_pdfs(self._texto(ctx, u))) or []:
                if pdf["url"] not in self.vistos:
                    items += self._abrir(ctx, pdf["url"], lambda p=pdf: self._acta(ctx, p)) or []
        if not self.cortada:
            self.actas["al"] = hoy
        return items

    def _acta(self, ctx: Contexto, pdf: dict) -> list[dict]:
        self._pausa()
        subida = oficial.fecha_subida(ctx, pdf["url"]) or ctx.hoy
        self.vistos[pdf["url"]] = ctx.hoy.isoformat()
        ident, cual = hashlib.sha1(pdf["url"].encode()).hexdigest()[:12], f"una sesión de su Comité Técnico ({pdf['nombre']})"
        if m := _ACTA.search(pdf["nombre"]):
            sesion = f"{int(m[1])}ª Sesión {'Ordinaria' if m[2].upper() == 'O' else 'Extraordinaria'}"
            self.actas["pdf"][f"{m[3]} {sesion}"] = pdf["url"]
            ident, cual = f"{m[3]}-{int(m[1])}s{m[2].lower()}", f"la {sesion} de {m[3]}"
        return [self._entera(ctx, f"acta:{ident}", "Acta", f"La CNE publica el acta de {cual}", pdf["url"], subida,
                             "Dice qué se resolvió en cada tema de la sesión. Es un documento escaneado: se abre en el enlace")]

    def _entera(self, ctx: Contexto, ident: str, tipo_doc: str, titulo: str, url: str, dia: date, resumen: str) -> dict:
        """Un documento que se anuncia completo, sin separar por temas."""
        item = oficial.nuevo("cne", ident, titulo=titulo, url=url, fecha=oficial.fecha_visible(ctx, dia, self.primera), resumen=oficial.frase(resumen),
                             dependencia=DEPENDENCIA, sigla="CNE", fuente_id=self.id, fuente=self.nombre, tipo_doc=tipo_doc,
                             datos={"fecha_oficial": dia.isoformat(), "clase": tipo_doc.lower()})
        return modelo.aplicar(item, oficial.clasificar(item, ctx.reglas))

    # --- sesiones ---

    def _sesiones(self, ctx: Contexto, url: str) -> list[dict]:
        items = []
        for pdf in leer_pdfs(self._texto(ctx, url)):
            if pdf["url"] in self.vistos:
                continue
            orden = self._abrir(ctx, pdf["url"], lambda u=pdf["url"]: self._orden(ctx, u))
            if orden is None and pdf["url"] not in self.vistos:
                continue                                          # se intenta otra vez en la corrida siguiente
            orden = orden or {"fecha": None, "temas": []}
            self.vistos[pdf["url"]] = ctx.hoy.isoformat()
            if orden["fecha"] is None or not orden["temas"]:
                # Se anuncia completo: una sesión nunca pasa en silencio.
                self.avisos.append(f"No se pudo separar por temas el orden del día {pdf['nombre']} ({url})")
                nombre = re.sub(r"\bSesi\W?n\b", "Sesión", pdf["nombre"].rsplit(".", 1)[0].replace("_", " "))
                items.append(self._entera(ctx, f"orden:{hashlib.sha1(pdf['url'].encode()).hexdigest()[:12]}", "Orden del día", f"Orden del día de la CNE: {nombre}",
                                          pdf["url"], orden["fecha"] or ctx.hoy, "No se pudo separar por temas: se abre completo en el enlace"))
                continue
            self.cuenta["sesiones"] += 1
            items += self._temas(ctx, orden, pdf["url"])
        return items

    def _orden(self, ctx: Contexto, url: str) -> dict:
        self._pausa()
        contenido = oficial.pedir(ctx, url).content
        return leer_orden(paginas_pdf(contenido)) if contenido.startswith(b"%PDF") else {"fecha": None, "temas": []}

    def _temas(self, ctx: Contexto, orden: dict, url: str) -> list[dict]:
        visible = oficial.fecha_visible(ctx, orden["fecha"], self.primera)
        items = []
        materias = self.reglas.datos.get("materias") or []
        for t in orden["temas"]:
            completo = f"{t['grupo']} {t['texto']}"
            if t["texto"].startswith("Asuntos Generales") or t["materia"] not in materias and not (t["materia"] == "verificacion" and self.reglas.motivo(verificacion=completo)):
                continue
            tramite = self.reglas.tipo(completo)
            ficha = ficha_tema(t, tramite, self.reglas.contexto(completo))
            sesion = f"{orden['sesion']} del {oficial.fecha_texto(orden['fecha'])}"
            huella = hashlib.sha1(normalizar(completo).encode()).hexdigest()[:12]
            resumen = oficial.frase(f"{t['grupo']}: {t['texto']}" if t["grupo"] else t["texto"],
                                    f"Tema {t['tema']} del orden del día de la {sesion}, que no dice qué se resolvió")
            item = oficial.nuevo(
                "cne", f"{orden['fecha']:%Y%m%d}{orden['clase'][0].lower()}:{huella}", titulo=ficha["titulo"], url=f"{url}#page={t['pagina']}",
                fecha=visible, resumen=recortar(resumen, 1200), dependencia=DEPENDENCIA, sigla="CNE", fuente_id=self.id, fuente=self.nombre,
                tipo_doc=tramite or "Otro tema", etiquetas=" · ".join([f"Orden del día de la {sesion}", *ficha["permisos"]]),
                datos={"sesion": orden["sesion"], "fecha_oficial": orden["fecha"].isoformat(), "tema": t["tema"], "empresa": ficha["empresa"],
                       "central": ficha["central"], "permisos": ficha["permisos"]})
            items.append(modelo.aplicar(item, oficial.clasificar(item, ctx.reglas)))
        self.cuenta["temas"] += len(items)
        return items

    # --- listas de permisos (datos abiertos) ---

    def _listas(self, ctx: Contexto, estado: dict) -> list[dict]:
        listas = leer_listas(self._texto(ctx, self.listas))
        if not listas:
            raise ValueError("datos.gob.mx no trajo listas de permisos (¿cambió la página?)")
        items, vistas = [], estado.setdefault("listas", {})
        for clase in sorted({x["clase"] for x in listas}):
            ultima = max((x for x in listas if x["clase"] == clase), key=lambda x: x["mes"])
            antes = vistas.get(clase)
            vistas[clase] = max(antes or "", ultima["mes"])
            if antes is None or ultima["mes"] <= antes:            # la primera vez solo se anota: no se sabe cuándo salió
                continue
            anio, mes = ultima["mes"].split("-")
            titulo = f"La CNE actualiza la lista de permisos otorgados de {clase}, a {tiempo.MESES[int(mes) - 1]} de {anio}"
            item = oficial.nuevo("cne", f"lista:{normalizar(clase).replace(' ', '-')}:{ultima['mes']}", titulo=titulo, url=ultima["url"], fecha=ctx.hoy,
                                 resumen="Trae los permisos vigentes con su número, titular, tecnología y capacidad. Se descarga desde el enlace.",
                                 dependencia=DEPENDENCIA, sigla="CNE", fuente_id=self.id, fuente=self.nombre, tipo_doc="Lista de permisos",
                                 etiquetas="datos.gob.mx", datos={"mes": ultima["mes"]})
            items.append(modelo.aplicar(item, oficial.clasificar(item, ctx.reglas)))
        return items
