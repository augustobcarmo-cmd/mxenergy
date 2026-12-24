"""CNE, CFE (SCOEE) y SEMARNAT: lectura de sus documentos, qué se guarda y qué pasa de una corrida a otra."""

import json
import re
from datetime import date, datetime, timedelta

import pytest
from conftest import (CFG_CFE, CFG_CNE, CFG_SEMARNAT, URL_SCOEE, RedFalsa, Respuesta, contexto, fixture, post_oficiales, tabla_oficiales)

from mxenergy import tiempo
from mxenergy.almacen import Almacen
from mxenergy.fuentes import oficial
from mxenergy.fuentes.cfe import (FuenteCFE, adjudicatario, leer_ficha, leer_lista, lista_documentos, nombre_procedimiento)
from mxenergy.fuentes.cne import DATOS_ABIERTOS, FuenteCNE, leer_articulo, leer_listado, leer_listas, leer_orden, leer_pdfs, paginas_pdf
from mxenergy.fuentes.semarnat import FuenteSEMARNAT, leer_consulta, leer_gaceta, leer_reuniones, nombre_proyecto, url_documento, url_gaceta
from mxenergy.recolector import correr, reclasificar
from mxenergy.red import ErrorRed
from mxenergy.texto import capitalizar, empresa, oracion

DIC23 = date(2026, 12, 23)


def por_id(items):
    return {i["id"]: i for i in items}


def ctx_dic(reglas, red, estado=None, hoy=DIC23, hora=5, **kw):
    c = contexto(reglas, red, estado=estado, hoy=hoy, **kw)
    c.ahora = datetime(hoy.year, hoy.month, hoy.day, hora, 17, tzinfo=tiempo.TZ)
    return c


# --- textos en mayúsculas -----------------------------------------------------------

@pytest.mark.parametrize("crudo, limpio", [
    ("GRUPO ENERGETICO DEL NORTE SA DE CV", "GRUPO ENERGETICO DEL NORTE, S.A. de C.V."),
    ("Arroyo Viento del Norte, S. de R. L. de C. V.,", "Arroyo Viento del Norte, S. de R.L. de C.V."),
    ("MINAS DE SAN NICOLAS S.A.P.I. DE.C.V.", "MINAS DE SAN NICOLAS, S.A.P.I. de C.V."),
    ("CONSTRUCTORA DEL PACIFICO, S, DE R. L. DE C. V.", "CONSTRUCTORA DEL PACIFICO, S. de R.L. de C.V."),
    ("Comisión Federal de Electricidad", "Comisión Federal de Electricidad"),
])
def test_razon_social(crudo, limpio):
    assert empresa(crudo) == limpio


def test_nombres_y_parrafos_en_mayusculas():
    assert capitalizar("CENTRAL FOTOVOLTAICA EL PALMAR") == "Central Fotovoltaica El Palmar"
    assert capitalizar("SUBESTACION ELECTRICA (SE) EL PALMAR BANCO 3") == "Subestación Eléctrica (SE) El Palmar Banco 3"
    assert capitalizar("P18-OR1 SUMINISTRO DE ENERGIA EN 115 KV") == "P18-OR1 Suministro de Energía en 115 kV"
    s = oracion("CONSTRUCCION DE UNA CENTRAL DE 120 MW EN EL MUNICIPIO DE LA PAZ, BAJA CALIFORNIA SUR. SE CONECTA A LA SE OLAS ALTAS.", ("LA PAZ",))
    assert s.startswith("Construcción de una central de 120 MW en el municipio de La Paz, Baja California Sur. Se conecta a la SE Olas Altas")


# --- con qué fecha se guarda lo que se publica tarde ----------------------------------

@pytest.mark.parametrize("oficial_, hora, esperada", [
    (date(2026, 12, 22), 5, date(2026, 12, 22)),       # la síntesis del 23 cubre el 22 y a las 5 todavía no se lee
    (date(2026, 12, 22), 13, DIC23),                   # a la 1 ya se leyó: va en la siguiente
    (DIC23, 13, DIC23),
    (date(2026, 12, 15), 5, DIC23),                    # el orden del día de una sesión de la semana pasada
])
def test_lo_que_llega_tarde_cae_en_una_sintesis_sin_leer(reglas, oficial_, hora, esperada):
    ctx = ctx_dic(reglas, RedFalsa(), hora=hora)
    assert oficial.fecha_visible(ctx, oficial_) == esperada
    assert oficial.fecha_visible(ctx, oficial_, historial=True) == oficial_


def test_certificado_intermedio_de_la_cfe():
    texto = open(oficial.certificados(), encoding="utf-8", errors="replace").read()
    assert texto.count("BEGIN CERTIFICATE") > 100 and oficial.INTERMEDIOS.read_text(encoding="utf-8").strip() in texto


def test_no_se_mandan_datos_del_proyecto(reglas):
    """A los sitios oficiales se va con un cliente genérico, sin la dirección del repositorio."""
    vistos = []

    class Espia(RedFalsa):
        def get(self, url, **kw):
            vistos.append(kw)
            return super().get(url, **kw)

        def post(self, url, data=None, **kw):
            vistos.append(kw)
            return super().post(url, data, **kw)

    red = Espia(tabla_oficiales(), post=post_oficiales())
    for fuente in (FuenteCNE(CFG_CNE), FuenteCFE(CFG_CFE), FuenteSEMARNAT(CFG_SEMARNAT)):
        fuente.recolectar(ctx_dic(reglas, red))
    assert vistos and all(k["headers"]["User-Agent"] == oficial.AGENTE and k["respaldo"] is False for k in vistos)
    assert "github" not in oficial.AGENTE


# --- SEMARNAT -------------------------------------------------------------------------

