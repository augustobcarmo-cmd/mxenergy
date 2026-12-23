"""Recolectores. Cada uno devuelve publicaciones (dicts de `modelo.COLUMNAS`)."""

from __future__ import annotations

import logging
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta

from mxenergy.red import Red
from mxenergy.reglas import Reglas


@dataclass
class Contexto:
    red: Red
    reglas: Reglas
    hoy: date
    ahora: datetime
    estado: dict                      # estado persistente (rama datos, estado.json)
    existentes: dict[str, dict]       # publicaciones ya guardadas, por id
    ventana_desde: date               # noticias: se guarda lo publicado desde aquí
    log: logging.Logger = field(default_factory=lambda: logging.getLogger("mxenergy"))
    usar_navegador: bool = True
    vigilancia: object | None = None  # mxenergy.vigilancia.Vigilancia
    fuentes_con_datos: set[str] = field(default_factory=set)
    limite: float = float("inf")     # hasta cuándo puede pedir la fuente en turno (oficial.empezar)


class Fuente:
    id = ""
    nombre = ""
    tipo = "noticia"
    prioridad = 2

    def __init__(self, cfg: dict | None = None):
        self.cfg = cfg or {}
        self.detalles: dict = {}      # para el registro de la corrida
        self.avisos: list[str] = []   # problemas no fatales
        self.retirar: list[str] = []  # publicaciones guardadas que la fuente sustituyó por otras

    def recolectar(self, ctx: Contexto) -> list[dict]:  # pragma: no cover
        raise NotImplementedError

    def ventana_desde(self, ctx: Contexto) -> date:
        """Desde qué fecha se guarda: la ventana propia de la fuente, una más larga
        en su primera corrida (para llegar con historial) o la general."""
        dias = None
        if self.cfg.get("ventana_inicial_dias") and self.id not in ctx.fuentes_con_datos:
            dias = int(self.cfg["ventana_inicial_dias"])
        elif self.cfg.get("ventana_dias"):
            dias = int(self.cfg["ventana_dias"])
        if dias is None:
            return ctx.ventana_desde
        return ctx.hoy - timedelta(days=dias - 1)


def construir(cfg_fuentes: dict, solo: list[str] | None = None) -> list[Fuente]:
    """Instancia las fuentes activas de config/fuentes.yaml.

    Las de la sección `vigilancia` (grupo Canadian Solar, competidores y
    mercado) heredan los valores de su sección y guardan sus notas con
    tipo «vigilancia».
    """
    from mxenergy.fuentes.cenace import FuenteCENACE
    from mxenergy.fuentes.cfe import FuenteCFE
    from mxenergy.fuentes.cne import FuenteCNE
    from mxenergy.fuentes.cotizaciones import FuenteCotizacion
    from mxenergy.fuentes.dof import FuenteDOF
    from mxenergy.fuentes.energia_estrategica import FuenteEE
    from mxenergy.fuentes.google_noticias import FuenteGoogleTema
    from mxenergy.fuentes.mbn import FuenteMBN
    from mxenergy.fuentes.rss import FuenteRSS
    from mxenergy.fuentes.semarnat import FuenteSEMARNAT

    log = logging.getLogger("mxenergy")
    tipos = {"energia_estrategica": FuenteEE, "rss": FuenteRSS, "mbn": FuenteMBN,
             "google_noticias": FuenteGoogleTema}
    fuentes: list[Fuente] = []
    dof_cfg = cfg_fuentes.get("dof") or {}
    if dof_cfg.get("activa", True):
        fuentes.append(FuenteDOF(dof_cfg))
    for seccion, clase in (("cenace", FuenteCENACE), ("cne", FuenteCNE), ("cfe", FuenteCFE), ("semarnat", FuenteSEMARNAT)):
        propia = cfg_fuentes.get(seccion) or {}
        if propia and propia.get("activa", True):
            fuentes.append(clase(propia))
    for f in (cfg_fuentes.get("noticias") or {}).get("fuentes") or []:
        if not f.get("activa", True):
            continue
        clase = tipos.get(f.get("tipo"))
        if clase is None:
            log.warning("Tipo de fuente desconocido: %s", f.get("tipo"))
            continue
        fuentes.append(clase(f))
    vig = cfg_fuentes.get("vigilancia") or {}
    comunes = {k: vig[k] for k in ("ventana_dias", "ventana_inicial_dias") if k in vig}
    for f in vig.get("fuentes") or []:
        if not f.get("activa", True):
            continue
        clase = tipos.get(f.get("tipo"))
        if clase is None:
            log.warning("Tipo de fuente desconocido: %s", f.get("tipo"))
            continue
        fuentes.append(clase({"prioridad": 4, **comunes, **f, "seccion": "vigilancia"}))
    for c in vig.get("cotizaciones") or []:
        if c.get("activa", True):
            fuentes.append(FuenteCotizacion({"prioridad": 4, **c}))
    if solo:
        fuentes = [f for f in fuentes if f.id in solo]
    return fuentes


def forzados(cfg_fuentes: dict) -> dict[str, dict]:
    """Por fuente de vigilancia: la empresa que se le asigna a todo lo que publica
    y si es una fuente oficial del grupo."""
    out = {}
    for f in ((cfg_fuentes.get("vigilancia") or {}).get("fuentes") or []):
        if f.get("empresa") or f.get("oficial"):
            out[f["id"]] = {"empresa": f.get("empresa"), "oficial": bool(f.get("oficial"))}
    return out
