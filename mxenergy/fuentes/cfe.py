"""CFE: Sistema de Contratación de Esquema Especial (SCOEE).

Es el portal donde la CFE publica los procedimientos que importan al desarrollo de
proyectos: los esquemas mixtos, las centrales propias y las obras de transmisión del
plan de expansión («COEE-0040-2026»). La portada trae un formulario de búsqueda; la
lista sale en JSON y cada procedimiento tiene una ficha con su calendario y sus
documentos (convocatoria, actas de aclaraciones y de apertura, fallo).

En cada corrida se compara la lista con lo que ya se conocía y se abren las fichas de
los procedimientos nuevos, los que cambiaron y los que siguen vivos. De ahí sale una
publicación por procedimiento y día: qué se publicó, qué cambió y qué sigue.

El portal no envía su certificado intermedio (va en config/certificados) y no tiene
robots.txt. Su cortafuegos a veces responde 403 y su búsqueda a veces no contesta (dos
minutos y un error 500): no se insiste, la siguiente corrida retoma lo que falte.
"""

from __future__ import annotations

import re
import time
from datetime import date, datetime, timedelta, timezone

from mxenergy import modelo, tiempo
from mxenergy.fuentes import Contexto, Fuente
from mxenergy.fuentes import oficial
from mxenergy.red import ErrorRed
from mxenergy.texto import capitalizar, empresa, normalizar, oracion, recortar

PORTAL = "https://scoee.cfe.mx/Portal/"
FUENTE = "CFE · SCOEE"
DEPENDENCIA = "Comisión Federal de Electricidad"

_FORMULARIO = {"Numero": "COEE-", "TipoProcedimientoClave": "", "TipoContratacionClave": "", "Descripcion": "", "FechaPublicacion": "",
               "FechaPublicacionIni": "", "FechaPublicacionFin": "", "IdEntidadFederativa": "0", "EstadoProcedimientoContratacionClave": "0",
               "TestigoSocial": "0", "idCaracterProcedimiento": "0", "Modalidad": "0"}
_TOKEN = re.compile(r'id="__AjaxAntiForgeryForm".*?name="__RequestVerificationToken"[^>]*value="([^"]+)"', re.S)
_MILISEGUNDOS = re.compile(r"/Date\((-?\d+)\)/")
_FECHA_HORA = re.compile(r"^(\d{2})/(\d{2})/(\d{4})(?: (\d{2}):(\d{2}))?")
_PARTE = re.compile(r"[ ._-]*(?:part|parte|vol)\.?\s*\d+$", re.I)
_EXTENSION = re.compile(r"\.(?:pdf|docx?|xlsx?|zip|rar|7z|dwg|kmz|pptx?)$", re.I)
_VIVO = "Vigente"


def _momento(texto: str) -> str | None:
    """'25/01/2027 10:00 hrs' → '2027-01-25T10:00' (sin hora si el portal pone 00:00)."""
    m = _FECHA_HORA.match((texto or "").strip())
    if not m:
        return None
    d, mes, a, h, mi = m.groups()
    dia = date(int(a), int(mes), int(d)).isoformat()
    return f"{dia}T{h}:{mi}" if h and (h, mi) != ("00", "00") else dia


def adjudicatario(texto: str | None) -> str:
    """'RFC1/RFC2/RFC3 - SONSUZ DESARROLLOS SA DE CV,' → 'Sonsuz Desarrollos, S.A. de C.V. (consorcio de 3)'."""
    s = " ".join((texto or "").split()).strip(" ,")
    m = re.match(r"^([A-Z0-9Ñ&]{9,14}(?:/[A-Z0-9Ñ&]{9,14})*) - (.+)$", s)
    socios, nombre = (m.group(1).count("/") + 1, m.group(2)) if m else (1, s)
    nombre = capitalizar(nombre) if nombre.isupper() else empresa(nombre)
    return f"{nombre} (consorcio de {socios})" if socios > 1 else nombre