def test_gaceta_ecologica():
    g = leer_gaceta(fixture("semarnat_gaceta.pdf"))
    assert (g["numero"], g["anio"], g["fecha"], g["avisos"]) == (62, 2026, date(2026, 12, 17), [])
    p = {x["clave"]: x for x in g["proyectos"]}
    assert len(p) == 13
    palmar = p["03BS2026E0064"]
    assert palmar["tipo"] == "ingreso" and palmar["lugar"] == "dgira" and palmar["entidad"] == "BAJA CALIFORNIA SUR"
    assert palmar["proyecto"] == "CENTRAL FOTOVOLTAICA EL PALMAR" and palmar["promovente"].startswith("EL PALMAR ENERGIA RENOVABLE")
    assert "FOTOVOLTAIC" in palmar["texto"] and "Ejército Nacional" not in palmar["texto"]
    resuelto = p["14JA2024E0118"]
    assert resuelto["tipo"] == "resolutivo" and resuelto["ingreso"] and resuelto["resolucion"] > resuelto["ingreso"]
    assert p["03BS2026TD084"]["lugar"] == "oficina"
    assert g["consultas"] == [{"pagina": 3, "clave": "14JA2026E0120", "proyecto": "CCC GUADALAJARA", "municipio": "ACATLÁN DE JUÁREZ",
                               "entidad": "JALISCO", "promovente": "COMISIÓN FEDERAL DE ELECTRICIDAD", "desde": "2026-12-18",
                               "hasta": "2027-02-03"}]


def test_gaceta_con_el_formato_anterior():
    """Hasta el 2 de julio de 2026 la tabla iba con líneas en vez de recuadros, y la fecha, con «a»."""
    g = leer_gaceta(fixture("semarnat_gaceta_anterior.pdf"))
    assert (g["numero"], g["fecha"], g["avisos"]) == (20, date(2026, 4, 30), [])
    p = {x["clave"]: x for x in g["proyectos"]}
    assert len(p) == 12
    camino = p["11GU2026E0028"]
    assert camino["proyecto"] == "CAMINO REAL" and camino["ingreso"] == "2026-04-22" and camino["modalidad"] == "MIA REGIONAL"
    assert camino["promovente"] == "ATLAS RENEWABLE ENERGY DESARROLLOS MÉXICO, S.A.P.I. DE C.V." and "238.14 MW" in camino["texto"]
    resuelto = p["08CI2019E0094"]
    assert (resuelto["tipo"], resuelto["proyecto"], resuelto["resolucion"], resuelto["vigencia"]) == ("resolutivo", "LOS SANTOS SOLAR II", "2026-02-19", "NO APLICA")


def test_consulta_publica_escrita_en_minusculas():
    g = leer_gaceta(fixture("semarnat_consulta.pdf"))
    assert g["consultas"] == [{"pagina": 1, "clave": "23QR2026E0035", "proyecto": "FIDEICOMISO AERODERIVADAS, UNIDADES AERODERIVADAS RIVIERA MAYA CENTRAL TURBOGÁS NIZÚC",
                               "promovente": "Comisión Federal de Electricidad", "municipio": "Benito Juárez", "entidad": "Quintana Roo",
                               "desde": "2026-11-04", "hasta": "2026-12-02"}] and not g["avisos"]


def test_datos_de_una_consulta_publica():
    c = leer_consulta(['C ONSULTA P ÚBLICA DEL P ROYECTO “D ESALADORA M ARINA”', 'DE CONFORMIDAD CON LA LEY, RESPECTO DEL PROYECTO DENOMINADO “DESALADORA MARINA”, QUE SE',
                       'LOCALIZARÁ EN EL MUNICIPIO DE LA PAZ, ESTADO DE BAJA CALIFORNIA SUR, PROMOVIDO POR LA EMPRESA CLUB DE YATES, S.A. DE C.V. REGISTRADO CON LA CLAVE DE',
                       'PROYECTO 03BS2026HD057. DURANTE EL PERÍODO DEL 1 AL 28 DE OCTUBRE DE 2026, A FIN DE QUE CUALQUIER INTERESADO'])
    assert c == {"clave": "03BS2026HD057", "proyecto": "DESALADORA MARINA", "promovente": "CLUB DE YATES, S.A. DE C.V.", "municipio": "LA PAZ",
                 "entidad": "BAJA CALIFORNIA SUR", "desde": "2026-10-01", "hasta": "2026-10-28"}
    # Sin municipio ni promovente en el texto: el estado sale de la clave, y el año que falta, de la otra fecha.
    c = leer_consulta(['CONSULTA PÚBLICA DEL PROYECTO “X-1 SOLAR”, PROMOVIDO POR EL REGISTRADO CON LA CLAVE DE PROYECTO 18NA2026E0004. DURANTE EL PERIODO DEL 18 DE DICIEMBRE',
                       'AL 3 DE FEBRERO DE 2027, A FIN DE'])
    assert (c["proyecto"], c["promovente"], c["entidad"], c["desde"], c["hasta"]) == ("X-1 SOLAR", "", "Nayarit", "2026-12-18", "2027-02-03")


def test_fe_de_erratas_de_la_gaceta(reglas):
    """La gaceta repite la fila equivocada («Dice») y la buena («Debe decir»): solo cuenta la buena."""
    g = leer_gaceta(fixture("semarnat_errata.pdf"))
    corregidas = [p for p in g["proyectos"] if p.get("corrige")]
    assert [(p["clave"], p["promovente"]) for p in corregidas] == [("26SO2025MD036", "GAZPAH,S.A. DE C.V.")]
    assert "26SO2026MD036" not in {p["clave"] for p in g["proyectos"]}
    # Las filas van numeradas: si falta alguna, se avisa (aquí faltan las páginas de en medio).
    assert g["avisos"] == ["Página 2: después de la fila 6 viene la 23"]
    fuente = FuenteSEMARNAT(CFG_SEMARNAT)
    item = fuente._item(ctx_dic(reglas, RedFalsa({})), {**g, "url": url_gaceta(28, 2026), "nombre": "DGIRA/0028/26"}, corregidas[0], g["fecha"])
    assert item["titulo"].startswith("Corrige los datos del ingreso a evaluación ambiental: Despojo de Minerales")


