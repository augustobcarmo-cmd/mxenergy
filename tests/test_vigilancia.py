"""Vigilancia del grupo Canadian Solar: etiquetas, fuentes nuevas, cotización y avisos."""

from datetime import date

import yaml
from conftest import (RAIZ, URL_PRECIOS, URL_TEMA, RedFalsa, contexto, fixture, semana_csiq,
                      tabla_vigilancia)

from mxenergy import avisos
from mxenergy.almacen import Almacen
from mxenergy.fuentes.cotizaciones import (FuenteCotizacion, campos_formulario, leer_historico,
                                           movimientos)
from mxenergy.fuentes.dof import FuenteDOF
from mxenergy.fuentes.google_noticias import FuenteGoogleTema, leer_tema
from mxenergy.fuentes.rss import FuenteRSS, leer_feed
from mxenergy.recolector import correr
from mxenergy.vigilancia import conservar, etiquetas_de

DIC1 = date(2026, 12, 1)


# --- reglas de la vigilancia -----------------------------------------------------------

def test_etiquetas_del_grupo_competidores_y_mercado(vigilancia):
    e = vigilancia.etiquetar("Canadian Solar plunges on report it hired advisers, may consider bankruptcy")
    assert e.empresas == ["Canadian Solar"] and e.vigilancia == ["grupo"]
    assert e.alerta == "alarma" and e.motivo == "«bankruptcy»"
    # «Canadian solar» en minúscula no es la empresa
    assert not vigilancia.etiquetar("First Nations group could take majority stake in Canadian solar factory").empresas
    # guion no separable (U+2011), como lo escribe e-STORAGE
    assert vigilancia.etiquetar("e‑STORAGE to Supply 100 MW/200 MWh for OX2").empresas == ["e-STORAGE"]
    e = vigilancia.etiquetar("LONGi transitions 5GW TOPCon plant to BC technology")
    assert e.empresas == ["LONGi"] and set(e.vigilancia) == {"competencia", "modulos"} and not e.alerta
    assert vigilancia.etiquetar("Solar under scrutiny in latest US trade tariff salvo").vigilancia == ["comercio"]
    # un competidor en quiebra se destaca, pero sin correo
    assert vigilancia.etiquetar("Powin files for Chapter 11").alerta == "atencion"
    # nombres propios en un título en mayúsculas del DOF
    e = vigilancia.etiquetar("EDICTO. CONCURSO MERCANTIL DE RECURRENT ENERGY MEXICO DEVELOPMENT")
    assert e.empresas == ["Recurrent Energy"] and e.alerta == "alarma"
    # exclusiones: «First Solar Plant» no es First Solar
    assert not vigilancia.etiquetar("Ghana Commissions First Solar Plant").empresas
    # las etiquetas de la fuente vienen en minúsculas: ahí no se exige la mayúscula
    assert vigilancia.etiquetar("Villameca", etiquetas="bess, canadian solar").empresas == ["Canadian Solar"]
    # la empresa de una fuente oficial se asigna aunque el título no la nombre
    e = vigilancia.etiquetar("NT 20-F: Notification of inability to timely file", empresa="Canadian Solar",
                             oficial=True)
    assert e.vigilancia == ["grupo", "oficial"] and e.alerta == "alarma"


def test_conservar_quita_acentos_y_signos_sin_bajar_mayusculas():
    assert conservar("e‑STORAGE: Compañía (CSIQ)") == "e STORAGE Compania CSIQ"


# --- fuentes ---------------------------------------------------------------------------------

def test_tema_de_google_noticias():
    notas = leer_tema(fixture("gnoticias_tema.html").decode("utf-8"))
    assert len(notas) == 6
    sa = next(n for n in notas if "Rating Downgrade" in n["titulo"])
    assert sa["medio"] == "Seeking Alpha"
    assert sa["url"].startswith("https://news.google.com/read/CBMi")
    assert sa["publicado"].isoformat().startswith("2026-11-28T04:12")      # 10:12 UTC → CDMX
    assert {n["medio"] for n in notas} >= {"Bloomberg.com", "Kalkine", "pv magazine Global"}


