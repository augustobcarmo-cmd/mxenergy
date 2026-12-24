"""Lo común a las fuentes oficiales que no pasan por el DOF: CNE, CFE (SCOEE) y SEMARNAT.

Estas publicaciones casi nunca se ven el mismo día que llevan escrito: la CNE sube el
orden del día de una sesión una semana después, la gaceta del jueves aparece el viernes.
Por eso cada fuente lleva su propio estado (oficiales.json en la rama `datos`) con lo que
ya leyó, y lo nuevo se guarda con la fecha en que cabe en una síntesis que todavía no se
ha leído (`fecha_visible`). La fecha oficial va siempre en el texto y en `datos`.
"""

from __future__ import annotations

import copy
import json
import os
import re
import tempfile
import time
from datetime import date
from email.utils import parsedate_to_datetime
from functools import lru_cache
from pathlib import Path

from mxenergy import modelo, tiempo
from mxenergy.fuentes import Contexto
from mxenergy.red import ErrorRed
from mxenergy.reglas import RAIZ, Clasificacion, Reglas

# Cliente genérico: a estos sitios no se les mandan datos del proyecto.
AGENTE = "Mozilla/5.0 (compatible; lector-publicaciones/1.0)"
INTERMEDIOS = RAIZ / "config" / "certificados" / "intermedios.pem"
HORA_CORTE = 9        # la síntesis del día se lee por la mañana: después de esta hora ya no cambia
MINUTOS = 8           # por fuente y corrida: un sitio lento no puede dejar sin tiempo a las demás (ni a los avisos del grupo)
TIPOS = ("cne", "cfe", "semarnat")


class SinTiempo(ErrorRed):
    """Se acabaron los minutos de la fuente: lo que falta se lee en la corrida siguiente."""


@lru_cache(maxsize=1)
def certificados() -> str:
    """Las autoridades de siempre más los certificados intermedios que algunos sitios
    del Gobierno no envían (config/certificados). La verificación nunca se apaga."""
    import certifi

    base = os.environ.get("REQUESTS_CA_BUNDLE") or os.environ.get("CURL_CA_BUNDLE") or certifi.where()
    destino = Path(tempfile.mkdtemp(prefix="mxenergy-")) / "autoridades.pem"
    destino.write_bytes(Path(base).read_bytes() + b"\n" + INTERMEDIOS.read_bytes())
    return str(destino)


def empezar(ctx: Contexto, fuente: str) -> dict:
    """Arranca el tiempo de la fuente y da una copia de lo que ya leyó: solo se guarda si la corrida termina bien."""
    ctx.limite = time.monotonic() + 60 * MINUTOS
    return copy.deepcopy((ctx.estado.get("oficiales") or {}).get(fuente) or {})


def _a_tiempo(ctx: Contexto) -> None:
    if time.monotonic() >= ctx.limite:
        raise SinTiempo(f"se acabaron sus {MINUTOS} minutos; lo que falta se lee en la corrida siguiente")


def pedir(ctx: Contexto, url: str, datos: dict | None = None, cabeceras: dict | None = None):
    """GET (o POST si hay `datos`) con cliente genérico. Si el sitio dice que no, es que no:
    aquí no se reintenta imitando a un navegador."""
    _a_tiempo(ctx)
    opciones = {"headers": {"User-Agent": AGENTE, **(cabeceras or {})}, "verify": certificados(), "respaldo": False}
    if datos is None:
        return ctx.red.get(url, **opciones)
    return ctx.red.post(url, data=datos, **opciones)


def _asomarse(ctx: Contexto, url: str):
    """La respuesta sin bajar el archivo: se piden solo sus primeros bytes."""
    _a_tiempo(ctx)
    return ctx.red.get(url, headers={"User-Agent": AGENTE, "Range": "bytes=0-7"}, verify=certificados(), respaldo=False, stream=True)