def test_reunion_publica_de_informacion(reglas):
    g = leer_gaceta(fixture("semarnat_reunion.pdf"))
    assert not g["proyectos"] and not g["avisos"] and len(g["reuniones"]) == 1
    reunion = g["reuniones"][0]
    assert (reunion["clave"], reunion["dia"], reunion["promovente"]) == ("03BS2026U0030", "2026-09-01", "Hermandad en Armonía, A.C.")
    fuente = FuenteSEMARNAT(CFG_SEMARNAT)
    ctx = ctx_dic(reglas, RedFalsa({url_gaceta(41, 2026): fixture("semarnat_reunion.pdf")}))
    g = fuente._leer(ctx, 41, 2026)
    assert g["nombre"] == "DGIRA/0041/26" and fuente.avisos == []         # una gaceta solo con el aviso de la reunión está completa
    fuente.conocidas = {"03BS2026U0030"}                       # como si su ingreso hubiera sido de energía
    item, = fuente._items(ctx, g, True)
    assert item["tipo_doc"] == "Reunión pública" and item["prioridad"] == "alta" and item["fecha"] == "2026-08-25"
    assert "Se hace el 1 sep 2026 en Centro de Convenciones de La Paz" in item["resumen"]
    datos = oficial.datos_de(item)
    assert datos["dia"] == "2026-09-01" and not {"desde", "hasta"} & set(datos)       # no es el plazo de la consulta: el sitio los distingue por esto
    # Si se cancela, la fecha que trae el aviso es la de la reunión que ya no se hace.
    aviso = [(1, "REUNIÓN PÚBLICA DE INFORMACIÓN DEL PROYECTO “X-1 SOLAR” QUE SE LLEVARÁ A CABO EL DÍA 8 DE SEPTIEMBRE DE 2026")]
    assert [(r["dia"], r["cambio"]) for a in (aviso, [*aviso, (1, "SE CANCELA")]) for r in leer_reuniones(a)] == [("2026-09-08", ""), (None, "se cancela")]
    fuente.conocidas = set()
    assert fuente._items(ctx, g, True) == []


def test_nombre_de_proyecto_sin_formulas():
    assert nombre_proyecto("MANIFESTACIÓN DE IMPACTO AMBIENTAL MODALIDAD PARTICULAR DEL PROYECTO PARQUE SOLAR LAS LOMAS") == "Parque Solar Las Lomas"
    assert nombre_proyecto("PARQUE EÓLICO EL GUAJILLO UBICADO EN EL MUNICIPIO DE REYNOSA") == "Parque Eólico El Guajillo"
    assert nombre_proyecto("AERODERIVADAS, UBICADAS EN LA CENTRAL TURBOGAS CANCUN") == "Aeroderivadas, Ubicadas en la Central Turbogas Cancun"
    assert nombre_proyecto("LINEA DE TRANSMISION PARQUE SOLAR JALISCO - SE PALO ALTO") == "Línea de Transmisión Parque Solar Jalisco - SE Palo Alto"
    assert nombre_proyecto("P20-PE1: REFORZAMIENTO DE LA RED DEL CORREDOR INDUSTRIAL MERIDA – UMAN") == "P20-PE1: reforzamiento de la red del corredor industrial Mérida – Umán"
    assert nombre_proyecto("CENTRAL FV HORCONES, CON FOLIO DE ACUSE DE RECEPCION SEGUNDA CONVOCATORIA") == "Central FV Horcones"


def test_de_la_gaceta_solo_lo_del_sector(reglas):
    red = RedFalsa(tabla_oficiales())
    ctx = ctx_dic(reglas, red)
    items = por_id(FuenteSEMARNAT(CFG_SEMARNAT).recolectar(ctx))
    assert set(items) == {"semarnat:03BS2026E0063:ingreso:0062-26", "semarnat:03BS2026E0064:ingreso:0062-26", "semarnat:03BS2026E0065:ingreso:0062-26",
                          "semarnat:14JA2024E0118:resolutivo:0062-26", "semarnat:14JA2026E0120:consulta:0062-26"}
    palmar = items["semarnat:03BS2026E0064:ingreso:0062-26"]
    assert palmar["titulo"] == "Ingresa a evaluación ambiental: Central Fotovoltaica El Palmar (Los Cabos, Baja California Sur)"
    assert palmar["url"] == url_gaceta(62, 2026) + "#page=1" and palmar["fecha"] == "2026-12-17" and palmar["prioridad"] == "alta"
    assert oficial.datos_de(palmar)["clave"] == "03BS2026E0064" and "electricidad" in palmar["categorias"]
    resuelto = items["semarnat:14JA2024E0118:resolutivo:0062-26"]
    assert "La gaceta no dice el sentido del resolutivo" in resuelto["resumen"]
    consulta = items["semarnat:14JA2026E0120:consulta:0062-26"]
    assert consulta["tipo_doc"] == "Consulta pública" and "del 18 dic 2026 al 3 feb 2027" in consulta["resumen"]


def test_la_gaceta_siguiente_se_pide_por_su_numero(reglas):
    red = RedFalsa(tabla_oficiales())
    estado = {}
    FuenteSEMARNAT(CFG_SEMARNAT).recolectar(ctx_dic(reglas, red, estado))
    pedidas = [int(m.group(1)) for u in red.pedidas if (m := re.search(r"gaceta_(\d+)", u))]
    assert pedidas == [62, 63, 64, 65, 61, 60, 59]          # las siguientes, hasta tres sin publicar, y tres del historial
    assert estado["oficiales"]["semarnat"]["leidas"] == {"2026": {"62": "2026-12-17"}}

    # Una semana después sale la 64 (la 63 no se publicó todavía): se guarda con la fecha en que apareció.
    red.tabla[url_gaceta(64, 2026)] = fixture("semarnat_gaceta.pdf")
    ctx = ctx_dic(reglas, red, estado, hoy=date(2026, 12, 29))
    ctx.fuentes_con_datos = {"semarnat_gaceta"}
    items = FuenteSEMARNAT(CFG_SEMARNAT).recolectar(ctx)
    assert {i["fecha"] for i in items} == {"2026-12-29"} and all(":0064-26" in i["id"] for i in items)
    assert estado["oficiales"]["semarnat"]["sin_publicar"]["2026"]["63"] == 1

    # En enero se sigue pidiendo la última del año que terminó.
    red.pedidas.clear()
    FuenteSEMARNAT(CFG_SEMARNAT).recolectar(ctx_dic(reglas, red, estado, hoy=date(2027, 1, 4)))
    assert url_gaceta(65, 2026) in red.pedidas and url_gaceta(1, 2027) in red.pedidas


