"""Cotización de la acción desde el sitio de inversionistas de la propia empresa.

Canadian Solar publica en investors.canadiansolar.com («Historical Price
Lookup», datos de LSEG con 15 minutos de retraso) el cierre del último día y,
con su formulario, la semana de cualquier fecha. Con eso se arma el historial
de cierres y se detectan las caídas fuertes, que se guardan como una noticia
más del grupo (con alarma, si pasan del umbral de config/vigilancia.yaml).

Otras fuentes de precios (Stooq, la API de Yahoo, la de Nasdaq) prohíben el
acceso automático en su robots.txt; esta no.
"""

from __future__ import annotations

import re
import time
from datetime import date, datetime, timedelta

from mxenergy import modelo
from mxenergy.fuentes import Contexto, Fuente

SEMANAS_HISTORIAL = 26
MAX_DIAS = 400
_NUM = re.compile(r"[^0-9.\-]")


def _numero(texto: str) -> float | None:
    limpio = _NUM.sub("", texto or "")
    try:
        return float(limpio) if limpio not in ("", ".", "-") else None
    except ValueError:
        return None


def leer_historico(html: str) -> list[dict]:
    """Filas de la tabla «historical-lookup»: fecha, cierre, volumen, apertura, máximo, mínimo."""
    from selectolax.lexbor import LexborHTMLParser

    arbol = LexborHTMLParser(html)
    out = []
    for fila in arbol.css("table.historical-lookup tbody tr"):
        celdas = [c.text(strip=True) for c in fila.css("td")]
        if len(celdas) < 7:
            continue
        try:
            fecha = datetime.strptime(" ".join(celdas[0].split()), "%B %d, %Y").date()
        except ValueError:
            continue
        cierre = _numero(celdas[1])
        if cierre is None:
            continue
        volumen = _numero(celdas[2])
        out.append({"fecha": fecha.isoformat(), "cierre": cierre,
                    "volumen": int(volumen) if volumen is not None else None,
                    "apertura": _numero(celdas[4]), "maximo": _numero(celdas[5]),
                    "minimo": _numero(celdas[6])})
    return out


def campos_formulario(html: str) -> dict | None:
    """Campos del formulario de consulta: los valores ocultos y los nombres de
    los menús de mes, día y año (llevan un identificador que cambia por sitio)."""
    from selectolax.lexbor import LexborHTMLParser

    arbol = LexborHTMLParser(html)
    form = arbol.css_first("form#historical-lookup-form") or arbol.css_first("form.historical-lookup-form")
    if form is None:
        return None
    datos, menus = {}, {}
    for campo in form.css("input"):
        nombre = campo.attributes.get("name")
        if nombre:
            datos[nombre] = campo.attributes.get("value") or ""
    for menu in form.css("select"):
        nombre = menu.attributes.get("name") or ""
        for parte in ("date_month", "date_day", "date_year"):
            if nombre.endswith(f"[{parte}]"):
                menus[parte] = nombre
    if len(menus) < 3 or "form_build_id" not in datos:
        return None
    datos["url"] = ""   # campo trampa para robots: debe ir vacío
    return {"datos": datos, "menus": menus}


def fusionar_historial(historial: list[dict], filas: list[dict]) -> list[dict]:
    por_fecha = {f["fecha"]: f for f in historial}
    for f in filas:
        por_fecha[f["fecha"]] = f
    return [por_fecha[k] for k in sorted(por_fecha)][-MAX_DIAS:]


def movimientos(historial: list[dict], reglas: dict | None, desde: str | None = None) -> list[dict]:
    """Días con movimientos fuertes: caída diaria (alarma), caída en 5 sesiones o
    subida diaria (atención). La caída de 5 sesiones solo cuenta el día en que
    cruza el umbral, para no repetirla toda la semana."""
    reglas = reglas or {}
    caida_dia = float(reglas.get("caida_dia", -8))
    caida_5d = float(reglas.get("caida_5d", -15))
    subida_dia = float(reglas.get("subida_dia", 15))
    out = []
    previa_5d = None
    for i in range(1, len(historial)):
        hoy, ayer = historial[i], historial[i - 1]
        v1 = (hoy["cierre"] / ayer["cierre"] - 1) * 100 if ayer["cierre"] else 0.0
        v5 = None
        if i >= 5 and historial[i - 5]["cierre"]:
            v5 = (hoy["cierre"] / historial[i - 5]["cierre"] - 1) * 100
        cruza_5d = v5 is not None and v5 <= caida_5d and (previa_5d is None or previa_5d > caida_5d)
        previa_5d = v5
        if desde and hoy["fecha"] < desde:
            continue
        if v1 <= caida_dia:
            out.append({**hoy, "anterior": ayer, "var_dia": v1, "var_5d": v5, "nivel": "alarma",
                        "motivo": f"caída de {abs(v1):.1f} % en un día"})
        elif v1 >= subida_dia:
            out.append({**hoy, "anterior": ayer, "var_dia": v1, "var_5d": v5, "nivel": "atencion",
                        "motivo": f"subida de {v1:.1f} % en un día"})
        elif cruza_5d:
            out.append({**hoy, "anterior": ayer, "var_dia": v1, "var_5d": v5, "nivel": "atencion",
                        "motivo": f"caída de {abs(v5):.1f} % en cinco sesiones"})
    return out


