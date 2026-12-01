"""CENACE: buzón de notificaciones del Área Pública del SIM."""

from datetime import date

from conftest import RAIZ, URL_CENACE, RedFalsa, contexto, fixture, tabla_vigilancia

from mxenergy.almacen import Almacen
from mxenergy.fuentes.cenace import FuenteCENACE, leer_buzon, titulo_aviso
from mxenergy.recolector import correr

DIC1 = date(2026, 12, 1)
CFG = {"id": "cenace_sim", "url": URL_CENACE, "ventana_dias": 60, "ventana_inicial_dias": 3650}


def test_buzon_del_sim():
    avisos = leer_buzon(fixture("cenace_apsim.html").decode("utf-8"))
    assert [a["fecha"].isoformat() for a in avisos] == ["2026-11-27", "2026-10-27", "2026-10-20", "2026-09-08",
                                                         "2020-04-22", "2019-06-17"]
    conv = avisos[0]
    assert conv["titulo"].startswith("Convocatoria CENACE/DOPS/492/2026 para hacer llegar su manifestación")
    assert conv["url"] == ("https://www.cenace.gob.mx/DocsMEM/OpeMdo/BuzonNotificaciones/"
                           "Of.%20CENACE-DOPS-492-2026.pdf")
    assert conv["mensaje"].endswith("del 15 de abril al 31 de octubre de 2027.") and conv["enlace"] == ""
    viejo = avisos[-1]
    assert viejo["enlace"] == "Oficio CENACE-DOPS-128-2019" and "DECLARACI%C3%93N" in viejo["url"]
    assert viejo["titulo"].startswith("Declaración del Estado Operativo de Emergencia en la Península")


def test_titulo_sin_saludo_ni_fundamento():
    assert titulo_aviso("El CENACE informa sobre el cambio a Horario de Invierno para el MDA 2026.") == \
        "El cambio a Horario de Invierno para el MDA 2026."
    assert titulo_aviso("En cumplimiento de lo dispuesto en el numeral 7.14 del Manual, se informa de las "
                        "Unidades de Central Eléctrica incluidas.") == "Unidades de Central Eléctrica incluidas."


def test_primera_corrida_guarda_todo_y_despues_dos_meses(reglas):
    red = RedFalsa(tabla_vigilancia())
    items = FuenteCENACE(CFG).recolectar(contexto(reglas, red, hoy=DIC1))
    assert len(items) == 6 and all(i["tipo"] == "cenace" and i["sigla"] == "CENACE" for i in items)
    ctx = contexto(reglas, red, hoy=DIC1)
    ctx.fuentes_con_datos = {"cenace_sim"}
    items = FuenteCENACE(CFG).recolectar(ctx)
    assert [i["fecha"] for i in items] == ["2026-11-27", "2026-10-27", "2026-10-20"]
    assert items[0]["id"].startswith("cenace:") and items[0]["hora"] is None


def test_la_sintesis_muestra_el_aviso_en_su_edicion(tmp_path, config, red, monkeypatch):
    from streamlit.testing.v1 import AppTest

    datos = tmp_path / "datos"
    correr(datos, usar_navegador=False, hoy=DIC1, config=config, red=red)
    assert sum(i["tipo"] == "cenace" for i in Almacen(datos).items().values()) == 6
    monkeypatch.setenv("MXENERGY_DATOS", str(datos))
    monkeypatch.setenv("MXENERGY_HOY", DIC1.isoformat())
    at = AppTest.from_file(str(RAIZ / "app.py"), default_timeout=60)
    at.query_params["edicion"] = "2026-11-30"          # la del lunes cubre del viernes 27 al domingo 29
    at.run()
    assert not at.exception
    texto = "\n".join(m.value for m in at.markdown)
    assert "Convocatoria CENACE/DOPS/492/2026" in texto
    at.query_params["edicion"] = "2026-12-01"
    at = AppTest.from_file(str(RAIZ / "app.py"), default_timeout=60)
    at.query_params["edicion"] = "2026-12-01"
    at.run()
    nota = "\n".join(c.value for c in at.caption)
    assert "Sin avisos nuevos del CENACE en el periodo. El último, del vie 27 nov" in nota