def test_estudios_y_resolutivos_de_cada_tramite(reglas):
    tabla = tabla_oficiales()
    red, estado = RedFalsa(tabla), {}
    items = FuenteSEMARNAT(CFG_SEMARNAT).recolectar(ctx_dic(reglas, red, estado))
    de = {i["id"].split(":")[2]: i["id"].split(":")[1] for i in items}             # una clave por clase de trámite
    ingreso, resuelto = de["ingreso"], de["resolutivo"]
    assert url_documento("23QR2021E0072", "resolutivos").endswith("/documentos/qroo/resolutivos/2021/23QR2021E0072.pdf")

    # En la primera corrida no había nada publicado. A los tres días no se vuelve a buscar; a la semana, sí.
    guardados, pedidos = {i["id"]: i for i in items}, lambda: [u for u in red.pedidas if "dgiraDocs" in u]
    assert "documentos" not in {k for k, v in estado["oficiales"]["semarnat"].items() if v}
    red.tabla |= {url_documento(ingreso, "estudios"): b"%PDF-1.6", url_documento(resuelto, "estudios"): b"%PDF-1.4",
                  url_documento(resuelto, "resolutivos"): ErrorRed("HTTP 403", 403)}
    for dias, busca in ((3, False), (7, True)):
        red.pedidas.clear()
        ctx = ctx_dic(reglas, red, estado, hoy=DIC23 + timedelta(days=dias))
        ctx.existentes = guardados
        FuenteSEMARNAT(CFG_SEMARNAT).recolectar(ctx)
        assert bool(pedidos()) is busca
    hay = estado["oficiales"]["semarnat"]["documentos"]
    assert hay == {ingreso: {"estudios": url_documento(ingreso, "estudios")}, resuelto: {"estudios": url_documento(resuelto, "estudios")}}

    # Lo que ya está no se vuelve a pedir, y lo que el sitio negó tampoco.
    red.pedidas.clear()
    ctx = ctx_dic(reglas, red, estado, hoy=DIC23 + timedelta(days=20))
    ctx.existentes = guardados
    FuenteSEMARNAT(CFG_SEMARNAT).recolectar(ctx)
    assert pedidos() and not any(ingreso in u or resuelto in u for u in pedidos())


def test_si_la_lectura_se_corta_no_se_pierde_ninguna_gaceta(reglas):
    """Cada gaceta se guarda en cuanto se lee: si el sitio se cae a la mitad, quedan las leídas y lo demás se pide en la corrida siguiente."""
    red, estado = RedFalsa(tabla_oficiales()), {}
    red.tabla |= {url_gaceta(61, 2026): fixture("semarnat_gaceta.pdf"), url_gaceta(60, 2026): ErrorRed("ConnectionError: reset")}
    fuente = FuenteSEMARNAT(CFG_SEMARNAT)
    items = fuente.recolectar(ctx_dic(reglas, red, estado))
    leidas = {f"{int(n):04d}-26" for n in estado["oficiales"]["semarnat"]["leidas"]["2026"]}
    assert leidas == {"0062-26", "0061-26"} == {i["id"].split(":")[3] for i in items} and "Se interrumpió" in fuente.avisos[-1]
    red.tabla[url_gaceta(60, 2026)] = fixture("semarnat_gaceta.pdf")
    items = FuenteSEMARNAT(CFG_SEMARNAT).recolectar(ctx_dic(reglas, red, estado))
    assert {i["id"].split(":")[3] for i in items} == {"0060-26"}


def test_una_gaceta_danada_no_detiene_a_las_demas(reglas):
    red, estado = RedFalsa(tabla_oficiales()), {}
    red.tabla |= {url_gaceta(63, 2026): b"%PDF-1.6 cortado a la mitad", url_gaceta(64, 2026): fixture("semarnat_gaceta.pdf")}
    fuente = FuenteSEMARNAT(CFG_SEMARNAT)
    items = fuente.recolectar(ctx_dic(reglas, red, estado))
    assert {i["id"].split(":")[3] for i in items} == {"0062-26", "0064-26"} and "DGIRA/0063/26" in fuente.avisos[0]
    assert estado["oficiales"]["semarnat"]["sin_publicar"]["2026"]["63"] == 1        # se vuelve a pedir
    # Si le faltan filas o no trae nada que se entienda, se anuncia completa.
    red = RedFalsa({url_gaceta(62, 2026): fixture("semarnat_errata.pdf")})
    revisar, = [i for i in FuenteSEMARNAT(CFG_SEMARNAT).recolectar(ctx_dic(reglas, red, {})) if i["tipo_doc"] == "Gaceta"]
    assert revisar["titulo"] == "Gaceta Ecológica DGIRA/0062/26: hay partes que no se pudieron leer" and revisar["prioridad"] == "alta"
    # Si no se entiende ninguna, algo cambió: es un error y cuenta para la alerta.
    red.tabla = {u: b"%PDF-1.6 otra cosa" for u in red.tabla if "gaceta" in u}
    with pytest.raises(RuntimeError, match="ninguna gaceta"):
        FuenteSEMARNAT(CFG_SEMARNAT).recolectar(ctx_dic(reglas, red, {}))


