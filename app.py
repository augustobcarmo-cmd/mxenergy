"""Síntesis diaria del sector energético de México: DOF y prensa especializada,
más la vigilancia del grupo Canadian Solar, sus competidores y el mercado.

Lee lo que la GitHub Action «Recolectar» guarda en la rama `datos` del
repositorio (o una carpeta local con MXENERGY_DATOS) y lo presenta por
edición: la del martes cubre el lunes; la del lunes, de viernes a domingo.
"""

from __future__ import annotations

import io
import os
from datetime import date, datetime, timedelta

import altair as alt
import pandas as pd
import streamlit as st

from mxenergy import tiempo, vista
from mxenergy.vista import NOMBRE_EDICION
from mxenergy.reglas import Reglas
from mxenergy.vigilancia import Vigilancia

st.set_page_config(page_title="Síntesis energética MX", page_icon="⚡", layout="wide")

ETIQUETA_PRIORIDAD = {"alta": "Prioridad alta", "media": "Prioridad media", "baja": "Prioridad baja"}
EE = vista.FUENTE_PRINCIPAL


@st.cache_data(ttl=600, show_spinner="Cargando publicaciones…")
def cargar_datos(version: int = vista.VERSION_DATOS, origen: str = "") -> vista.Datos:
    # `version` cambia cuando cambia la forma de Datos (así no se sirve de la caché un
    # objeto viejo, sin los campos nuevos); `origen` separa la caché por carpeta de datos.
    return vista.cargar()


@st.cache_resource
def cargar_reglas() -> Reglas:
    return Reglas.cargar()


@st.cache_resource
def cargar_vigilancia() -> Vigilancia:
    return Vigilancia.cargar()


def esc(s: str) -> str:
    """Texto seguro para st.markdown (sin enlaces, fórmulas ni HTML accidentales)."""
    s = str(s or "")
    for ch in "\\`*_[]<>$~|#":
        s = s.replace(ch, "\\" + ch)
    return s


def url_md(u: str) -> str:
    return (u or "").replace(" ", "%20").replace("(", "%28").replace(")", "%29")


def insignias(reglas: Reglas, categorias: str) -> str:
    return " ".join(f":{reglas.color(c)}-badge[{esc(reglas.nombre(c))}]"
                    for c in filter(None, categorias.split(",")))


def fecha_corta(f: str) -> str:
    try:
        return tiempo.corta(date.fromisoformat(f))
    except ValueError:
        return f


def fecha_hora(iso: str | None) -> str:
    """'24 nov 2026, 16:14' a partir de una marca ISO."""
    try:
        dt = datetime.fromisoformat(iso or "")
    except ValueError:
        return iso or "—"
    return f"{dt.day} {tiempo.MESES_CORTOS[dt.month - 1]} {dt.year}, {dt:%H:%M}"


