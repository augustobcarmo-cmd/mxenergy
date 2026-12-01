"""CENACE: buzón de notificaciones del Área Pública del SIM (cenace.gob.mx/APSIM.aspx).

Ahí publica el CENACE sus convocatorias y avisos al mercado (Mecanismo de
Adquisición por Confiabilidad, servicios conexos, Mercado para el Balance de
Potencia, horarios, estados operativos…), más o menos una vez al mes, y casi
nunca pasan por el DOF. Es una tabla «Fecha / Mensaje» con el enlace al
documento; cada fila es una publicación.

El sitio no tiene robots.txt (responde 404).
"""

from __future__ import annotations

import re
from datetime import datetime
from urllib.parse import quote, urljoin

from mxenergy import modelo
from mxenergy.fuentes import Contexto, Fuente
from mxenergy.texto import recortar

URL = "https://www.cenace.gob.mx/APSIM.aspx"
FUENTE = "CENACE · Área Pública del SIM"

# Fórmulas de cortesía y de fundamento que no dicen qué se publica.
_PREAMBULOS = [
    re.compile(r"^Estimad[oa]s?\s[^.]{0,90}\.\s*", re.I),
    re.compile(r"^Se hace de su (?:apreciable )?conocimiento (?:que )?", re.I),
    re.compile(r"^(?:En cumplimiento|Atendiendo|Con fundamento)[^,]{0,170},\s*(?:se informa|se notifica|se hace del conocimiento)\s*(?:de |que |sobre )?", re.I),
    re.compile(r"^(?:El CENACE|Se)\s+(?:informa|notifica|comunica)\s*(?:sobre |de |que |el |la )?", re.I),
]
_CON_FECHA = re.compile(r"\s+con fecha \d{1,2} de [a-záéíóú]+ de \d{4}", re.I)
_ENLACE_GENERICO = re.compile(r"^\(?\s*(?:ver|descargar|consulte|se anexa)\b", re.I)


def titulo_aviso(mensaje: str) -> str:
    """Título corto: el mensaje sin saludo ni fundamento, en ≤ 200 caracteres."""
    s = " ".join((mensaje or "").split())
    for _ in range(3):
        antes = s
        for p in _PREAMBULOS:
            s = p.sub("", s)
        if s == antes:
            break
    s = re.sub(r"^(?:la|el|los|las)\s+(?=[A-ZÁÉÍÓÚ])", "", s)
    s = _CON_FECHA.sub("", s, count=1)
    s = s[:1].upper() + s[1:]
    return recortar(s, 200)


def url_documento(href: str | None, base: str = URL) -> str | None:
    """El buzón enlaza con rutas de Windows («\\DocsMEM\\...») y espacios: se normalizan."""
    if not href:
        return None
    ruta = href.strip().replace("\\", "/")
    return quote(urljoin(base, ruta), safe=":/?&=%#()'")


def leer_buzon(html: str, base: str = URL) -> list[dict]:
    """Filas de la tabla del buzón: fecha, mensaje completo, título y enlace."""
    from selectolax.lexbor import LexborHTMLParser

    arbol = LexborHTMLParser(html)
    tabla = arbol.css_first("table.table-notas") or next(
        (t for t in arbol.css("table") if "Mensaje" in (t.css_first("th") or t).text()), None)
    if tabla is None:
        return []
    out = []
    for fila in tabla.css("tr"):
        celdas = fila.css("td")
        if len(celdas) < 2:
            continue
        try:
            fecha = datetime.strptime(celdas[0].text(strip=True), "%d/%m/%Y").date()
        except ValueError:
            continue
        mensaje = " ".join(celdas[1].text(separator=" ").split())
        enlace = celdas[1].css_first("a[href]")
        texto_enlace = " ".join(enlace.text().split()) if enlace is not None else ""
        if texto_enlace and mensaje.endswith(texto_enlace):
            mensaje = mensaje[: -len(texto_enlace)].rstrip(" .") + "."
        out.append({"fecha": fecha, "mensaje": mensaje, "titulo": titulo_aviso(mensaje),
                    "url": url_documento(enlace.attributes.get("href") if enlace is not None else None, base)
                    or base, "enlace": "" if _ENLACE_GENERICO.match(texto_enlace) else texto_enlace})
    return out


class FuenteCENACE(Fuente):
    tipo = "cenace"

    def __init__(self, cfg: dict | None = None):
        super().__init__(cfg)
        self.id = self.cfg.get("id", "cenace_sim")
        self.nombre = self.cfg.get("nombre", FUENTE)
        self.url = self.cfg.get("url", URL)
        self.prioridad = int(self.cfg.get("prioridad", 1))

    def recolectar(self, ctx: Contexto) -> list[dict]:
        avisos = leer_buzon(ctx.red.texto(self.url), self.url)
        if not avisos:
            raise RuntimeError("El buzón de notificaciones no trajo filas (¿cambió la página?)")
        desde = self.ventana_desde(ctx)
        items = []
        for a in avisos:
            if a["fecha"] < desde:
                continue
            clasif = ctx.reglas.clasificar(a["titulo"], a["mensaje"], es_noticia=True)
            item = modelo.nuevo(
                id="cenace:" + modelo.id_noticia(f"{a['fecha'].isoformat()}|{a['mensaje'][:300]}")[2:],
                tipo="cenace", fuente_id=self.id, fuente=self.nombre, titulo=a["titulo"],
                url=a["url"], fecha=a["fecha"].isoformat(), resumen=recortar(a["mensaje"], 900),
                dependencia="Centro Nacional de Control de Energía", sigla="CENACE",
                tipo_doc="Aviso del SIM", etiquetas=a["enlace"] or None,
            )
            items.append(modelo.aplicar(item, clasif))
        self.detalles = {"filas": len(avisos), "en_ventana": len(items), "desde": desde.isoformat(),
                         "ultima": avisos[0]["fecha"].isoformat()}
        return items