def test_un_sitio_lento_no_se_come_la_corrida(reglas, monkeypatch):
    """Cada fuente tiene unos minutos por corrida: lo que no alcanza queda para la siguiente, sin perder nada ni contarlo como falla."""
    reloj = [0.0]
    monkeypatch.setattr(oficial.time, "monotonic", lambda: reloj[0])

    class RedLenta(RedFalsa):
        def get(self, *a, **kw):
            reloj[0] += tarda
            return super().get(*a, **kw)

        def post(self, *a, **kw):
            reloj[0] += tarda
            return super().post(*a, **kw)

    for clase, cfg, clave, tarda in ((FuenteCNE, CFG_CNE, "cne", 60), (FuenteCFE, CFG_CFE, "cfe", 120), (FuenteSEMARNAT, CFG_SEMARNAT, "semarnat", 120)):
        tabla = tabla_oficiales() | {url_gaceta(n, 2026): fixture("semarnat_gaceta.pdf") for n in (60, 61)}
        entera = por_id(clase(cfg).recolectar(ctx_dic(reglas, RedFalsa(tabla, post=post_oficiales()), {})))
        red, estado, junto, corridas = RedLenta(tabla, post=post_oficiales()), {}, {}, 0
        while corridas < 8 and set(junto) != set(entera):
            antes, corridas = red.peticiones, corridas + 1
            fuente = clase(cfg)
            junto |= por_id(fuente.recolectar(ctx_dic(reglas, red, estado)))
            assert (red.peticiones - antes - 1) * tarda < 60 * oficial.MINUTOS, clave
            assert set(junto) == set(entera) or any("minutos" in a for a in fuente.avisos), clave
        assert corridas > 1 and {i: v["fecha"] for i, v in junto.items()} == {i: v["fecha"] for i, v in entera.items()}, clave
        assert not estado["oficiales"][clave].get("fallas"), clave


def test_si_el_sinat_no_responde_es_un_error(reglas):
    red = RedFalsa({url_gaceta(62, 2026): ErrorRed("ConnectionError: reset")})
    with pytest.raises(ErrorRed):
        FuenteSEMARNAT(CFG_SEMARNAT).recolectar(ctx_dic(reglas, red))


# --- CNE --------------------------------------------------------------------------------

def test_orden_del_dia_de_la_cne():
    o = leer_orden(paginas_pdf(fixture("cne_sesion_ordinaria.pdf")))
    assert (o["sesion"], o["fecha"]) == ("23ª Sesión Ordinaria", date(2026, 12, 15))
    assert [t["tema"] for t in o["temas"][:7]] == ["I", "II", "III", "IV.1", "IV.2", "V.1", "V.2"]
    iv2 = o["temas"][4]
    assert iv2["materia"] == "electricidad" and iv2["grupo"] == "Dos solicitudes de permiso de generación de energía eléctrica"
    assert iv2["texto"].startswith("Una solicitud presentada por Comisión Federal de Electricidad, para su central C.C.C. Riviera Maya")


def test_archivo_de_gob_mx():
    fichas = leer_listado(fixture("cne_documentos.js").decode("utf-8"))
    sesion = next(f for f in fichas if f["titulo"] == "Sesión del mes de Diciembre de 2026")
    assert sesion["url"] == "https://www.gob.mx/cne/documentos/sesion-del-mes-de-diciembre-de-2026" and sesion["fecha"].year == 2026
    pdfs = leer_pdfs(fixture("cne_sesion_del_mes.html").decode("utf-8"))
    assert [p["nombre"][-27:-4] for p in pdfs] == ["03_de_diciembre_de_2026", "09_de_diciembre_de_2026", "15_de_diciembre_de_2026"]
    texto = leer_articulo(fixture("cne_comunicado.html").decode("utf-8"))
    assert texto.startswith("Los seis proyectos representan una capacidad neta de 649 MW")
    listas = leer_listas(fixture("cne_datos_abiertos.html").decode("utf-8"))
    assert max(x["mes"] for x in listas if x["clase"] == "generación de energía eléctrica") == "2026-09"


def test_sesiones_de_la_cne(reglas):
    red, estado = RedFalsa(tabla_oficiales()), {}
    items = FuenteCNE(CFG_CNE).recolectar(ctx_dic(reglas, red, estado))
    temas = [i for i in items if oficial.datos_de(i).get("sesion")]
    assert {i["fecha"] for i in temas} == {"2026-11-05", "2026-12-15"}         # la primera carga conserva las fechas de las sesiones
    titulos = {i["titulo"]: i for i in temas}
    cfe = titulos["Permiso de generación: Comisión Federal de Electricidad, central C.C.C. Riviera Maya - Valladolid "
                  "(generación para el Mercado Eléctrico Mayorista)"]
    assert cfe["tipo_doc"] == "Permiso de generación" and cfe["prioridad"] == "alta" and cfe["url"].endswith("#page=1")
    assert "no dice qué se resolvió" in cfe["resumen"] and "aprob" not in cfe["titulo"].lower()
    migra = titulos["Migración de permiso: Arroyo Viento del Norte, S. de R.L. de C.V. (E/2107/GEN/2018)"]
    assert oficial.datos_de(migra) == {"sesion": "23ª Sesión Ordinaria", "fecha_oficial": "2026-12-15", "tema": "V.1",
                                       "empresa": "Arroyo Viento del Norte, S. de R.L. de C.V.", "permisos": ["E/2107/GEN/2018"]}
    assert migra["etiquetas"] == "Orden del día de la 23ª Sesión Ordinaria del 15 dic 2026 · E/2107/GEN/2018"      # que se vea que apenas se pidió
    revoca = titulos["Revocación de permiso: Termo WTE, S.A. de C.V. (E/2003/GEN/2017)"]      # está en verificación, no en electricidad
    assert revoca["prioridad"] == "alta"
    assert any("(Segunda Convocatoria)" in t for t in titulos)
    # De hidrocarburos y de lo administrativo, nada.
    assert not any(re.search(r"petrol[íi]fero|gas natural|gas licuado|Acta de la", t) for t in titulos)
    assert estado["oficiales"]["cne"]["ultima_sesion"] == "2026-12-15"