def test_fuente_google_guarda_lo_viejo_del_grupo(reglas, vigilancia):
    red = RedFalsa(tabla_vigilancia())
    fuente = FuenteGoogleTema({"id": "gn", "url": URL_TEMA, "ventana_dias": 365, "seccion": "vigilancia"})
    items = fuente.recolectar(contexto(reglas, red, hoy=DIC1, vigilancia=vigilancia))
    assert len(items) == 6 and all(i["tipo"] == "vigilancia" for i in items)
    bloomberg = next(i for i in items if "Guggenheim" in i["titulo"])
    assert bloomberg["fecha"] == "2026-08-26" and bloomberg["fuente"] == "Bloomberg.com · vía Google Noticias"


def test_feed_de_la_sec_con_fechas_cortas():
    entradas = leer_feed(fixture("csiq_sec.xml"))
    assert [e["publicado"].date().isoformat() for e in entradas] == ["2026-11-16", "2026-11-03", "2026-10-29"]
    assert not entradas[0]["con_hora"]
    assert entradas[2]["titulo"].startswith("6-K: Report of foreign issuer")


def test_feed_oficial_sin_hora_y_resumen_limpio(reglas):
    red = RedFalsa(tabla_vigilancia())
    fuente = FuenteRSS({"id": "csiq_sec", "url": "https://investors.canadiansolar.com/rss/sec-filings.xml",
                        "paginar": False, "ventana_dias": 60, "seccion": "vigilancia"})
    items = fuente.recolectar(contexto(reglas, red, hoy=DIC1))
    assert len(items) == 3 and all(i["hora"] is None for i in items)
    com = leer_feed(fixture("csiq_comunicados.xml"))[1]
    assert "&nbsp;" not in com["resumen"] and "Canadian Solar" in com["resumen"]


def test_precios_del_sitio_de_inversionistas():
    filas = leer_historico(fixture("csiq_semana_2026-11-16.html").decode("utf-8"))
    assert [f["fecha"] for f in filas] == ["2026-11-16", "2026-11-17", "2026-11-18", "2026-11-19", "2026-11-20"]
    assert filas[-1] == {"fecha": "2026-11-20", "cierre": 6.02, "volumen": 11310294, "apertura": 7.9,
                         "maximo": 7.9, "minimo": 5.71}
    form = campos_formulario(fixture("csiq_historico.html").decode("utf-8"))
    assert form["menus"]["date_month"].endswith("[CSIQ_O][date_month]")
    assert form["datos"]["form_id"] == "historical_lookup_form" and form["datos"]["url"] == ""


def test_cotizacion_arma_historial_y_detecta_caidas(reglas, vigilancia):
    red = RedFalsa(tabla_vigilancia(), post={URL_PRECIOS: semana_csiq})
    estado: dict = {}
    fuente = FuenteCotizacion({"simbolo": "CSIQ", "url": URL_PRECIOS, "empresa": "Canadian Solar",
                               "semanas_historial": 6, "espera": 0})
    items = {i["id"]: i for i in fuente.recolectar(contexto(reglas, red, estado=estado, hoy=DIC1,
                                                            vigilancia=vigilancia))}
    hist = estado["cotizaciones"]["CSIQ"]["historial"]
    assert hist[0]["fecha"] == "2026-11-09" and hist[-1]["fecha"] == "2026-11-30" and len(hist) == 15
    alarmas = {k for k, v in items.items() if v["alerta"] == "alarma"}
    assert alarmas == {"cot:CSIQ:2026-11-17", "cot:CSIQ:2026-11-20", "cot:CSIQ:2026-11-24",
                       "cot:CSIQ:2026-11-30"}
    nov20 = items["cot:CSIQ:2026-11-20"]
    assert nov20["titulo"] == "CSIQ cae 24.9 % en un día: cierra en $6.02 (antes $8.02) el 20/11/2026"
    assert nov20["vigilancia"] == "grupo,cotizacion" and nov20["empresas"] == "Canadian Solar"
    # con historial suficiente, las corridas siguientes solo piden dos semanas
    assert len([u for u in red.pedidas if u.startswith("POST")]) == 6
    assert len(fuente.semanas_a_pedir([{}] * 60, DIC1)) == 2