def _dinero(x: float | None) -> str:
    return f"${x:,.2f}" if x is not None else "—"


class FuenteCotizacion(Fuente):
    tipo = "cotizacion"

    def __init__(self, cfg: dict | None = None):
        super().__init__(cfg)
        self.simbolo = self.cfg.get("simbolo", "CSIQ")
        self.id = self.cfg.get("id") or f"cotizacion_{self.simbolo.lower()}"
        self.nombre = self.cfg.get("nombre") or f"Cotización {self.simbolo}"
        self.url = self.cfg["url"]
        self.empresa = self.cfg.get("empresa")
        self.prioridad = int(self.cfg.get("prioridad", 4))
        self.semanas = int(self.cfg.get("semanas_historial", SEMANAS_HISTORIAL))
        self.espera = float(self.cfg.get("espera", 1))

    def semanas_a_pedir(self, historial: list[dict], hoy: date) -> list[date]:
        """La semana en curso y la anterior; si falta historial, medio año hacia atrás."""
        n = self.semanas if len(historial) < 60 else 2
        return [hoy - timedelta(days=7 * k) for k in range(n)]

    def recolectar(self, ctx: Contexto) -> list[dict]:
        guardado = ctx.estado.setdefault("cotizaciones", {}).setdefault(self.simbolo, {})
        historial = list(guardado.get("historial") or [])
        html = ctx.red.texto(self.url)
        filas = leer_historico(html)
        if not filas:
            raise RuntimeError("La página de precios no trajo la tabla de cierres (¿cambió su estructura?)")
        form = campos_formulario(html)
        pedidas = 0
        if form is None:
            self.avisos.append("No se encontró el formulario de consulta: solo el último cierre")
        else:
            for d in self.semanas_a_pedir(historial, ctx.hoy):
                datos = dict(form["datos"])
                datos[form["menus"]["date_month"]] = f"{d.month:02d}"
                datos[form["menus"]["date_day"]] = str(d.day)
                datos[form["menus"]["date_year"]] = str(d.year)
                if pedidas and self.espera:
                    time.sleep(self.espera)
                try:
                    r = ctx.red.post(self.url, data=datos)
                    filas += leer_historico(r.text)
                except Exception as e:  # noqa: BLE001 — una semana que falla no tumba la cotización
                    self.avisos.append(f"Semana del {d.isoformat()}: {type(e).__name__}: {e}")
                pedidas += 1
        historial = fusionar_historial(historial, filas)
        guardado.update({"simbolo": self.simbolo, "nombre": self.nombre, "empresa": self.empresa,
                         "url": self.url, "actualizado": ctx.ahora.isoformat(timespec="seconds"),
                         "historial": historial})
        self.detalles = {"dias": len(historial), "semanas_pedidas": pedidas,
                         "ultimo": historial[-1]["fecha"] if historial else None}
        reglas = (getattr(ctx.vigilancia, "cotizaciones", None) or {}).get(self.simbolo)
        desde = (ctx.hoy - timedelta(days=120)).isoformat()
        return [self.item(m) for m in movimientos(historial, reglas, desde)]

    def item(self, m: dict) -> dict:
        d = date.fromisoformat(m["fecha"])
        verbo = "sube" if m["var_dia"] > 0 else "cae"
        if m["nivel"] == "atencion" and m["var_5d"] is not None and abs(m["var_dia"]) < 8:
            titulo = (f"{self.simbolo} acumula {m['var_5d']:+.1f} % en cinco sesiones: "
                      f"cierra en {_dinero(m['cierre'])} el {d.day}/{d.month}/{d.year}")
        else:
            titulo = (f"{self.simbolo} {verbo} {abs(m['var_dia']):.1f} % en un día: cierra en "
                      f"{_dinero(m['cierre'])} (antes {_dinero(m['anterior']['cierre'])}) el "
                      f"{d.day}/{d.month}/{d.year}")
        partes = [f"Apertura {_dinero(m.get('apertura'))}", f"máximo {_dinero(m.get('maximo'))}",
                  f"mínimo {_dinero(m.get('minimo'))}"]
        if m.get("volumen"):
            partes.append(f"volumen {m['volumen']:,}")
        if m["var_5d"] is not None:
            partes.append(f"cinco sesiones {m['var_5d']:+.1f} %")
        item = modelo.nuevo(
            id=f"cot:{self.simbolo}:{m['fecha']}", tipo="vigilancia", fuente_id=self.id,
            fuente=self.nombre, titulo=titulo, url=self.url, fecha=m["fecha"],
            resumen="; ".join(partes) + ". Fuente: sitio de inversionistas (LSEG, 15 min de retraso).",
            region="Internacional", categorias="", prioridad="", puntaje=0, motivos=m["motivo"],
        )
        item.update({"empresas": self.empresa, "vigilancia": "grupo,cotizacion",
                     "alerta": m["nivel"], "alerta_motivo": m["motivo"]})
        return item