def test_comunicados_y_listas_de_la_cne(reglas):
    red, estado = RedFalsa(tabla_oficiales()), {}
    items = FuenteCNE(CFG_CNE).recolectar(ctx_dic(reglas, red, estado))
    sueltos = {i["titulo"][:40]: i for i in items if not oficial.datos_de(i).get("sesion")}
    seis = sueltos["CNE aprueba seis permisos para proyectos"]
    assert seis["tipo_doc"] == "Comunicado" and seis["fecha"] == "2026-11-06" and seis["prioridad"] == "alta" and "649 MW" in seis["resumen"]
    assert not any("petrolíferos" in t or "Gasoducto" in t for t in sueltos)
    # La lista de permisos que ya estaba no se anuncia; la del mes siguiente, sí.
    assert not any(i["id"].startswith("cne:lista") for i in items)
    red.tabla[DATOS_ABIERTOS] = fixture("cne_datos_abiertos.html").replace(b"septiembre de 2026", b"octubre de 2026")
    items = FuenteCNE(CFG_CNE).recolectar(ctx_dic(reglas, red, estado, hoy=date(2027, 1, 12)))
    assert [i["titulo"] for i in items] == ["La CNE actualiza la lista de permisos otorgados de generación de energía eléctrica, a octubre de 2026"]


def test_actas_de_la_cne(reglas):
    """Las actas se agregan meses después a la página de su mes, sin cambiarle la fecha: cuenta el día en que se subió cada una."""
    red, estado = RedFalsa(tabla_oficiales()), {}
    pagina = "https://www.gob.mx/cne/documentos/acta-de-las-sesiones-del-mes-de-junio-de-2026"
    entera = red.tabla[pagina]
    red.tabla[pagina] = re.sub(rb"<li[^>]*tabindex=\"3\".*?</li>", b"", entera, flags=re.S)
    actas = lambda **kw: {i["titulo"].removeprefix("La CNE publica el acta de la "): i for i in FuenteCNE(CFG_CNE).recolectar(ctx_dic(reglas, red, estado, **kw)) if i["tipo_doc"] == "Acta"}  # noqa: E731
    primera = actas()
    assert {t: i["fecha"] for t, i in primera.items()} == {"2ª Sesión Extraordinaria de 2026": "2026-07-03", "5ª Sesión Ordinaria de 2026": "2026-07-08",
                                                          "3ª Sesión Extraordinaria de 2026": "2026-11-24"}
    quinta = primera["5ª Sesión Ordinaria de 2026"]                     # esta no está en gob.mx, sino en cne.gob.mx
    assert quinta["id"] == "cne:acta:2026-5so" and quinta["url"].startswith("https://www.cne.gob.mx/DOCUMENTOS%20CNE/") and quinta["prioridad"] == "media"
    assert estado["oficiales"]["cne"]["actas"]["pdf"]["2026 5ª Sesión Ordinaria"] == quinta["url"]
    assert estado["oficiales"]["cne"]["ultima_sesion"] == "2026-12-15"
    # Se revisan una vez al día; la que se agrega entra con el día en que aparece.
    red.tabla[pagina] = entera
    assert actas() == {}
    assert {t: i["fecha"] for t, i in actas(hoy=date(2026, 12, 24)).items()} == {"6ª Sesión Ordinaria de 2026": "2026-12-24"}


def test_una_sesion_que_no_se_entiende_se_anuncia_completa(reglas):
    red, estado = RedFalsa(tabla_oficiales()), {}
    ordinaria = next(u for u in red.tabla if "Sesi_n_Ordinaria" in u)
    red.tabla[ordinaria] = fixture("semarnat_reunion.pdf")                # un PDF que no es un orden del día
    fuente = FuenteCNE(CFG_CNE)
    suelto, = [i for i in fuente.recolectar(ctx_dic(reglas, red, estado)) if i["tipo_doc"] == "Orden del día"]
    assert suelto["titulo"] == "Orden del día de la CNE: Sesión Ordinaria del 15 de diciembre de 2026" and suelto["url"] == ordinaria
    assert suelto["prioridad"] == "alta" and "No se pudo separar por temas" in fuente.avisos[0]
    # Si el archivo no abre se intenta diez veces, y a la décima también se anuncia.
    red.tabla[ordinaria], estado = ErrorRed("HTTP 500", 500), {}
    veces = [sum(i["tipo_doc"] == "Orden del día" for i in FuenteCNE(CFG_CNE).recolectar(ctx_dic(reglas, red, estado))) for _ in range(11)]
    assert veces == [0] * 9 + [1, 0]


def test_la_pagina_del_mes_se_vuelve_a_abrir(reglas):
    """La CNE agrega el PDF de cada sesión a la página del mes sin cambiarle la fecha."""
    red, estado = RedFalsa(tabla_oficiales()), {}
    mes = "https://www.gob.mx/cne/documentos/sesion-del-mes-de-diciembre-de-2026"
    entera = red.tabla[mes]
    red.tabla[mes] = re.sub(rb"<li[^>]*tabindex=\"2\".*?</li>", b"", entera, flags=re.S)
    antes = FuenteCNE(CFG_CNE).recolectar(ctx_dic(reglas, red, estado, hoy=date(2026, 12, 14)))
    assert not any(oficial.datos_de(i).get("fecha_oficial") == "2026-12-15" for i in antes)
    red.tabla[mes] = entera
    nuevos = FuenteCNE(CFG_CNE).recolectar(ctx_dic(reglas, red, estado))
    assert nuevos and {oficial.datos_de(i)["fecha_oficial"] for i in nuevos} == {"2026-12-15"}
    assert {i["fecha"] for i in nuevos} == {"2026-12-23"}       # la sesión fue hace ocho días: entra en la síntesis que falta leer
    assert FuenteCNE(CFG_CNE).recolectar(ctx_dic(reglas, red, estado)) == []


