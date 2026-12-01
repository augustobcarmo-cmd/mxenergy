"""Medios con RSS (WordPress y otros): Global Energy, PV Magazine México,
Energía a Debate, Energy News MX, Energy21 y, en la vigilancia, la prensa
internacional del sector y los comunicados del grupo Canadian Solar.

Casi todos los feeds guardan unas 10 notas (uno o dos días), así que se pagina
(`?paged=2`, `3`…) hasta pasar el inicio de la ventana. Sin eso, el lunes
perdería lo del viernes.

Opciones por fuente (config/fuentes.yaml):
    ventana_dias          ventana propia (si no, la de su sección)
    ventana_inicial_dias  ventana de la primera corrida de la fuente (historial)
    paginar               false: solo la primera página
    max_paginas           tope de páginas (12 por omisión)
    espera                segundos entre páginas (el «Crawl-delay» del sitio)
"""

from __future__ import annotations

import time
from datetime import datetime, timezone

from mxenergy import modelo
from mxenergy.fuentes import Contexto, Fuente
from mxenergy.texto import html_a_texto, recortar
from mxenergy.tiempo import TZ, a_local

MAX_PAGINAS = 12
# Fechas que feedparser no entiende (el feed de la SEC del sitio de inversionistas usa «11/16/26»).
FORMATOS_FECHA = ("%m/%d/%y", "%m/%d/%Y", "%Y-%m-%d", "%d/%m/%Y")


def _fecha_alterna(texto: str | None) -> datetime | None:
    texto = (texto or "").strip()
    for f in FORMATOS_FECHA:
        try:
            return datetime.strptime(texto, f).replace(tzinfo=TZ)
        except ValueError:
            continue
    return None


def leer_feed(contenido: bytes) -> list[dict]:
    """Entradas del feed: título, enlace, fecha local, resumen y etiquetas."""
    import feedparser

    out = []
    for e in feedparser.parse(contenido).entries:
        st = e.get("published_parsed") or e.get("updated_parsed")
        titulo = " ".join((e.get("title") or "").split())
        enlace = (e.get("link") or "").strip()
        if st:
            publicado = a_local(datetime(*st[:6], tzinfo=timezone.utc))
        else:
            publicado = _fecha_alterna(e.get("published") or e.get("updated"))
        if not publicado or not titulo or not enlace:
            continue
        resumen = e.get("summary") or e.get("description") or ""
        if "<" in resumen or "&" in resumen:
            resumen = html_a_texto(resumen)
        etiquetas = [t.get("term") for t in e.get("tags") or [] if t.get("term")]
        out.append({"titulo": titulo, "url": enlace, "publicado": publicado, "con_hora": bool(st),
                    "resumen": recortar(resumen, 400), "etiquetas": etiquetas})
    return out


class FuenteRSS(Fuente):
    tipo = "noticia"

    def __init__(self, cfg: dict | None = None):
        super().__init__(cfg)
        self.id = self.cfg.get("id", "rss")
        self.nombre = self.cfg.get("nombre", self.id)
        self.url = self.cfg["url"]
        self.prioridad = int(self.cfg.get("prioridad", 2))
        self.tipo_item = self.cfg.get("seccion") or "noticia"
        self.tipo = self.tipo_item
        self.paginar = bool(self.cfg.get("paginar", True))
        self.max_paginas = int(self.cfg.get("max_paginas", MAX_PAGINAS))
        self.espera = float(self.cfg.get("espera", 0))

    def url_pagina(self, n: int) -> str:
        if n == 1:
            return self.url
        sep = "&" if "?" in self.url else "?"
        return f"{self.url}{sep}paged={n}"

    def recolectar(self, ctx: Contexto) -> list[dict]:
        desde = self.ventana_desde(ctx)
        vistos: dict[str, dict] = {}
        paginas = 0
        mas_vieja = None
        tope = self.max_paginas if self.paginar else 1
        for n in range(1, tope + 1):
            if n > 1 and self.espera:
                time.sleep(self.espera)
            try:
                contenido = ctx.red.contenido(self.url_pagina(n))
            except Exception:
                if n == 1:
                    raise
                break  # páginas siguientes: fin del feed o 404
            paginas = n
            entradas = leer_feed(contenido)
            if not entradas:
                if n == 1:
                    raise RuntimeError("El feed no trajo entradas")
                break
            nuevas = 0
            for e in entradas:
                if e["url"] not in vistos:
                    vistos[e["url"]] = e
                    nuevas += 1
            mas_vieja = min(e["publicado"].date() for e in entradas)
            if mas_vieja < desde or nuevas == 0:
                break
        else:
            if self.paginar and mas_vieja and mas_vieja > desde:
                self.avisos.append(f"El feed solo alcanzó hasta {mas_vieja} en {tope} páginas")
        self.detalles = {"paginas": paginas, "entradas": len(vistos), "desde": desde.isoformat()}
        items = []
        for e in vistos.values():
            if e["publicado"].date() < desde:
                continue
            items.append(construir(ctx, self, e, detectar_region=self.tipo_item != "noticia"))
        return items


def construir(ctx: Contexto, fuente: Fuente, e: dict, region: str | None = None,
              detectar_region: bool = False) -> dict:
    """Publicación de una noticia, clasificada con título, resumen y etiquetas.

    La región (México / Internacional) solo se calcula para medios regionales
    o internacionales (Energía Estratégica, la prensa de la vigilancia); los
    medios mexicanos la dejan vacía.
    """
    etiquetas = ", ".join(e.get("etiquetas") or [])
    if region is None and detectar_region:
        region = ("México" if ctx.reglas.es_mexico(e["titulo"], e.get("resumen"), etiquetas)
                  else "Internacional")
    clasif = ctx.reglas.clasificar(e["titulo"], " ".join(filter(None, [e.get("resumen"), etiquetas])),
                                   es_noticia=True)
    item = modelo.nuevo(
        id=modelo.id_noticia(e["url"]), tipo=getattr(fuente, "tipo_item", "noticia"),
        fuente_id=fuente.id, fuente=e.get("fuente") or fuente.nombre,
        titulo=e["titulo"], url=e["url"], fecha=e["publicado"].date().isoformat(),
        hora=e["publicado"].strftime("%H:%M") if e.get("con_hora", True) else None,
        resumen=e.get("resumen") or None, region=region, etiquetas=etiquetas or None,
    )
    return modelo.aplicar(item, clasif)