def test_caida_de_cinco_sesiones_solo_el_dia_que_cruza():
    cierres = [10, 9.7, 9.4, 9.1, 8.8, 8.5, 8.4, 8.3]
    hist = [{"fecha": f"2026-11-{i + 1:02d}", "cierre": c} for i, c in enumerate(cierres)]
    m = movimientos(hist, {"caida_dia": -8, "caida_5d": -15, "subida_dia": 15})
    assert [(x["fecha"], x["nivel"]) for x in m] == [("2026-11-06", "atencion")]


def test_dof_guarda_menciones_del_grupo_en_el_cuerpo(reglas, vigilancia):
    ctx = contexto(reglas, RedFalsa({}), vigilancia=vigilancia)
    nota = {"cod": 1, "titulo": "EDICTO dirigido a la empresa", "dependencia": "AVISOS JUDICIALES",
            "poder": "AV", "aviso": True, "edicion": "MAT", "pagina": "1"}
    texto = ("Estados Unidos Mexicanos\nJuzgado Primero de Distrito\nEDICTO\n"
             "Se declara el concurso mercantil de RECURRENT ENERGY MEXICO DEVELOPMENT, S. DE R.L. DE C.V.")
    item = FuenteDOF({}).construir(ctx, nota, date(2026, 11, 23), texto)
    assert "vig:RECURRENT ENERGY" in item["coincidencias"]
    from mxenergy.recolector import etiquetar
    etiquetar(item, vigilancia)
    assert item["empresas"] == "Recurrent Energy" and item["alerta"] == "alarma"


# --- corrida completa y avisos ---------------------------------------------------------------

def test_corrida_con_vigilancia_avisa_una_sola_vez(tmp_path, config, red):
    datos = tmp_path / "datos"
    r = correr(datos, usar_navegador=False, hoy=DIC1, config=config, red=red)
    items = Almacen(datos).items()
    vig = {i["id"]: i for i in items.values() if i["tipo"] == "vigilancia"}
    titulos = {i["titulo"] for i in vig.values()}
    assert "LONGi transitions 5GW TOPCon plant to BC technology" in titulos
    assert "CIP reaches financial close on Mexico’s largest solar-plus-storage cluster" in titulos  # México
    assert "First Nations group could take majority stake in Canadian solar factory" not in titulos
    assert not any("Villameca" in t for t in titulos)                     # fuera de la ventana inicial
    assert "Canadian Solar Working With Guggenheim on Options for Recurrent" in titulos
    estado = Almacen(datos).leer_json("estado.json")
    assert estado["fuentes"]["pv_tech"]["detalles"]["descartadas"] >= 1
    assert estado["version_vigilancia"]
    sec = [i for i in vig.values() if i["fuente_id"] == "csiq_sec"]
    assert sec and all(etiquetas_de(i) >= {"grupo", "oficial"} for i in sec)

    aviso = r["aviso"]
    assert aviso and aviso["n"] == 2 and not aviso["prueba"]
    assert aviso["titulo"].startswith("⚠️ Grupo Canadian Solar: CSIQ cae 8.2 % en un día")
    assert "@augustobcarmo-cmd" in aviso["cuerpo"] and "CSIQ cae 14.9 %" in aviso["cuerpo"]
    assert "Todo en Inteligencia MX" in aviso["cuerpo"] and "streamlit" not in aviso["cuerpo"]
    assert Almacen(datos).leer_json("cotizaciones.json")["CSIQ"]["historial"][-1]["cierre"] == 5.05
    assert len(Almacen(datos).leer_json("avisos.json")) == 1

    r2 = correr(datos, usar_navegador=False, hoy=DIC1, config=config, red=red)
    assert r2["aviso"] is None                                            # ya se avisó
    r3 = correr(datos, usar_navegador=False, hoy=DIC1, config=config, red=red, probar_aviso=True)
    assert r3["aviso"]["prueba"] and r3["aviso"]["titulo"].startswith("🧪 Prueba de aviso")
    assert "Lo más reciente del grupo" in r3["aviso"]["cuerpo"]