def test_la_primera_carga_de_la_cne_recorre_el_archivo(reglas):
    """Hacia atrás hasta `desde`, aunque sean varias páginas; si una no abre, la corrida siguiente la recorre otra vez."""
    red, estado, cfg = RedFalsa(tabla_oficiales()), {}, {**CFG_CNE, "desde": "2026-09-01", "paginas_iniciales": 12}
    documentos, abril = "https://www.gob.mx/cne/archivo/documentos?page=", "/cne/documentos/acta-de-las-sesiones-del-mes-de-abril-de-2026"
    red.tabla["https://www.gob.mx/cne/archivo/prensa?page=2"] = b""                # no hay más comunicados

    def correr():
        antes = len(red.pedidas)
        items = FuenteCNE(cfg).recolectar(ctx_dic(reglas, red, estado))
        return items, [u.removeprefix(documentos) for u in red.pedidas[antes:] if u.startswith(documentos)]

    items, hojas = correr()
    assert items and hojas == ["1", "2"] and not estado["oficiales"]["cne"]["historial_completo"]
    ficha = '<article><time date=\\"{} 10:00:00\\"><\\/time><h2>{}<\\/h2><a class=\\"small-link\\" href=\\"{}\\">Continuar leyendo<\\/a><\\/article>'
    red.tabla[documentos + "2"] = (ficha.format("2026-09-02", "Acta de las sesiones del mes de Abril de 2026", abril)
                                   + ficha.format("2026-08-20", "Calendario de días inhábiles", "/cne/documentos/calendario"))
    pdf = "https://www.gob.mx/cms/uploads/attachment/file/1/CNE-ACT-4.SE-2026.pdf"
    red.tabla["https://www.gob.mx" + abril] = f'<a href="{pdf}">4SE</a>'
    red.tabla[pdf] = Respuesta(b"%PDF-1.7", {"Last-Modified": "Wed, 15 Jul 2026 20:15:52 GMT"})
    items, hojas = correr()
    assert [(i["titulo"][-32:], i["fecha"]) for i in items] == [("4ª Sesión Extraordinaria de 2026", "2026-07-15")] and hojas == ["1", "2"]
    assert estado["oficiales"]["cne"]["historial_completo"]
    assert correr() == ([], ["1"])


def test_una_pagina_caida_no_tumba_a_la_cne(reglas):
    red, estado = RedFalsa(tabla_oficiales()), {}
    ordinaria = next(u for u in red.tabla if "Sesi_n_Ordinaria" in u)
    pdf = red.tabla.pop(ordinaria)
    fuente = FuenteCNE(CFG_CNE)
    items = fuente.recolectar(ctx_dic(reglas, red, estado))
    assert items and len(fuente.avisos) == 1 and "No abrió" in fuente.avisos[0]
    red.tabla[ordinaria] = pdf
    items = FuenteCNE(CFG_CNE).recolectar(ctx_dic(reglas, red, estado))
    assert {i["fecha"] for i in items} == {"2026-12-15"}        # seguía siendo parte del historial
    assert estado["oficiales"]["cne"]["historial_completo"] and not estado["oficiales"]["cne"]["fallas"]


# --- CFE --------------------------------------------------------------------------------

def test_lista_y_ficha_del_scoee():
    p = {x["numero"]: x for x in leer_lista(json.loads(fixture("cfe_lista.json")))}
    assert len(p) == 5 and p["COEE-0040-2026"]["publicado"] == "2026-12-16T00:47" and p["COEE-0031-2026"]["estado"] == "Concluido"
    assert p["COEE-0024-2026"]["adjudicado"] == "Sonsuz Desarrollos, S.A. de C.V. (consorcio de 3)"
    assert adjudicatario("ASE950101AB1 - ASELEC ELECTRICIDAD SA DE CV,") == "Aselec Electricidad, S.A. de C.V." and adjudicatario(None) == ""
    assert nombre_procedimiento(p["COEE-0031-2026"]) == "proceso competitivo, Baja California"
    f = leer_ficha(fixture("cfe_ficha_0025.html").decode("utf-8"))
    assert f["numero"] == "COEE-0025-2026" and f["estado"] == "Vigente"
    assert f["fechas"]["Apertura de ofertas técnicas"] == "2026-12-21T10:00" and f["fechas"]["Conclusión del procedimiento"] == "2027-01-26"
    acta = next(d for d in f["documentos"] if d["nombre"] == "Acta de Apertura de Propuestas Técnicas")
    assert acta["fecha"] == "2026-12-21" and acta["id"]


def test_lista_de_documentos_sin_partes_repetidas():
    d = [{"nombre": n} for n in ("Anexo 2.part01.rar", "Anexo 2.part02.rar", "ACTA DE FALLO.pdf", "Acta de fallo.pdf")]
    assert lista_documentos(d) == "Anexo 2 (2 partes) y Acta de fallo"
    assert lista_documentos([{"nombre": f"Documento {x}"} for x in "abcdefg"]).endswith("Documento e y 2 más")


def test_procedimientos_de_la_cfe(reglas):
    red, estado = RedFalsa(tabla_oficiales(), post=post_oficiales()), {}
    fuente = FuenteCFE(CFG_CFE)
    items = por_id(fuente.recolectar(ctx_dic(reglas, red, estado)))
    assert fuente.detalles["procedimientos"] == 5 and not fuente.avisos
    nuevo = items["cfe:COEE-0040-2026:2026-12-16"]
    assert nuevo["titulo"] == "Nuevo procedimiento COEE-0040-2026: Central de Generación CCC “Salamanca II”" and nuevo["prioridad"] == "alta"
    assert "apertura de ofertas técnicas, 25 ene 2027 a las 10:00" in nuevo["resumen"]
    fallo = items["cfe:COEE-0031-2026:2026-12-22"]
    assert fallo["titulo"] == "Fallo de COEE-0031-2026: proceso competitivo, Baja California" and fallo["tipo_doc"] == "Fallo"
    assert items["cfe:COEE-0025-2026:2026-11-05"]["tipo_doc"] == "Visita al sitio" and "transmision" in items["cfe:COEE-0025-2026:2026-11-05"]["categorias"]
    # Sin cambios no hay publicaciones, y los cerrados se miran una vez al día.
    red.pedidas.clear()
    assert FuenteCFE(CFG_CFE).recolectar(ctx_dic(reglas, red, estado)) == []
    assert red.pedidas.count(f"POST {URL_SCOEE}Procedure/Details") == 2


