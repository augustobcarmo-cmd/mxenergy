"""Google Noticias: la página pública de un tema (p. ej. «Canadian Solar»).

Solo se lee la página del tema (`/topics/…`, permitida en el robots.txt de
news.google.com); la búsqueda y los feeds RSS de Google Noticias no se usan
porque su robots.txt los excluye. De cada tarjeta se toman el título, el medio,
la fecha y el enlace de Google Noticias, que lleva a la nota original.

La página mezcla notas recientes con otras más viejas que Google considera
importantes. Las del grupo se guardan aunque sean viejas (dan contexto); el
aviso por correo solo sale para lo de los últimos días.
"""

from __future__ import annotations

from datetime import datetime
from urllib.parse import parse_qs, urljoin, urlparse

from mxenergy.fuentes import Contexto, Fuente
from mxenergy.fuentes.rss import construir
from mxenergy.tiempo import a_local

BASE = "https://news.google.com/"


def _medio(tarjeta) -> str:
    nodo = tarjeta.css_first(".vr1PYe")
    if nodo is not None and nodo.text(strip=True):
        return nodo.text(strip=True)
    for img in tarjeta.css("img[src*='faviconV2']"):
        url = (parse_qs(urlparse(img.attributes.get("src") or "").query).get("url") or [""])[0]
        if url:
            return urlparse(url).netloc.removeprefix("www.")
    return ""


def leer_tema(html: str, base: str = BASE) -> list[dict]:
    """Notas de la página de un tema: título, enlace, medio y fecha local."""
    from selectolax.lexbor import LexborHTMLParser

    arbol = LexborHTMLParser(html)
    out, vistos = [], set()
    enlaces = arbol.css("a.JtKRv") or [a for a in arbol.css("a[href^='./read/']") if a.text(strip=True)]
    for a in enlaces:
        titulo = " ".join(a.text(strip=True).split())
        href = a.attributes.get("href") or ""
        if not titulo or not href:
            continue
        url = urljoin(base, href)
        clave = url.split("?")[0]
        if clave in vistos:
            continue
        # La tarjeta: el primer ancestro que también trae la fecha.
        tarjeta, nodo = None, a.parent
        while nodo is not None:
            if nodo.css_first("time[datetime]") is not None:
                tarjeta = nodo
                break
            nodo = nodo.parent
        if tarjeta is None:
            continue
        try:
            publicado = a_local(datetime.fromisoformat(
                tarjeta.css_first("time[datetime]").attributes["datetime"].replace("Z", "+00:00")))
        except (KeyError, ValueError):
            continue
        vistos.add(clave)
        out.append({"titulo": titulo, "url": url, "publicado": publicado, "medio": _medio(tarjeta),
                    "resumen": "", "etiquetas": []})
    return out


class FuenteGoogleTema(Fuente):
    tipo = "vigilancia"

    def __init__(self, cfg: dict | None = None):
        super().__init__(cfg)
        self.id = self.cfg.get("id", "google_noticias")
        self.nombre = self.cfg.get("nombre", "Google Noticias")
        self.url = self.cfg["url"]
        self.prioridad = int(self.cfg.get("prioridad", 4))
        self.tipo_item = self.cfg.get("seccion") or "vigilancia"

    def recolectar(self, ctx: Contexto) -> list[dict]:
        notas = leer_tema(ctx.red.texto(self.url))
        if not notas:
            raise RuntimeError("La página del tema no trajo notas (¿cambió su estructura?)")
        desde = self.ventana_desde(ctx)
        items = []
        for n in notas:
            if n["publicado"].date() < desde:
                continue
            n["fuente"] = f"{n['medio']} · vía Google Noticias" if n["medio"] else "Google Noticias"
            item = construir(ctx, self, n, detectar_region=True)
            items.append(item)
        self.detalles = {"tarjetas": len(notas), "en_ventana": len(items), "desde": desde.isoformat()}
        return items