def hace(iso: str | None) -> str:
    if not iso:
        return "—"
    try:
        dt = datetime.fromisoformat(iso)
    except ValueError:
        return iso
    minutos = int((tiempo.ahora() - dt).total_seconds() // 60)
    if minutos < 60:
        return f"hace {max(minutos, 0)} min"
    if minutos < 48 * 60:
        return f"hace {minutos // 60} h"
    return f"hace {minutos // 1440} días"


def tarjeta_dof(r, reglas: Reglas, motivos: bool = True) -> None:
    meta = [fecha_corta(r.fecha)]
    if r.edicion:
        meta.append(NOMBRE_EDICION.get(r.edicion, r.edicion))
    dep = r.sigla or (r.dependencia.title() if r.dependencia else "")
    if dep:
        meta.append(dep)
    if r.tipo_doc:
        meta.append(vista.tipo_doc(r.tipo_doc))
    lineas = [f"**[{esc(r.titulo)}]({url_md(r.url)})**",
              f":gray[{esc(' · '.join(meta))}] {insignias(reglas, r.categorias)}"]
    if motivos and r.motivos:
        lineas.append(f":gray[_{esc(r.motivos)}_]")
    st.markdown("  \n".join(lineas))


def tarjeta_noticia(r, reglas: Reglas, resumen: bool) -> None:
    meta = [r.fuente, f"{fecha_corta(r.fecha)} {r.hora}".strip()]
    lineas = [f"**[{esc(r.titulo)}]({url_md(r.url)})**",
              f":gray[{esc(' · '.join(meta))}] {insignias(reglas, r.categorias)}"]
    texto = vista.resumen_util(r.titulo, r.resumen) if resumen else ""
    if texto:
        texto = texto if len(texto) <= 240 else texto[:237].rsplit(" ", 1)[0] + "…"
        lineas.append(f":gray[{esc(texto)}]")
    st.markdown("  \n".join(lineas))


ICONO_ALERTA = {"alarma": "🔴 ", "atencion": "🟠 "}


def recortar_txt(texto: str, n: int) -> str:
    texto = texto or ""
    return texto if len(texto) <= n else texto[: n - 1].rsplit(" ", 1)[0] + "…"


def pct(x: float | None, signo: bool = True) -> str:
    if x is None:
        return "—"
    return f"{x:+.1f} %" if signo else f"{x:.1f} %"


def tarjeta_vigilancia(r, vig: Vigilancia, empresas: bool = True, resumen: bool = True) -> None:
    """Nota del grupo, de un competidor o del mercado: alerta, empresas y temas."""
    meta = [r.fuente, f"{fecha_corta(r.fecha)} {r.hora or ''}".strip()]
    badges = []
    tags = set(filter(None, (r.vigilancia or "").split(",")))
    if "oficial" in tags:
        badges.append(":green-badge[Oficial]")
    if empresas and r.empresas:
        badges += [f":violet-badge[{esc(e.strip())}]" for e in r.empresas.split(",") if e.strip()][:4]
    badges += [f":gray-badge[{esc(vig.nombre_tema(t))}]" for t in tags
               if t in {x.id for x in vig.temas}]
    lineas = [f"{ICONO_ALERTA.get(r.alerta, '')}**[{esc(r.titulo)}]({url_md(r.url)})**",
              f":gray[{esc(' · '.join(m for m in meta if m))}] {' '.join(badges)}"]
    if r.alerta and r.alerta_motivo:
        color = "red" if r.alerta == "alarma" else "orange"
        lineas.append(f":{color}[{'Alarma' if r.alerta == 'alarma' else 'Atención'}: {esc(r.alerta_motivo)}]")
    texto = vista.resumen_util(r.titulo, r.resumen) if resumen else ""
    if texto:
        texto = texto if len(texto) <= 240 else texto[:237].rsplit(" ", 1)[0] + "…"
        lineas.append(f":gray[{esc(texto)}]")
    st.markdown("  \n".join(lineas))


def tarjeta_cenace(r, completo: bool = True) -> None:
    """Aviso del buzón del SIM: título (enlace al documento), fecha y el mensaje."""
    meta = " · ".join(m for m in [fecha_corta(r.fecha), r.etiquetas or ""] if m)
    lineas = [f"**[{esc(r.titulo)}]({url_md(r.url)})**", f":gray[CENACE · {esc(meta)}]"]
    texto = vista.resumen_util(r.titulo, r.resumen) if completo else ""
    if texto:
        texto = texto if len(texto) <= 420 else texto[:417].rsplit(" ", 1)[0] + "…"
        lineas.append(f":gray[{esc(texto)}]")
    st.markdown("  \n".join(lineas))


def lista_alertas(df: pd.DataFrame) -> str:
    return "\n".join(f"- {ICONO_ALERTA.get(r.alerta, '')}[{esc(r.titulo)}]({url_md(r.url)}) · "
                     f"{esc(r.fuente)} · {fecha_corta(r.fecha)}" for r in df.itertuples())


def tabla_enlaces(df: pd.DataFrame, columnas: dict[str, str], alto: int | None = None) -> None:
    vista_df = df[list(columnas)].rename(columns=columnas)
    st.dataframe(
        vista_df, hide_index=True, width="stretch", height=alto or "auto",
        column_config={"Enlace": st.column_config.LinkColumn("Enlace", display_text="Abrir")},
    )


def excel(df: pd.DataFrame) -> bytes:
    salida = io.BytesIO()
    cols = ["fecha", "hora", "fuente", "titulo", "url", "categorias", "prioridad", "sigla",
            "dependencia", "edicion", "tipo_doc", "region", "motivos", "empresas", "alerta", "resumen"]
    df[cols].to_excel(salida, index=False, sheet_name="Publicaciones")
    return salida.getvalue()


# --- datos -------------------------------------------------------------------------

try:
    datos = cargar_datos(vista.VERSION_DATOS, os.environ.get("MXENERGY_DATOS", ""))
except Exception as e:  # noqa: BLE001
    st.error(f"No se pudieron leer los datos ({type(e).__name__}: {e}). Vuelve a intentar en unos minutos.")
    st.stop()
reglas = cargar_reglas()
vig = cargar_vigilancia()
items = datos.items
hoy = date.fromisoformat(os.environ["MXENERGY_HOY"]) if os.environ.get("MXENERGY_HOY") else tiempo.hoy()

st.title("⚡ Síntesis del sector energético · México")
actualizado = datos.meta.get("actualizado")
st.caption(f"DOF, prensa especializada y vigilancia del grupo Canadian Solar, filtrados por reglas (sin IA) · "
           f"Actualizado {hace(actualizado)}")
if items.empty:
    st.warning("Todavía no hay datos: la primera recolección aún no termina. Vuelve en unos minutos.")
    st.stop()
if actualizado:
    try:
        horas = (tiempo.ahora() - datetime.fromisoformat(actualizado)).total_seconds() / 3600
        if horas > 9:
            st.warning(f"La última actualización fue {hace(actualizado)}. La recolección corre cinco "
                       "veces al día; revisa la pestaña Estado.")
    except ValueError:
        pass

prioridad_fuente = {s_id: int(s.get("prioridad", 9))
                    for s_id, s in (datos.estado.get("fuentes") or {}).items()}
prioridad_fuente.setdefault(EE, 1)

# --- barra lateral -------------------------------------------------------------------

with st.sidebar:
    st.header("Filtros")
    cats_elegidas = st.multiselect(
        "Categorías", list(reglas.categorias), format_func=reglas.nombre, placeholder="Todas",
        help="Vacío = todas. Se aplica al DOF y a las noticias.")
    prioridad_min = st.radio("DOF: prioridad mínima", ["baja", "media", "alta"], horizontal=True,
                             format_func=str.capitalize)
    fuentes_noticias = sorted(set(items.loc[items["tipo"] == "noticia", "fuente"]))
    fuentes_elegidas = st.multiselect("Fuentes de noticias", fuentes_noticias, placeholder="Todas",
                                      help="Vacío = todas.")
    con_resumen = st.toggle("Mostrar el resumen de las noticias", value=True)
    filtro_texto = st.text_input("Filtrar por texto", placeholder="ej. almacenamiento, CENACE", key="filtro")
    st.divider()
    if st.button("🔄 Recargar datos"):
        cargar_datos.clear()
        st.rerun()
    st.caption(f"[Código y reglas en GitHub]({vista.url_repo()}) · "
               f"[Editar las reglas]({vista.url_repo('/edit/main/config/reglas.yaml')}) · "
               f"[Editar la vigilancia]({vista.url_repo('/edit/main/config/vigilancia.yaml')})")

umbral = {"baja": 2, "media": 1, "alta": 0}[prioridad_min]


def aplicar_filtros(df: pd.DataFrame) -> pd.DataFrame:
    df = vista.con_categorias(df, cats_elegidas)
    if filtro_texto:
        df = vista.buscar(df, filtro_texto)
    return df


pestana_sintesis, pestana_grupo, pestana_buscar, pestana_estado, pestana_como = st.tabs(
    ["📰 Síntesis", "🏢 Canadian Solar y mercado", "🔎 Buscar", "🩺 Estado", "ℹ️ Cómo funciona"])

alarmas_14d = vista.ordenar_vigilancia(vista.sin_duplicados(vista.del_grupo(
    items[(items["alerta"] == "alarma") & (items["fecha"] >= (hoy - timedelta(days=14)).isoformat())])))
cot_csiq = vista.resumen_cotizacion((datos.cotizaciones.get("CSIQ") or {}).get("historial") or [])


def linea_cotizacion(c: dict) -> str:
    if not c:
        return ""
    return (f"**CSIQ** ${c['cierre']:,.2f} al cierre del {fecha_corta(c['fecha'])} · día {pct(c['dia'])} · "
            f"5 sesiones {pct(c['5d'])} · 20 sesiones {pct(c['20d'])}")

# --- síntesis ------------------------------------------------------------------------

with pestana_sintesis:
    primera = date.fromisoformat(datos.meta.get("desde") or (hoy - timedelta(days=30)).isoformat())
    ediciones = tiempo.ediciones(max(primera, hoy - timedelta(days=400)), hoy)
    vigente = tiempo.edicion_vigente(hoy)
    pedida = st.query_params.get("edicion")
    try:
        pedida_d = date.fromisoformat(pedida) if pedida else None
    except ValueError:
        pedida_d = None
    inicial = pedida_d if pedida_d in ediciones else (vigente if vigente in ediciones else ediciones[0])

    def etiqueta(e: date) -> str:
        d, h = tiempo.periodo(e)
        cubre = fecha_corta(d.isoformat()) if d == h else f"{fecha_corta(d.isoformat())} – {fecha_corta(h.isoformat())}"
        curso = " · en curso" if h >= hoy else ""
        return f"Edición del {fecha_corta(e.isoformat())} {e.year} · cubre {cubre}{curso}"

    c1, c2 = st.columns([3, 2])
    with c1:
        edicion = st.selectbox("Edición", ediciones, index=ediciones.index(inicial), format_func=etiqueta)
    with c2:
        personalizado = st.toggle("Periodo personalizado")
        rango = None
        if personalizado:
            d0, h0 = tiempo.periodo(edicion)
            rango = st.date_input("Del … al …", value=(d0, h0), min_value=primera, max_value=hoy,
                                  format="DD/MM/YYYY")
    if personalizado and isinstance(rango, tuple) and len(rango) == 2:
        desde, hasta = rango
    else:
        desde, hasta = tiempo.periodo(edicion)
        st.query_params["edicion"] = edicion.isoformat()

    en_curso = hasta >= hoy
    st.markdown(f"**Periodo cubierto:** {tiempo.rango(desde, hasta)}"
                + (" · _en curso: se completa a lo largo del día_" if en_curso else ""))

    periodo = vista.en_periodo(items, desde, hasta)
    dof = periodo[periodo["tipo"] == "dof"]
    dof_rel = aplicar_filtros(dof[dof["prioridad"].map(vista.ORDEN_PRIORIDAD).fillna(3) <= umbral])
    noticias = periodo[(periodo["tipo"] == "noticia")
                       | ((periodo["tipo"] == "vigilancia") & (periodo["region"] == "México"))]
    grupo_periodo = vista.ordenar_vigilancia(vista.sin_duplicados(vista.del_grupo(periodo)))
    if fuentes_elegidas:
        noticias = noticias[noticias["fuente"].isin(fuentes_elegidas)]
    noticias = aplicar_filtros(noticias)
    ee = noticias[noticias["fuente_id"] == EE]
    otras = noticias[noticias["fuente_id"] != EE]

    m1, m2, m3, m4, m5 = st.columns(5)
    m1.metric("DOF: relevantes", len(dof_rel), help=f"De {len(dof)} publicaciones en el periodo")
    m2.metric("DOF: prioridad alta", int((dof_rel["prioridad"] == "alta").sum()))
    m3.metric("Energía Estratégica", len(ee),
              help=f"{int((ee['region'] == 'México').sum())} sobre México")
    m4.metric("Otras fuentes", len(otras))
    m5.metric("Grupo Canadian Solar", len(grupo_periodo),
              help="Notas del grupo en el periodo (todas las fuentes)")

    # Grupo Canadian Solar: siempre arriba, aunque no haya nada (así se sabe que se revisó)
    st.subheader("🏢 Grupo Canadian Solar")
    if not alarmas_14d.empty:
        st.error(f"**{len(alarmas_14d)} alarma(s) del grupo en los últimos 14 días**\n\n"
                 + lista_alertas(alarmas_14d.head(6)))
    if cot_csiq:
        st.markdown(linea_cotizacion(cot_csiq))
    if grupo_periodo.empty:
        st.caption("Sin notas del grupo (Canadian Solar, CSI Solar, Recurrent Energy, e-STORAGE) en el periodo. "
                   "Detalle, competidores y mercado en la pestaña «🏢 Canadian Solar y mercado».")
    for r in grupo_periodo.itertuples():
        tarjeta_vigilancia(r, vig, resumen=con_resumen)

    # DOF
    st.subheader("📜 Diario Oficial de la Federación")
    if dof.empty:
        st.info("Sin publicaciones del DOF en el periodo (día inhábil o aún no se publica la edición).")
    elif dof_rel.empty:
        st.info(f"Ninguna de las {len(dof)} publicaciones del periodo pasó el filtro.")
    for p in ("alta", "media", "baja"):
        grupo = vista.ordenar_dof(dof_rel[dof_rel["prioridad"] == p])
        if grupo.empty:
            continue
        if p == "baja":   # coincidencias débiles: a mano, pero sin ocupar la portada
            with st.expander(f"{ETIQUETA_PRIORIDAD[p]} ({len(grupo)}): menciones en el texto"):
                for r in grupo.itertuples():
                    tarjeta_dof(r, reglas)
            continue
        st.markdown(f"##### {ETIQUETA_PRIORIDAD[p]} ({len(grupo)})")
        for r in grupo.itertuples():
            tarjeta_dof(r, reglas)
    if not dof.empty:
        with st.expander(f"Todas las publicaciones del DOF del periodo ({len(dof)})"):
            todo = dof.assign(
                Edición=dof["edicion"].map(lambda x: NOMBRE_EDICION.get(x, x)),
                Dependencia=dof.apply(lambda r: r["sigla"] or r["dependencia"].title(), axis=1),
            ).sort_values(["fecha", "edicion", "pagina"], ascending=[False, True, True])
            tabla_enlaces(todo, {"fecha": "Fecha", "Edición": "Edición", "Dependencia": "Dependencia",
                                 "titulo": "Título", "prioridad": "Prioridad", "url": "Enlace"})

    # CENACE: avisos del Área Pública del SIM (≈1 al mes). Discreto: si no hubo
    # nada, una línea con el último, para saber que se revisó.
    st.markdown("##### 🏛️ CENACE · avisos del SIM")
    cenace_p = vista.buscar(periodo[periodo["tipo"] == "cenace"], filtro_texto) if filtro_texto else \
        periodo[periodo["tipo"] == "cenace"]
    if cenace_p.empty:
        previos = items[(items["tipo"] == "cenace") & (items["fecha"] <= hasta.isoformat())]
        linea = "Sin avisos nuevos del CENACE en el periodo."
        if not previos.empty:
            u = previos.sort_values("fecha").iloc[-1]
            linea += (f" El último, del {fecha_corta(u['fecha'])}: [{esc(recortar_txt(u['titulo'], 110))}]"
                      f"({url_md(u['url'])}).")
        st.caption(linea)
    for r in cenace_p.sort_values("fecha", ascending=False).itertuples():
        tarjeta_cenace(r)

    # Energía Estratégica
    st.subheader("⚡ Energía Estratégica")
    if ee.empty:
        st.info("Sin notas de Energía Estratégica en el periodo" + (" con estos filtros." if
                                                                     cats_elegidas or filtro_texto else "."))
    else:
        mx = vista.ordenar_noticias(ee[ee["region"] == "México"], prioridad_fuente)
        intl = vista.ordenar_noticias(ee[ee["region"] != "México"], prioridad_fuente)
        st.markdown(f"##### México ({len(mx)})")
        if mx.empty:
            st.caption("Sin notas sobre México en el periodo.")
        for r in mx.itertuples():
            tarjeta_noticia(r, reglas, con_resumen)
        with st.expander(f"Región e internacional ({len(intl)})", expanded=len(intl) <= 20):
            for r in intl.itertuples():
                tarjeta_noticia(r, reglas, con_resumen)

    # Otras fuentes
    st.subheader("📰 Otras fuentes")
    if otras.empty:
        st.info("Sin notas de otras fuentes en el periodo.")
    else:
        hidro = otras["categorias"].map(vista.solo_hidrocarburos)
        for r in vista.ordenar_noticias(otras[~hidro], prioridad_fuente).itertuples():
            tarjeta_noticia(r, reglas, con_resumen)
        if hidro.any():
            with st.expander(f"Hidrocarburos y gas ({int(hidro.sum())})"):
                for r in vista.ordenar_noticias(otras[hidro], prioridad_fuente).itertuples():
                    tarjeta_noticia(r, reglas, con_resumen)

# --- grupo Canadian Solar y mercado -------------------------------------------------------

with pestana_grupo:
    st.markdown(f"Noticias, comunicados y cotización de **Canadian Solar, CSI Solar, Recurrent Energy y "
                f"e-STORAGE**; sus competidores y el mercado de módulos y baterías. Las alarmas del grupo "
                f"llegan también por correo. Términos y umbrales: "
                f"[config/vigilancia.yaml]({vista.url_repo('/blob/main/config/vigilancia.yaml')}).")
    if not alarmas_14d.empty:
        st.error(f"**Alarmas de los últimos 14 días ({len(alarmas_14d)})**\n\n" + lista_alertas(alarmas_14d))

    st.subheader("📈 Cotización de Canadian Solar (CSIQ)")
    if cot_csiq:
        c1, c2, c3, c4, c5 = st.columns(5)
        c1.metric(f"Cierre {fecha_corta(cot_csiq['fecha'])}", f"${cot_csiq['cierre']:,.2f}",
                  pct(cot_csiq["dia"]) if cot_csiq["dia"] is not None else None)
        c2.metric("5 sesiones", pct(cot_csiq["5d"]))
        c3.metric("20 sesiones", pct(cot_csiq["20d"]))
        c4.metric("Desde el máximo", pct(cot_csiq["desde_maximo"]),
                  help=f"Máximo de ${cot_csiq['maximo']:,.2f} en el historial guardado "
                       f"(desde el {fecha_corta(cot_csiq['primera'])})")
        c5.metric("Mínimo del historial", f"${cot_csiq['minimo']:,.2f}")
        hist = pd.DataFrame((datos.cotizaciones.get("CSIQ") or {}).get("historial") or [])
        hist["fecha"] = pd.to_datetime(hist["fecha"])
        grafica = alt.Chart(hist).mark_line(point=alt.OverlayMarkDef(size=18)).encode(
            x=alt.X("fecha:T", title=None, axis=alt.Axis(format="%d/%m", labelAngle=0)),
            y=alt.Y("cierre:Q", title="Cierre (US$)", scale=alt.Scale(zero=False)),
            tooltip=[alt.Tooltip("fecha:T", title="Fecha", format="%d/%m/%Y"),
                     alt.Tooltip("cierre:Q", title="Cierre (US$)", format=",.2f"),
                     alt.Tooltip("volumen:Q", title="Volumen", format=",")],
        ).properties(height=260)
        st.altair_chart(grafica, width="stretch")
        fuente_cot = (datos.cotizaciones.get("CSIQ") or {}).get("url") or ""
        st.caption(f"Cierres diarios del [sitio de inversionistas de Canadian Solar]({url_md(fuente_cot)}) "
                   "(LSEG, 15 minutos de retraso). Una caída de 8 % o más en un día es alarma.")
    else:
        st.info("La cotización aparece después de la próxima corrida del recolector.")

    vent = st.radio("Periodo", [7, 30, 90, 365], index=1, horizontal=True, key="ventana_grupo",
                    format_func=lambda d: {7: "7 días", 30: "30 días", 90: "90 días", 365: "1 año"}[d])
    reciente = items[items["fecha"] >= (hoy - timedelta(days=int(vent) - 1)).isoformat()]
    if filtro_texto:
        reciente = vista.buscar(reciente, filtro_texto)

    st.subheader("📣 Noticias del grupo")
    grupo = vista.ordenar_vigilancia(vista.sin_duplicados(vista.del_grupo(reciente)))
    oficiales = vista.con_etiqueta(grupo, "oficial")
    prensa = grupo[~grupo.index.isin(oficiales.index)]
    empresas_g = ["Todas"] + vig.grupo
    elegida = st.segmented_control("Empresa", empresas_g, default="Todas", key="empresa_grupo")
    if elegida and elegida != "Todas":
        prensa = vista.con_empresa(prensa, elegida)
        oficiales = vista.con_empresa(oficiales, elegida)
    if prensa.empty:
        st.caption("Sin notas de prensa sobre el grupo en el periodo.")
    for r in prensa.head(150).itertuples():
        tarjeta_vigilancia(r, vig, resumen=con_resumen)
    with st.expander(f"🏛️ Comunicados oficiales y documentos ante la SEC ({len(oficiales)})",
                     expanded=not oficiales.empty and len(oficiales) <= 8):
        if oficiales.empty:
            st.caption("Sin comunicados en el periodo.")
        for r in oficiales.head(100).itertuples():
            tarjeta_vigilancia(r, vig, empresas=False, resumen=con_resumen)

    st.subheader("🏁 Competidores")
    comp = vista.ordenar_vigilancia(vista.sin_duplicados(vista.con_etiqueta(reciente, "competencia")))
    if comp.empty:
        st.caption("Sin notas de competidores en el periodo.")
    else:
        col_mod, col_bat = st.columns(2)
        for col, tipo in ((col_mod, "módulos"), (col_bat, "baterías")):
            with col:
                st.markdown(f"##### {'Módulos' if tipo == 'módulos' else 'Baterías y almacenamiento'}")
                hay = False
                for e in vig.competidores:
                    if e.tipo != tipo:
                        continue
                    sub = vista.con_empresa(comp, e.nombre)
                    if sub.empty:
                        continue
                    hay = True
                    with st.expander(f"{e.nombre} ({len(sub)})"):
                        for r in sub.head(30).itertuples():
                            tarjeta_vigilancia(r, vig, empresas=False, resumen=False)
                if not hay:
                    st.caption("Sin notas en el periodo.")

    st.subheader("🌐 Mercado de módulos y baterías")
    temas = [t for t in vig.temas]
    pestanas_mercado = st.tabs([t.nombre for t in temas])
    for t, pest in zip(temas, pestanas_mercado):
        with pest:
            sub = vista.ordenar_vigilancia(vista.sin_duplicados(vista.con_etiqueta(reciente, t.id)))
            if sub.empty:
                st.caption("Sin notas en el periodo.")
            for r in sub.head(60).itertuples():
                tarjeta_vigilancia(r, vig, resumen=con_resumen)
            if len(sub) > 60:
                st.caption(f"Se muestran 60 de {len(sub)}; la pestaña Buscar trae todas.")

    with st.expander("📬 Avisos por correo"):
        st.markdown(
            "Cuando aparece una **alarma del grupo** (una nota con «chapter 11», «quiebra», «concurso mercantil», "
            "«strategic alternatives»… o una caída de la acción de 8 % o más en un día), la corrida abre un "
            f"[issue en GitHub]({vista.url_repo('/issues?q=label%3A%22alerta+del+grupo%22')}) que menciona a "
            "quien debe enterarse, y GitHub le manda el correo. Para recibirlos también: en el repositorio, "
            "**Watch → Custom → Issues** (o pedir que te agreguen a `avisos.mencionar` en vigilancia.yaml).")
        if datos.avisos:
            for a in reversed(datos.avisos[-10:]):
                st.markdown(f"- {fecha_hora(a.get('cuando'))} · {esc(a.get('titulo'))}")
        else:
            st.caption("Todavía no se ha enviado ningún aviso.")

# --- buscar -----------------------------------------------------------------------------

with pestana_buscar:
    st.markdown("Busca en todo el historial: sin acentos ni mayúsculas, todas las palabras.")
    consulta = st.text_input("Buscar", placeholder="ej. almacenamiento de energía, aranceles módulos, CENACE",
                             key="consulta")
    b1, b2, b3 = st.columns([2, 1, 2])
    with b1:
        primera = date.fromisoformat(datos.meta.get("desde") or (hoy - timedelta(days=30)).isoformat())
        rango_b = st.date_input("Periodo", value=(max(primera, hoy - timedelta(days=90)), hoy),
                                min_value=primera, max_value=hoy, format="DD/MM/YYYY", key="rango_b")
    with b2:
        tipo_b = st.radio("Tipo", ["Todo", "DOF", "CENACE", "Noticias", "Vigilancia"], horizontal=True)
    with b3:
        solo_rel = st.checkbox("DOF: solo lo que pasó el filtro", value=True)
    res = items
    if isinstance(rango_b, tuple) and len(rango_b) == 2:
        res = vista.en_periodo(res, rango_b[0], rango_b[1])
    if tipo_b == "DOF":
        res = res[res["tipo"] == "dof"]
    elif tipo_b == "CENACE":
        res = res[res["tipo"] == "cenace"]
    elif tipo_b == "Noticias":
        res = res[res["tipo"] == "noticia"]
    elif tipo_b == "Vigilancia":
        res = res[(res["tipo"] == "vigilancia") | (res["vigilancia"] != "")]
    if solo_rel:
        res = res[(res["tipo"] != "dof") | (res["prioridad"] != "")]
    res = vista.con_categorias(res, cats_elegidas)
    if fuentes_elegidas:
        res = res[(res["tipo"] == "dof") | res["fuente"].isin(fuentes_elegidas)]
    res = vista.buscar(res, consulta).sort_values(["fecha", "hora"], ascending=False)
    st.markdown(f"**{len(res)}** resultados")
    if not res.empty:
        d1, d2 = st.columns(2)
        d1.download_button("⬇️ Excel", excel(res), file_name=f"sintesis_{hoy.isoformat()}.xlsx",
                           mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")
        d2.download_button("⬇️ CSV", res.drop(columns=["coincidencias"]).to_csv(index=False).encode("utf-8-sig"),
                           file_name=f"sintesis_{hoy.isoformat()}.csv", mime="text/csv")
        for r in res.head(300).itertuples():
            if r.tipo == "dof":
                tarjeta_dof(r, reglas, motivos=False)
            elif r.tipo == "cenace":
                tarjeta_cenace(r, completo=False)
            elif r.tipo == "vigilancia":
                tarjeta_vigilancia(r, vig, resumen=False)
            else:
                tarjeta_noticia(r, reglas, resumen=False)
        if len(res) > 300:
            st.caption("Se muestran los 300 más recientes; el Excel trae todos.")

# --- estado ---------------------------------------------------------------------------

with pestana_estado:
    st.markdown(f"**Última actualización:** {fecha_hora(actualizado)} ({hace(actualizado)}) · "
                f"**Publicaciones guardadas:** {len(items):,} · "
                f"**Desde:** {datos.meta.get('desde') or '—'}")
    filas = []
    for fid, s in sorted((datos.estado.get("fuentes") or {}).items(),
                         key=lambda kv: (kv[1].get("prioridad", 9), kv[1].get("nombre", kv[0]))):
        fallas = int(s.get("fallas_seguidas", 0))
        icono = "✅" if fallas == 0 and not s.get("avisos") else ("⚠️" if fallas == 0 else "❌")
        aviso = "; ".join(s.get("avisos") or [])
        error = (s.get("ultimo_error") or {}).get("mensaje", "") if fallas else ""
        filas.append({
            "": icono, "Fuente": s.get("nombre", fid), "Último ítem": s.get("ultimo_item", ""),
            "Últimos 7 días": s.get("items_7d", 0), "Total": s.get("total", 0),
            "Última corrida sin error": (s.get("ultima_ok") or "")[:16].replace("T", " "),
            "Fallas seguidas": fallas,
            "Aviso o error": error or aviso,
        })
    st.markdown("##### Fuentes")
    if filas:
        st.dataframe(pd.DataFrame(filas), hide_index=True, width="stretch")

    st.markdown("##### DOF por día (últimos 21 días)")
    dof_dias = datos.estado.get("dof_dias") or {}
    tabla = []
    for d in tiempo.dias(hoy - timedelta(days=20), hoy)[::-1]:
        reg = dof_dias.get(d.isoformat()) or {}
        rel = items[(items["tipo"] == "dof") & (items["fecha"] == d.isoformat()) & (items["prioridad"] != "")]
        tabla.append({"Fecha": f"{tiempo.DIAS_CORTOS[d.weekday()]} {d.isoformat()}",
                      "Estado": {"ok": "✅ completo", "sin_edicion": "— sin edición", "parcial": "⏳ parcial",
                                 "error": "❌ error", "reproceso": "⏳ reproceso"}.get(reg.get("estado"), "· pendiente"),
                      "Notas": reg.get("notas", ""), "Relevantes": len(rel),
                      "Ediciones": ", ".join(reg.get("ediciones") or []), "Fuente": reg.get("origen", "")})
    st.dataframe(pd.DataFrame(tabla), hide_index=True, width="stretch")

    st.markdown("##### Últimas corridas")
    corridas = []
    for e in reversed(datos.ejecuciones[-30:]):
        corridas.append({
            "Inicio": (e.get("inicio") or "")[:16].replace("T", " "), "Segundos": e.get("segundos"),
            "Nuevas": e.get("agregados"), "Actualizadas": e.get("actualizados"),
            "Con error": ", ".join(f["id"] for f in e.get("fuentes", []) if not f.get("ok")) or "—",
            "Disparo": e.get("evento", ""),
        })
    if corridas:
        st.dataframe(pd.DataFrame(corridas), hide_index=True, width="stretch")
    st.markdown(f"[Log completo de la última corrida]({vista.url_raw('logs/ultima.log')}) · "
                f"[Historial de corridas en GitHub Actions]({vista.url_repo('/actions')})")

# --- cómo funciona ------------------------------------------------------------------------

with pestana_como:
    st.markdown(f"""
**Qué es.** Una síntesis diaria de lo que publican el **Diario Oficial de la Federación** y la prensa
especializada del sector energético, filtrada para lo que importa al desarrollo de proyectos eléctricos y de
almacenamiento en México.

**Ediciones.** Cada edición sale de lunes a viernes y cubre el día hábil anterior: la del martes cubre el
lunes y la del lunes cubre de viernes a domingo. La edición en curso se va llenando a lo largo del día.

**De dónde sale.**
- **DOF:** todas las publicaciones de cada día (matutina, vespertina y extraordinaria) desde la API oficial del
  SIDOF; si falla, desde el índice clásico de dof.gob.mx.
- **CENACE:** el buzón de notificaciones del Área Pública del SIM (convocatorias y avisos al mercado, más o menos
  uno al mes, que casi nunca pasan por el DOF). Se muestran todos, debajo del DOF.
- **Energía Estratégica** (fuente principal): su sección México y los listados de portada, almacenamiento,
  fotovoltaica y eólica.
- **Otras fuentes:** Global Energy, Mexico Business News, PV Magazine México, Energía a Debate, Energy News MX
  y Energy21.

- **Grupo Canadian Solar y mercado:** comunicados de Canadian Solar (también sus documentos ante la SEC),
  Recurrent Energy y e-STORAGE; el tema «Canadian Solar» de Google Noticias (prensa financiera); PV Tech,
  Energy-Storage.news, pv magazine, pv magazine USA, ESS News y TaiyangNews; y los cierres diarios de la acción
  CSIQ en el sitio de inversionistas de la empresa. De la prensa internacional solo se guarda lo que toca al
  grupo, a sus competidores, al mercado de módulos y baterías o a México.

**Alarmas del grupo.** Una nota del grupo con términos como «chapter 11», «quiebra» o «concurso mercantil», o
una caída de la acción de 8 % o más en un día, sale en rojo arriba de la Síntesis y se avisa por correo (un
issue de GitHub con mención). Las listas están en
[config/vigilancia.yaml]({vista.url_repo('/edit/main/config/vigilancia.yaml')}).

**Cuándo.** Una GitHub Action recolecta a las 5:17, 9:17, 13:17, 17:17 y 21:17 (hora del centro). La de la
madrugada cierra el día anterior, con la edición vespertina del DOF incluida.

**Cómo se filtra (sin IA).** Cada publicación se compara con las reglas de
[config/reglas.yaml]({vista.url_repo('/blob/main/config/reglas.yaml')}): dependencias que publican, términos en el
título y en el texto, y fracciones arancelarias de equipos. Cada publicación del DOF muestra el motivo por el que
aparece. Lo que no pasa el filtro sigue en «Todas las publicaciones del DOF» y en la búsqueda.

**Cómo mejorarla.** Si algo importante no aparece o sobra algo, basta con ajustar las listas de términos de
[reglas.yaml]({vista.url_repo('/edit/main/config/reglas.yaml')}) (DOF y noticias),
[vigilancia.yaml]({vista.url_repo('/edit/main/config/vigilancia.yaml')}) (grupo, competidores, mercado y
alarmas) o las fuentes de [fuentes.yaml]({vista.url_repo('/edit/main/config/fuentes.yaml')}). Al guardar, una
corrida reclasifica todo el historial. También puedes [abrir un issue]({vista.url_repo('/issues/new')}) con el
caso.
""")
    st.markdown("##### Categorías")
    st.dataframe(pd.DataFrame([{"Categoría": c.nombre, "Qué cubre": c.descripcion}
                               for c in reglas.categorias.values()]), hide_index=True, width="stretch")