def test_lo_que_cambia_en_un_procedimiento(reglas):
    lista = json.loads(fixture("cfe_lista.json"))
    red, estado = RedFalsa(tabla_oficiales(), post=post_oficiales(lista)), {}
    FuenteCFE(CFG_CFE).recolectar(ctx_dic(reglas, red, estado))
    # Se mueve la apertura y sube un acta de aclaraciones; más tarde, el mismo día, otra.
    base = fixture("cfe_ficha_0040.html").decode("utf-8")
    fila = ('<div class="panel"><div class="panel-heading"><b>Anexos</b></div><table><thead><tr><th>Archivo</th><th>Descripción</th><th>Fecha</th><th></th></tr></thead>'
            "<tbody>{}</tbody></table></div>")
    acta = "<tr><td>{0}.pdf</td><td>{0}</td><td>28/12/2026</td><td><a onclick=\"descargarAnexoConToken('{1}')\"></a></td></tr>"
    movida = base.replace("25/01/2027 10:00", "29/01/2027 10:00")
    assert movida != base
    ficha1 = movida.replace("</body>", fila.format(acta.format("Acta de aclaraciones", "a-1")) + "</body>")
    red.tabla_post.update(post_oficiales(lista, {"COEE-0040-2026": ficha1}))
    lunes = date(2026, 12, 28)
    uno = FuenteCFE(CFG_CFE).recolectar(ctx_dic(reglas, red, estado, hoy=lunes, hora=13))
    assert [(i["id"], i["tipo_doc"]) for i in uno] == [("cfe:COEE-0040-2026:2026-12-28", "Cambio de fechas")]
    assert uno[0]["titulo"].startswith("Cambian las fechas de COEE-0040-2026") and uno[0]["etiquetas"] == "COEE-0040-2026 · Aclaraciones"
    assert "Apertura de ofertas técnicas: 29 ene 2027 a las 10:00 (antes, 25 ene 2027 a las 10:00)" in uno[0]["resumen"]
    ficha2 = movida.replace("</body>", fila.format(acta.format("Acta de aclaraciones", "a-1") + acta.format("Respuestas", "a-2")) + "</body>")
    red.tabla_post.update(post_oficiales(lista, {"COEE-0040-2026": ficha2}))
    dos = FuenteCFE(CFG_CFE).recolectar(ctx_dic(reglas, red, estado, hoy=lunes, hora=21))
    assert dos[0]["id"] == uno[0]["id"] and dos[0]["tipo_doc"] == "Cambio de fechas"        # se suma a la misma publicación
    assert "Documentos: Acta de aclaraciones y Respuestas" in dos[0]["resumen"] and "(antes, 25 ene 2027" in dos[0]["resumen"]

    # Cambia de estado: se avisa aunque la ficha no traiga nada más.
    otra = [{**f, "EstadoProcedimiento": "Cancelado"} if f["Numero"].strip() == "COEE-0040-2026" else f for f in lista]
    red.tabla_post.update(post_oficiales(otra, {"COEE-0040-2026": ficha2}))
    tres = FuenteCFE(CFG_CFE).recolectar(ctx_dic(reglas, red, estado, hoy=date(2026, 12, 29)))
    assert tres[0]["titulo"].startswith("COEE-0040-2026 pasa a cancelado") and "Pasó de vigente a cancelado" in tres[0]["resumen"]


def test_si_el_scoee_se_cierra_a_media_carga(reglas):
    """Lo que se alcanzó a leer se guarda; lo demás queda para la corrida siguiente, con sus fechas."""
    fichas = post_oficiales()
    detalle, cuenta = fichas[f"{URL_SCOEE}Procedure/Details"], []

    def cierra(datos):
        cuenta.append(1)
        return ErrorRed("HTTP 403", 403) if len(cuenta) > 2 else detalle(datos)

    red, estado = RedFalsa(tabla_oficiales(), post={**fichas, f"{URL_SCOEE}Procedure/Details": cierra}), {}
    fuente = FuenteCFE(CFG_CFE)
    assert fuente.recolectar(ctx_dic(reglas, red, estado)) and "No se abrió la ficha de 3" in fuente.avisos[0]
    assert len(estado["oficiales"]["cfe"]["procedimientos"]) == 2 and estado["oficiales"]["cfe"]["cargando"]
    red.tabla_post.update(fichas)
    items = FuenteCFE(CFG_CFE).recolectar(ctx_dic(reglas, red, estado, hoy=date(2026, 12, 24)))
    assert "cfe:COEE-0025-2026:2026-10-28" in por_id(items) and not estado["oficiales"]["cfe"]["cargando"]
    red.tabla_post[f"{URL_SCOEE}Procedure/Details"] = lambda d: ErrorRed("HTTP 403", 403)
    with pytest.raises(RuntimeError):
        FuenteCFE(CFG_CFE).recolectar(ctx_dic(reglas, red, estado, hoy=date(2026, 12, 26)))


# --- corrida completa ---------------------------------------------------------------------

def test_corrida_con_las_cinco_fuentes_oficiales(tmp_path, config, red, reglas):
    datos = tmp_path / "datos"
    r = correr(datos, usar_navegador=False, hoy=DIC23, config=config, red=red)["registro"]
    assert {f["id"] for f in r["fuentes"] if f["ok"]} >= {"dof", "cenace_sim", "cne", "cfe_scoee", "semarnat_gaceta"}
    items = Almacen(datos).items()
    cuenta = {t: sum(i["tipo"] == t for i in items.values()) for t in ("cne", "cfe", "semarnat")}
    assert cuenta["semarnat"] == 5 and cuenta["cfe"] > 5 and cuenta["cne"] > 20
    assert all(i["prioridad"] and i["categorias"] and i["sigla"] for i in items.values() if i["tipo"] in oficial.TIPOS)
    assert set(json.loads((datos / "oficiales.json").read_text(encoding="utf-8"))) == {"cne", "cfe", "semarnat"}
    otra = correr(datos, usar_navegador=False, hoy=DIC23, config=config, red=red)["registro"]
    assert not [f for f in otra["fuentes"] if f["id"] in ("cne", "cfe_scoee", "semarnat_gaceta") and (f["agregados"] or f["actualizados"])]
    # Reclasificar con las mismas reglas no cambia nada: la prioridad sale del tipo de documento.
    assert reclasificar({k: v for k, v in items.items() if v["tipo"] in oficial.TIPOS}, reglas, "x") == 0