def test_vigilancia_nueva_reetiqueta_el_historial(tmp_path, config, red):
    datos = tmp_path / "datos"
    correr(datos, usar_navegador=False, hoy=DIC1, config=config, red=red)
    reglas_v = yaml.safe_load((RAIZ / "config" / "vigilancia.yaml").read_text(encoding="utf-8"))
    # X-ELIO aparece en notas del 18 de noviembre, que ya no se vuelven a bajar
    reglas_v["competidores"].append({"nombre": "X-ELIO", "tipo": "baterías", "terminos": ["x elio"]})
    ruta = tmp_path / "vigilancia.yaml"
    ruta.write_text(yaml.safe_dump(reglas_v, allow_unicode=True), encoding="utf-8")
    r = correr(datos, usar_navegador=False, hoy=DIC1, config=config, red=red, vigilancia_ruta=ruta)
    assert r["registro"]["reclasificados"] > 0
    items = Almacen(datos).items().values()
    assert any("X-ELIO" in (i["empresas"] or "") for i in items)


def test_aviso_marca_lo_enviado_y_olvida_lo_viejo(vigilancia):
    items = {"a": {"id": "a", "alerta": "alarma", "vigilancia": "grupo", "fecha": "2026-11-30",
                   "titulo": "Canadian Solar files for Chapter 11", "url": "https://x"},
             "b": {"id": "b", "alerta": "alarma", "vigilancia": "grupo", "fecha": "2026-10-01",
                   "titulo": "Viejo", "url": "https://y"},
             "c": {"id": "c", "alerta": "atencion", "vigilancia": "grupo", "fecha": "2026-11-30",
                   "titulo": "Downgrade", "url": "https://z"}}
    estado = {"avisos_enviados": {"zzz": "2026-01-01T00:00:00-06:00"}}
    nuevas = avisos.nuevas_alarmas(items, estado, vigilancia, DIC1, "2026-12-01T09:17:00-06:00")
    assert [n["id"] for n in nuevas] == ["a"]
    assert set(estado["avisos_enviados"]) == {"a"}
    aviso = avisos.armar(nuevas, vigilancia, {})
    assert aviso["titulo"] == "⚠️ Grupo Canadian Solar: Canadian Solar files for Chapter 11"


def test_app_muestra_el_grupo_y_el_mercado(tmp_path, config, red, monkeypatch):
    from streamlit.testing.v1 import AppTest

    datos = tmp_path / "datos"
    correr(datos, usar_navegador=False, hoy=DIC1, config=config, red=red)
    monkeypatch.setenv("MXENERGY_DATOS", str(datos))
    monkeypatch.setenv("MXENERGY_HOY", DIC1.isoformat())
    at = AppTest.from_file(str(RAIZ / "app.py"), default_timeout=60)
    at.run()
    assert not at.exception
    errores = "\n".join(e.value for e in at.error)
    assert "alarma(s) del grupo" in errores and "CSIQ cae 8.2 %" in errores
    texto = "\n".join(m.value for m in at.markdown)
    assert "**CSIQ** $5.05 al cierre" in texto
    assert "Canadian Solar Inc. expected to post a loss of 83 cents a share" in texto   # edición del 1-dic
    assert "Grupo Canadian Solar" in [h.value.split(" ", 1)[1] for h in at.subheader if " " in h.value]
    assert any(m.label.startswith("Cierre ") and m.value == "$5.05" for m in at.metric)
    expanders = [e.label for e in at.expander]
    assert "LONGi (1)" in expanders
    assert any(lbl.startswith("🏛️ Comunicados oficiales") for lbl in expanders)
    assert "Google, Malaysian utility TNB" not in texto                                 # descartada
    # la vigilancia también se busca
    at.radio(key="ventana_grupo").set_value(365).run()
    assert not at.exception
    texto = "\n".join(m.value for m in at.markdown)
    assert "Canadian Solar Working With Guggenheim on Options for Recurrent" in texto