def leer_lista(datos: list[dict]) -> list[dict]:
    """Los procedimientos de la búsqueda, con la fecha en hora de la Ciudad de México."""
    out = []
    for r in datos:
        ms = _MILISEGUNDOS.search(r.get("FechaPublicacion") or "")
        cuando = (datetime.fromtimestamp(int(ms.group(1)) / 1000, timezone.utc).astimezone(tiempo.TZ) if ms else None)
        out.append({"numero": (r.get("Numero") or "").strip(), "id": r.get("Id"), "descripcion": " ".join((r.get("Descripcion") or "").split()).strip(" ."),
                    "estado": (r.get("EstadoProcedimiento") or "").strip(), "tipo": (r.get("TipoProcedimientoClave") or "").strip(),
                    "contratacion": (r.get("TipoContratacionClave") or "").strip(), "adjudicado": adjudicatario(r.get("NombProveedorAdjudicado")),
                    "publicado": cuando.strftime("%Y-%m-%dT%H:%M") if cuando else None})
    return [p for p in out if p["numero"]]


def leer_ficha(html: str) -> dict:
    """{'numero', 'estado', 'fechas': {evento: momento}, 'documentos': [{seccion, nombre, fecha, id}]}."""
    from selectolax.lexbor import LexborHTMLParser

    arbol = LexborHTMLParser(html)
    numero = arbol.css_first("#txtNumeroDeConcurso")
    ficha = {"numero": numero.attributes.get("value") if numero is not None else None, "estado": None, "fechas": {}, "documentos": []}
    limpio = lambda n: " ".join(n.text().split())  # noqa: E731
    for panel in arbol.css("div.panel"):
        cabeza, tabla = panel.css_first(".panel-heading"), panel.css_first("table")
        if cabeza is None or tabla is None:
            continue
        seccion = limpio(cabeza)
        columnas = [limpio(th) for th in tabla.css("thead th")]
        for fila in tabla.css("tbody tr"):
            celdas = fila.css("td")
            if "Archivo" in columnas and len(celdas) >= len(columnas) - 1:
                i = columnas.index("Archivo")
                enlace = re.search(r"\('([\w-]+)'\)", fila.html or "")
                ficha["documentos"].append({"seccion": seccion, "archivo": limpio(celdas[i]), "nombre": limpio(celdas[i + 1]) or limpio(celdas[i]),
                                            "fecha": _momento(limpio(celdas[i + 2])), "id": enlace.group(1) if enlace else None})
            elif not columnas and len(celdas) == 2:
                campo, valor = limpio(celdas[0]), limpio(celdas[1])
                if campo == "Estado del Procedimiento":
                    ficha["estado"] = valor
                elif (momento := _momento(valor)) and campo != "Fecha Publicación" and campo.startswith("Fecha"):
                    evento = re.sub(r"^Fecha(?: de(?: la| el)?)?\s*", "", campo) or seccion
                    ficha["fechas"][evento[:1].upper() + evento[1:].lower()] = momento
    return ficha


def lista_documentos(documentos: list[dict], maximo: int = 5) -> str:
    """«Acta de Cierre de Sesión de Aclaración, Preguntas y respuestas y 3 más». Un archivo partido en
    varios cuenta una vez, y también el que el portal repite en dos secciones."""
    partes: dict[str, set] = {}
    for d in documentos:
        entero = _EXTENSION.sub("", d["nombre"]).strip()
        n = _PARTE.sub("", entero).strip(" .-_") or entero
        partes.setdefault(oracion(n) if n.isupper() else n, set()).add(normalizar(entero))
    textos = [f"{n} ({len(k)} partes)" if len(k) > 1 else n for n, k in partes.items()]
    if len(textos) > maximo:
        return ", ".join(textos[:maximo]) + f" y {len(textos) - maximo} más"
    return " y ".join([", ".join(textos[:-1]), textos[-1]]) if len(textos) > 1 else "".join(textos)


def nombre_procedimiento(p: dict) -> str:
    """El nombre de la obra. Los procesos competitivos (los esquemas mixtos) solo traen la zona."""
    s = p["descripcion"] or p["numero"]
    s = recortar(capitalizar(s) if s.isupper() else s, 130)
    return f"proceso competitivo, {s}" if "proceso competitivo" in normalizar(p.get("tipo")) and len(s) <= 40 else s


