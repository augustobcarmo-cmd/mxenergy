"""Avisos por correo de la vigilancia del grupo Canadian Solar.

El recolector junta las alarmas nuevas del grupo (notas con términos como
«chapter 11» o «concurso mercantil», caídas fuertes de la acción) y arma un
texto en Markdown. La GitHub Action lo publica como un issue del repositorio
que menciona a las personas de `avisos.mencionar` (config/vigilancia.yaml):
GitHub les manda el correo. Cada alarma se avisa una sola vez.
"""

from __future__ import annotations

from datetime import date, datetime, timedelta

from mxenergy import tiempo
from mxenergy.vigilancia import Vigilancia, etiquetas_de

MAX_HISTORIAL = 100
DIAS_RECUERDO = 120   # cuánto se recuerda que una alarma ya se avisó


def _fecha(iso: str | None) -> str:
    try:
        return tiempo.corta(date.fromisoformat((iso or "")[:10])) + f" {iso[:4]}"
    except ValueError:
        return iso or ""


def _md(s: str | None) -> str:
    """Texto seguro dentro de un enlace de Markdown."""
    return (s or "").replace("[", "(").replace("]", ")").replace("\n", " ").strip()


def nuevas_alarmas(items: dict[str, dict], estado: dict, vig: Vigilancia, hoy: date,
                   marca: str) -> list[dict]:
    """Alarmas del grupo publicadas en los últimos días que todavía no se avisaron.
    Las marca como avisadas."""
    dias = int(vig.avisos.get("dias_atras", 7))
    desde = (hoy - timedelta(days=dias)).isoformat()
    enviados: dict = estado.setdefault("avisos_enviados", {})
    nuevas = [it for it in items.values()
              if it.get("alerta") == "alarma" and "grupo" in etiquetas_de(it)
              and (it.get("fecha") or "") >= desde and it["id"] not in enviados]
    nuevas.sort(key=lambda it: (it.get("fecha") or "", it.get("hora") or ""), reverse=True)
    for it in nuevas:
        enviados[it["id"]] = marca
    limite = (hoy - timedelta(days=DIAS_RECUERDO)).isoformat()
    for k in [k for k, v in enviados.items() if (v or "")[:10] < limite]:
        del enviados[k]
    return nuevas


def resumen_cotizacion(cotizaciones: dict, simbolo: str = "CSIQ") -> str:
    h = (cotizaciones.get(simbolo) or {}).get("historial") or []
    if not h:
        return ""
    u = h[-1]
    partes = [f"**{simbolo}:** último cierre ${u['cierre']:,.2f} ({_fecha(u['fecha'])})"]
    if len(h) > 1 and h[-2]["cierre"]:
        partes.append(f"{(u['cierre'] / h[-2]['cierre'] - 1) * 100:+.1f} % en el día")
    if len(h) > 20 and h[-21]["cierre"]:
        partes.append(f"{(u['cierre'] / h[-21]['cierre'] - 1) * 100:+.1f} % en 20 sesiones")
    return ", ".join(partes) + "."


def armar(alarmas: list[dict], vig: Vigilancia, cotizaciones: dict, prueba: bool = False,
          recientes: list[dict] | None = None) -> dict:
    """Título y cuerpo del issue."""
    app = vig.avisos.get("app") or ""
    menciones = " ".join(f"@{u}" for u in vig.avisos.get("mencionar") or [])
    grupo = vig.nombre_grupo
    lineas: list[str] = []
    if prueba:
        titulo = "🧪 Prueba de aviso: Síntesis energética MX"
        lineas += [f"## 🧪 Aviso de prueba · {grupo}", "",
                   "Si te llegó este correo, los avisos funcionan: cuando la Síntesis detecte una alarma del "
                   "grupo (una nota con «chapter 11», «quiebra», «concurso mercantil»…, o una caída fuerte de la "
                   "acción) llegará un correo como este.", ""]
        if recientes:
            lineas += ["**Lo más reciente del grupo:**", ""]
            lineas += [f"- [{_md(it['titulo'])}]({it['url']}) · {it.get('fuente') or ''} · {_fecha(it.get('fecha'))}"
                       for it in recientes[:8]]
            lineas.append("")
    else:
        primero = _md(alarmas[0]["titulo"])
        titulo = f"⚠️ {grupo}: {primero[:110]}" + (f" (+{len(alarmas) - 1})" if len(alarmas) > 1 else "")
        n = len(alarmas)
        lineas += [f"## ⚠️ Alerta · {grupo}", "",
                   f"**{n} {'novedad' if n == 1 else 'novedades'}** con alarma según "
                   "`config/vigilancia.yaml`:", ""]
        for it in alarmas:
            meta = " · ".join(filter(None, [it.get("fuente"), _fecha(it.get("fecha")),
                                            f"motivo: {it.get('alerta_motivo')}" if it.get("alerta_motivo") else ""]))
            lineas.append(f"- 🔴 **[{_md(it['titulo'])}]({it['url']})**  \n  {meta}")
        lineas.append("")
    cot = resumen_cotizacion(cotizaciones)
    if cot:
        lineas += [cot, ""]
    if app:
        lineas.append(f"Todo en la app: {app} (pestaña «🏢 Canadian Solar y mercado»).")
        lineas.append("")
    lineas += ["---", f"Aviso automático de la Action «Recolectar» del repositorio. {menciones}".strip()]
    return {"titulo": titulo, "cuerpo": "\n".join(lineas) + "\n", "n": len(alarmas), "prueba": prueba}


def registrar(historial: list, aviso: dict, alarmas: list[dict], marca: str) -> list:
    entrada = {"cuando": marca, "titulo": aviso["titulo"], "prueba": aviso.get("prueba", False),
               "items": [{k: it.get(k) for k in ("id", "titulo", "url", "fecha", "fuente", "alerta_motivo")}
                         for it in alarmas]}
    return (list(historial or []) + [entrada])[-MAX_HISTORIAL:]


def ahora_iso() -> str:
    return datetime.now(tiempo.TZ).isoformat(timespec="seconds")