def fecha_subida(ctx: Contexto, url: str) -> date | None:
    """El día en que se subió un archivo, si el servidor lo dice."""
    with _asomarse(ctx, url) as r:
        cuando = r.headers.get("Last-Modified")
    return parsedate_to_datetime(cuando).astimezone(tiempo.TZ).date() if cuando else None


def pdf_publicado(ctx: Contexto, url: str) -> bool | None:
    """Si el PDF está en el sitio. None si el sitio lo niega (403)."""
    try:
        with _asomarse(ctx, url) as r:
            return next(r.iter_content(8), b"").startswith(b"%PDF")
    except ErrorRed as e:
        if e.codigo in (403, 404):
            return None if e.codigo == 403 else False
        raise


def fecha_visible(ctx: Contexto, oficial: date, historial: bool = False) -> date:
    """Con qué fecha se guarda una publicación: la oficial si la síntesis que la cubre
    todavía no se ha leído; si ya salió, el día en que apareció. El historial que se
    carga de una vez conserva sus fechas."""
    if oficial > ctx.hoy:
        return ctx.hoy
    edicion = tiempo.edicion_de(oficial)
    if historial or ctx.hoy < edicion or (ctx.hoy == edicion and ctx.ahora.hour < HORA_CORTE):
        return oficial
    return ctx.hoy


def guardar_estado(ctx: Contexto, fuente: str, estado: dict) -> None:
    ctx.estado.setdefault("oficiales", {})[fuente] = estado


def fecha_texto(f: date | str | None, con_anio: bool = True) -> str:
    """'15 dic 2026'."""
    if not f:
        return ""
    f = date.fromisoformat(f[:10]) if isinstance(f, str) else f
    return f"{f.day} {tiempo.MESES_CORTOS[f.month - 1]}" + (f" {f.year}" if con_anio else "")


def frase(*partes: str | None) -> str:
    """Une oraciones sueltas en un párrafo, cada una con su punto."""
    limpias = [p.strip() for p in partes if p and p.strip()]
    return " ".join(p if re.search(r"[.!?…]$", p) else p + "." for p in limpias)


def nuevo(tipo: str, ident: str, *, titulo: str, url: str, fecha: date, resumen: str, dependencia: str, sigla: str,
          fuente_id: str, fuente: str, tipo_doc: str, etiquetas: str | None = None, datos: dict | None = None) -> dict:
    limpios = {k: v for k, v in (datos or {}).items() if v not in (None, "", [], {})}
    return modelo.nuevo(id=f"{tipo}:{ident}", tipo=tipo, fuente_id=fuente_id, fuente=fuente, titulo=titulo, url=url,
                        fecha=fecha.isoformat(), resumen=resumen, dependencia=dependencia, sigla=sigla,
                        tipo_doc=tipo_doc, etiquetas=etiquetas,
                        datos=json.dumps(limpios, ensure_ascii=False, sort_keys=True) if limpios else None)


def datos_de(item: dict) -> dict:
    try:
        return json.loads(item.get("datos") or "{}")
    except ValueError:
        return {}


def clasificar(item: dict, reglas: Reglas) -> Clasificacion:
    """Categorías como las de una noticia (todo lo de estas fuentes ya pasó su filtro) y la
    prioridad que `oficiales` de config/reglas.yaml le da a cada tipo de documento."""
    texto = " ".join(filter(None, [item.get("resumen"), item.get("etiquetas")]))
    c = reglas.clasificar(item.get("titulo") or "", texto, es_noticia=True)
    c.categorias = reglas.oficial(item["tipo"]).categorias(f"{item.get('titulo') or ''} {texto}", c.categorias)
    prioridad = reglas.prioridad_oficial(item["tipo"], item.get("tipo_doc") or "", datos_de(item).get("lugar"))
    if prioridad or not c.prioridad:
        c.prioridad = prioridad or "baja"
        c.puntaje = reglas.umbrales[c.prioridad]
    return c