def cuando(momento: str | None) -> str:
    """'25 ene 2027 a las 10:00'."""
    if not momento:
        return ""
    return oficial.fecha_texto(momento) + (f" a las {momento[11:16]}" if len(momento) > 10 else "")


class FuenteCFE(Fuente):
    tipo = "cfe"

    def __init__(self, cfg: dict | None = None):
        super().__init__(cfg)
        self.id = self.cfg.get("id", "cfe_scoee")
        self.nombre = self.cfg.get("nombre", FUENTE)
        self.prioridad = int(self.cfg.get("prioridad", 1))
        self.portal = self.cfg.get("url", PORTAL)
        self.espera = float(self.cfg.get("espera", 2))
        self.dias_tras_cierre = int(self.cfg.get("dias_tras_cierre", 45))

    def recolectar(self, ctx: Contexto) -> list[dict]:
        self.reglas = ctx.reglas.oficial("cfe")
        estado = oficial.empezar(ctx, "cfe")
        conocidos: dict = estado.setdefault("procedimientos", {})
        primera = not conocidos
        hoy = ctx.hoy.isoformat()
        procedimientos = self._buscar(ctx)
        items, abiertas, fallidas = [], 0, []
        # Primero los que nunca se han leído y los que llevan más días sin revisarse; entre ellos, los más recientes.
        procedimientos.sort(key=lambda p: p["publicado"] or "", reverse=True)
        for p in sorted(procedimientos, key=lambda p: conocidos.get(p["numero"], {}).get("revisado") or ""):
            antes = conocidos.get(p["numero"])
            if not self._toca(ctx, p, antes):
                continue
            try:
                ficha = self._ficha(ctx, p)
            except oficial.SinTiempo as e:
                self.avisos.append(f"Quedaron procedimientos por leer: {e}")
                break
            except (ErrorRed, ValueError) as e:
                fallidas.append(p["numero"])
                ctx.log.debug("%s: %s", p["numero"], e)
                if len(fallidas) >= 3 and not abiertas:      # el portal no está respondiendo: no se insiste
                    break
                continue
            abiertas += 1
            # Cada procedimiento se guarda en cuanto se lee: si el portal se cierra a media corrida, lo demás queda para la próxima.
            nuevo, cambios = self._comparar(ctx, p, ficha, antes, historial=primera or bool(estado.get("cargando")))
            nuevo["revisado"] = hoy
            conocidos[p["numero"]] = nuevo
            items += [self._item(ctx, nuevo, p["numero"], f, c) for f, c in sorted(cambios.items())]
        if fallidas:
            self.avisos.append(f"No se abrió la ficha de {len(fallidas)} procedimientos: {', '.join(fallidas[:4])}")
        # Mientras la primera carga no termine, lo que falta sigue siendo historial y conserva sus fechas.
        estado["cargando"] = bool((primera or estado.get("cargando")) and any(p["numero"] not in conocidos for p in procedimientos))
        if not abiertas and fallidas:
            raise RuntimeError(f"El SCOEE no abrió ninguna ficha ({', '.join(fallidas[:3])})")
        oficial.guardar_estado(ctx, "cfe", estado)
        vivos = [p for p in procedimientos if p["estado"] == _VIVO]
        self.detalles = {"procedimientos": len(procedimientos), "vigentes": len(vivos), "fichas": abiertas, "con_cambios": len(items),
                         "ultimo": max(procedimientos, key=lambda x: x["publicado"] or "")["numero"]}
        return items

    # --- portal ---

    def _pedir(self, ctx: Contexto, ruta: str, datos: dict):
        if self.espera:
            time.sleep(self.espera)
        return oficial.pedir(ctx, self.portal + ruta, {"__RequestVerificationToken": self.token, **datos},
                             {"X-Requested-With": "XMLHttpRequest", "Referer": self.portal})

    def _buscar(self, ctx: Contexto) -> list[dict]:
        m = _TOKEN.search(oficial.pedir(ctx, self.portal).text)
        if not m:
            raise RuntimeError("La portada del SCOEE no trajo el formulario de búsqueda (¿cambió la página?)")
        self.token = m.group(1)
        datos = self._pedir(ctx, "Procedure/getProcBusqueda", _FORMULARIO).json()
        filas = datos if isinstance(datos, list) else next((v for v in datos.values() if isinstance(v, list)), []) if isinstance(datos, dict) else []
        procedimientos = leer_lista(filas)
        if not procedimientos:
            raise RuntimeError("La búsqueda del SCOEE no trajo procedimientos (¿cambió la página?)")
        return procedimientos

    def _ficha(self, ctx: Contexto, p: dict) -> dict:
        ficha = leer_ficha(self._pedir(ctx, "Procedure/Details", {"id": str(p["id"])}).text)
        if ficha["numero"] != p["numero"]:
            raise ValueError(f"la ficha pedida es otra ({ficha['numero']})")
        return ficha

    def _toca(self, ctx: Contexto, p: dict, antes: dict | None) -> bool:
        """¿Hay que abrir su ficha? Siempre si es nuevo, cambió o sigue vigente; una vez al día si se cerró hace poco."""
        if antes is None or antes.get("estado") != p["estado"] or p["estado"] == _VIVO or antes.get("adjudicado") != p["adjudicado"]:
            return True
        ultimo = max([antes.get("cambio") or "", *(antes.get("documentos") or {}).values()], default="")
        limite = (ctx.hoy - timedelta(days=self.dias_tras_cierre)).isoformat()
        return ultimo >= limite and antes.get("revisado") != ctx.hoy.isoformat()

    # --- qué cambió ---

    def _comparar(self, ctx: Contexto, p: dict, ficha: dict, antes: dict | None, historial: bool) -> tuple[dict, dict[str, dict]]:
        """El procedimiento como queda guardado y, por fecha, lo que se publicó o cambió."""
        antes_ = antes or {}
        hoy = ctx.hoy.isoformat()
        nuevo = {k: p[k] for k in ("id", "descripcion", "estado", "tipo", "contratacion", "adjudicado", "publicado")}
        nuevo.update(fechas=ficha["fechas"], documentos=dict(antes_.get("documentos") or {}), cambio=antes_.get("cambio"),
                     dias=dict(antes_.get("dias") or {}))
        cambios: dict[str, dict] = {}

        def del_dia(oficial_: str | None) -> dict:
            f = date.fromisoformat((oficial_ or hoy)[:10])
            f = oficial.fecha_visible(ctx, f, historial and antes is None).isoformat()
            return cambios.setdefault(f, {"documentos": []})

        if antes is None:
            del_dia(p["publicado"])["nuevo"] = True
        elif antes_.get("estado") != p["estado"]:
            del_dia(None)["estado"] = [antes_.get("estado"), p["estado"]]
        if antes is not None and p["adjudicado"] and antes_.get("adjudicado") != p["adjudicado"]:
            del_dia(None)["adjudicado"] = p["adjudicado"]
        if antes is not None:
            movidas = {e: [antes_.get("fechas", {}).get(e), f] for e, f in ficha["fechas"].items() if antes_.get("fechas", {}).get(e) != f}
            if movidas:
                del_dia(None)["fechas"] = movidas
        publicado = (p["publicado"] or "")[:10]
        for d in ficha["documentos"]:
            clave = "|".join((d["seccion"], d["archivo"], d["fecha"] or ""))
            if clave in nuevo["documentos"]:
                continue
            # Los anexos se suben la víspera de publicar: cuentan como parte de la publicación.
            fecha_doc = max(d["fecha"] or publicado or hoy, publicado) if antes is None else d["fecha"] or hoy
            del_dia(fecha_doc)["documentos"].append(d)
            nuevo["documentos"][clave] = fecha_doc
        for f, c in cambios.items():
            # Dos corridas del mismo día suman: la segunda no borra lo que encontró la primera.
            previo = nuevo["dias"].get(f) or {}
            c["documentos"] = (previo.get("documentos") or []) + [{k: d[k] for k in ("seccion", "nombre", "id")} for d in c["documentos"]]
            if previo.get("fechas") and c.get("fechas"):
                c["fechas"] = {e: [previo["fechas"].get(e, x)[0], x[1]] for e, x in {**previo["fechas"], **c["fechas"]}.items()}
            nuevo["dias"][f] = {**previo, **c}
            cambios[f] = nuevo["dias"][f]
        if cambios:
            nuevo["cambio"] = max(cambios)
        limite = (ctx.hoy - timedelta(days=7)).isoformat()      # el detalle por día solo hace falta mientras el día puede sumar
        nuevo["dias"] = {f: c for f, c in nuevo["dias"].items() if f >= limite}
        return nuevo, cambios

    def _que_paso(self, c: dict, p: dict) -> list[str]:
        """Los tipos de cambio del día, en el orden de config/reglas.yaml."""
        tipos = {self.reglas.tipo(d["seccion"]) or "Documentos" for d in c["documentos"]}
        if c.get("nuevo"):
            tipos.add("Nuevo procedimiento")
        if c.get("estado"):
            tipos.add("Cambio de estado")
        if c.get("adjudicado"):
            tipos.add("Fallo")
        if c.get("fechas"):
            tipos.add("Cambio de fechas")
        return [t.nombre for t in self.reglas.tipos if t.nombre in tipos]

    def _item(self, ctx: Contexto, p: dict, numero: str, fecha: str, c: dict) -> dict:
        nombre, que = nombre_procedimiento({**p, "numero": numero}), self._que_paso(c, p)
        principal = que[0] if que else "Documentos"
        titulo = {"Nuevo procedimiento": f"Nuevo procedimiento {numero}: {nombre}",
                  "Fallo": f"Fallo de {numero}: {nombre}",
                  "Conclusión": f"Concluye {numero}: {nombre}",
                  "Suspensión": f"Suspensión de {numero}: {nombre}",
                  "Diferimiento": f"Se difiere {numero}: {nombre}",
                  "Cambio de estado": f"{numero} pasa a {((c.get('estado') or ['', ''])[1] or '').lower()}: {nombre}",
                  "Apertura de propuestas": f"Apertura de propuestas de {numero}: {nombre}",
                  "Cambio de fechas": f"Cambian las fechas de {numero}: {nombre}",
                  "Aclaraciones": f"Aclaraciones de {numero}: {nombre}",
                  "Visita al sitio": f"Visita al sitio de {numero}: {nombre}"}.get(principal, f"Documentos nuevos de {numero}: {nombre}")
        partes = []
        if c.get("estado"):
            partes.append(f"Pasó de {c['estado'][0].lower()} a {c['estado'][1].lower()}")
        if c.get("adjudicado"):
            partes.append(f"Adjudicado a {c['adjudicado']}")
        for evento, (a, b) in (c.get("fechas") or {}).items():
            partes.append(f"{evento}: {cuando(b)}" + (f" (antes, {cuando(a)})" if a else ""))
        siguen = sorted((f, e) for e, f in (p.get("fechas") or {}).items() if f[:10] > fecha and e not in (c.get("fechas") or {}))
        if siguen and p["estado"] == _VIVO:
            partes.append("Lo que sigue: " + "; ".join(f"{e[:1].lower() + e[1:]}, {cuando(f)}" for f, e in siguen))
        if nombre.endswith("…"):
            partes.append(f"Nombre completo: {capitalizar(p['descripcion']) if p['descripcion'].isupper() else p['descripcion']}")
        partes += [p["tipo"], f"Estado en el portal: {p['estado'].lower()}"]
        if c["documentos"]:
            partes.append(f"Documentos: {lista_documentos(c['documentos'])}")
        item = oficial.nuevo(
            "cfe", f"{numero}:{fecha}", titulo=titulo, url=self.portal, fecha=date.fromisoformat(fecha), resumen=recortar(oficial.frase(*partes), 1200),
            dependencia=DEPENDENCIA, sigla="CFE", fuente_id=self.id, fuente=self.nombre, tipo_doc=principal, etiquetas=" · ".join([numero, *que[1:]]),
            datos={"procedimiento": numero, "id_portal": p["id"], "proyecto": nombre, "cambios": que, "estado": p["estado"], "adjudicado": p["adjudicado"],
                   "fechas": p.get("fechas"), "documentos": [{"nombre": d["nombre"], "id": d["id"]} for d in c["documentos"]]})
        return modelo.aplicar(item, oficial.clasificar(item, ctx.reglas))
