"""Normalización de texto para las reglas y la búsqueda."""

from __future__ import annotations

import re
import unicodedata

_NO_ALFANUM = re.compile(r"[^a-z0-9.]+")
# Un punto solo se conserva entre dígitos (8541.43); el resto es puntuación.
_PUNTO_SUELTO = re.compile(r"(?<!\d)\.|\.(?!\d)")


def sin_acentos(s: str) -> str:
    s = unicodedata.normalize("NFKD", s or "")
    return "".join(c for c in s if not unicodedata.combining(c))


def normalizar(s: str | None) -> str:
    """Minúsculas, sin acentos, solo letras, números y puntos entre dígitos."""
    if not s:
        return ""
    s = _NO_ALFANUM.sub(" ", sin_acentos(s).lower())
    s = _PUNTO_SUELTO.sub(" ", s)
    return " ".join(s.split())


def recortar(s: str | None, n: int) -> str:
    """Primeros n caracteres sin cortar palabras, con «…» si se recortó."""
    s = " ".join((s or "").split())
    if len(s) <= n:
        return s
    corte = s[:n].rsplit(" ", 1)[0]
    return corte.rstrip(",;:.") + "…"


def html_a_texto(html: str | None) -> str:
    """Texto visible de un fragmento HTML (sin scripts ni estilos)."""
    if not html:
        return ""
    from selectolax.lexbor import LexborHTMLParser

    arbol = LexborHTMLParser(html)
    for nodo in arbol.css("script, style, noscript"):
        nodo.decompose()
    raiz = arbol.body or arbol.root
    if raiz is None:
        return ""
    texto = raiz.text(separator="\n", strip=True)
    texto = texto.replace("\xa0", " ")
    texto = re.sub(r"[ \t]+", " ", texto)
    return re.sub(r"\n{2,}", "\n", texto).strip()


# --- textos que llegan en mayúsculas (Gaceta Ecológica, portal de la CFE) ------------------

_ARTICULOS = {"el", "la", "las", "los"}
_MENORES = {"a", "al", "ante", "bajo", "con", "de", "del", "desde", "e", "en", "entre", "hacia", "hasta", "lo", "mediante", "ni",
            "o", "para", "por", "que", "según", "sin", "sobre", "su", "sus", "u", "un", "una", "y"} | _ARTICULOS
_SIGLAS = {"BESS", "CCC", "CCI", "CEL", "CELS", "CENACE", "CENAGAS", "CFE", "CFV", "CNE", "CONAGUA", "CTG", "DTU", "FV", "GCR",
           "GN", "GNL", "LAT", "LT", "LTI", "MEM", "MIA", "PE", "PEMEX", "PFV", "POI", "PS", "PV", "RNT", "SAE", "SAEE", "SEMARNAT",
           "SENER", "SET", "SICT",
           "II", "III", "IV", "VI", "VII", "VIII", "IX", "XI", "XII"}
# Unidades: las primeras no se confunden con nada; las otras solo lo son detrás de un número.
_UNIDADES = {"MW": "MW", "MWH": "MWh", "GWH": "GWh", "KWH": "kWh", "MWP": "MWp", "MWAC": "MWac", "MWCA": "MWca", "MWDC": "MWdc",
             "MWCD": "MWcd", "MWE": "MWe", "GW": "GW", "KW": "kW", "KWP": "kWp", "KV": "kV", "KVA": "kVA", "MVA": "MVA",
             "MVAR": "MVAr"}
_UNIDADES_TRAS_NUMERO = {"KM": "km", "HA": "ha", "M": "m", "M2": "m²", "M²": "m²", "M3": "m³", "M³": "m³", "W": "W", "WP": "Wp",
                         "V": "V", "HZ": "Hz"}
_PALABRA = re.compile(r"[^\W\d_]+(?:\.[^\W\d_]+)*\.?|\d+", re.UNICODE)
# Claves que se dejan como vienen: «P18-OR1», «COEE-0031-2026», «03BS2026E0064», «MIA-R».
_CLAVES = re.compile(r"\b(?:[A-Z]{1,4}\d{2}-[A-Z]{2,3}\d{0,2}|[A-Z]{3,5}-\d{4}-\d{4}|\d{2}[A-Z]{2}\d{4}[A-Z]{1,2}\d{3,4}|MIA-[RP])\b")
# «SE» es subestación junto a «la», entre paréntesis o al empezar; si sigue un verbo es el pronombre.
_VERBO_TRAS_SE = re.compile(r"^\s+(?:encuentra|ubica|localiza|realiza|pretende|desarrolla|requiere|construy|contempla|considera|compone|"
                            r"conforma|integra|instala|propone|describe|removera|afecta|entrega|destina|utiliza|ocupa|lleva|hara|"
                            r"tiene|trata|basa|divide|\w+ra\b|\w+ran\b)", re.I)
# Nombres propios que se repiten en estos textos.
_PROPIOS = ("Comisión Federal de Electricidad", "Centro Nacional de Control de Energía", "Comisión Nacional de Energía",
            "Secretaría de Energía", "Sistema Eléctrico Nacional", "Red Nacional de Transmisión", "Golfo de México", "Ciudad de México",
            "Estado de México", "Aguascalientes", "Baja California Sur", "Baja California", "Campeche", "Chiapas", "Chihuahua",
            "Coahuila", "Colima", "Durango", "Guanajuato", "Guerrero", "Hidalgo", "Jalisco", "Michoacán", "Morelos", "Nayarit",
            "Nuevo León", "Oaxaca", "Puebla", "Querétaro", "Quintana Roo", "San Luis Potosí", "Sinaloa", "Sonora", "Tabasco",
            "Tamaulipas", "Tlaxcala", "Veracruz", "Yucatán", "Zacatecas", "México",
            # ciudades que salen seguido en los nombres de las obras
            "Acapulco", "Altamira", "Cancún", "Celaya", "Ciudad Juárez", "Ciudad Obregón", "Coatzacoalcos", "Cozumel", "Culiacán",
            "Ensenada", "Guadalajara", "Guaymas", "Hermosillo", "Irapuato", "La Paz", "Los Cabos", "Los Mochis", "Manzanillo",
            "Matamoros", "Mazatlán", "Mérida", "Mexicali", "Monterrey", "Nogales", "Nuevo Laredo", "Playa del Carmen",
            "Puerto Vallarta", "Reynosa", "Riviera Maya", "Salamanca", "Saltillo", "Silao", "Tampico", "Tijuana", "Toluca", "Torreón",
            "Tulum", "Umán", "Valladolid", "Villahermosa")

# Palabras del sector que en mayúsculas suelen venir sin acento.
_ACENTOS = [(re.compile(r"\b(\w+(?:[csx]|st))ion\b", re.I), r"\1ión"),
            *((re.compile(rf"\b({a}){b}({c})\b", re.I), rf"\1{d}\2") for a, b, c, d in (
                ("energ", "i", "as?", "í"), ("energ", "e", "tic[oa]s?", "é"), ("bater", "i", "as?", "í"), ("tecnolog", "i", "as?", "í"), ("ingenier", "i", "as?", "í"),
                ("compañ", "i", "as?", "í"), ("el", "e", "ctric[oa]s?", "é"), ("hidroel", "e", "ctric[oa]s?", "é"),
                ("termoel", "e", "ctric[oa]s?", "é"), ("e", "o", "lic[oa]s?", "ó"), ("l", "i", "neas?", "í"), ("m", "e", "xico", "é"),
                ("hidr", "a", "ulic[oa]s?", "á"), ("t", "e", "rmic[oa]s?", "é"), ("geot", "e", "rmic[oa]s?", "é"),
                ("hidr", "o", "geno", "ó"), ("p", "u", "blic[oa]s?", "ú"), ("t", "e", "cnic[oa]s?", "é"), ("garc", "i", "a", "í")))]

# Razones sociales: «S.A. DE C.V.», «SA de CV», «S, DE R. L. DE C. V.», «S.A.P.I. DE.C.V.»…
_CV = r"\s*,?\s*DE\s*\.?\s*C\s*\.?\s*V\b\.?"
_RAZONES = [(re.compile(r"[\s,]*\b" + forma + _CV, re.I), limpia) for forma, limpia in (
    (r"S\s*\.?\s*A\s*\.?\s*P\s*\.?\s*I\b\s*\.?", ", S.A.P.I. de C.V."),
    (r"S\s*\.?\s*A\s*\.?\s*B\b\s*\.?", ", S.A.B. de C.V."),
    (r"S\s*\.?\s*A\b\s*\.?", ", S.A. de C.V."),
    (r"S\s*[.,]?\s*(?:DE|D\.?)\s*R\s*\.?\s*L\b\s*\.?", ", S. de R.L. de C.V."))]


def empresa(s: str | None) -> str:
    """Razón social con la abreviatura escrita siempre igual: «Fluxo Energy, S.A. de C.V.»."""
    s = " ".join((s or "").split())
    for patron, limpia in _RAZONES:
        s, n = patron.subn(limpia, s)
        if n:
            break
    s = re.sub(r"\bComisión Federal de Electricidad,? E\s*\.?\s*P\s*\.?\s*E\b\s*\.?", "Comisión Federal de Electricidad", s)
    return s.strip(" ,;")


def acentuar(s: str) -> str:
    """Pone el acento a las palabras más comunes que llegan sin él («Energia» → «Energía»)."""
    for patron, cambio in _ACENTOS:
        s = patron.sub(cambio, s)
    return s


def _abreviatura(p: str) -> bool:
    """«S.A.», «C.V.», «L.T.», «S.E.»: letras sueltas con punto, siempre en mayúsculas."""
    return "." in p and all(len(x) == 1 for x in p.rstrip(".").split("."))


def _unidad(p: str, antes: str) -> str | None:
    limpia = p.rstrip(".")
    u = _UNIDADES.get(limpia.upper())
    if u is None and re.search(r"\d\s*$", antes):
        u = _UNIDADES_TRAS_NUMERO.get(limpia.upper())
    return u + p[len(limpia):] if u else None


def _protegido(s: str):
    """¿Esa posición cae dentro de una clave?"""
    tramos = [m.span() for m in _CLAVES.finditer(s)]
    return lambda i: any(a <= i < b for a, b in tramos)


def _es_subestacion(antes: str, despues: str) -> bool:
    if re.search(r"[(/–-]\s*$", antes) or re.search(r"\b(?:la|las|una|dos|nueva|futura|de|en|y|a)\s+$", antes, re.I):
        return not _VERBO_TRAS_SE.match(sin_acentos(despues))
    return not antes.strip()


def capitalizar(s: str | None) -> str:
    """Nombre propio a partir de un texto en mayúsculas: «Parque Eólico El Guajillo», «Banco de Granito del Norte»."""
    s = empresa(s)
    salida, fin, anterior, protegido = [], 0, "", _protegido(s)
    for m in _PALABRA.finditer(s):
        p, antes = m.group(0), s[:m.start()]
        previo = s[fin:m.start()]
        salida.append(previo)
        fin = m.end()
        limpia = p.rstrip(".")
        abre = not anterior or bool(re.search(r"[“\"«(:.;/-]\s*$", previo))
        if p.isdigit() or protegido(m.start()):
            n = p
        elif _abreviatura(p) or (limpia.isupper() and limpia in _SIGLAS):
            n = p
        elif limpia.isupper() and (u := _unidad(p, antes)):
            n = u
        elif limpia == "SE" and _es_subestacion(antes, s[m.end():]):
            n = p
        elif re.search(r"\d$", antes):                            # «4TA», «2DO»
            n = p.lower()
        elif limpia.lower() in _ARTICULOS and not abre:
            # Un artículo pegado a un nombre es parte del nombre: «Central Fotovoltaica El Palmar».
            n = p.lower() if anterior in _MENORES else p[:1].upper() + p[1:].lower()
        elif limpia.lower() in _MENORES | {"se"} and not abre:
            n = p.lower()
        else:
            n = p[:1].upper() + p[1:].lower()
        salida.append(n)
        anterior = limpia.lower()
    return acentuar("".join(salida) + s[fin:])


def oracion(s: str | None, propios: list[str] | tuple[str, ...] = ()) -> str:
    """Un párrafo en mayúsculas pasado a escritura normal; `propios` son los nombres que conservan sus mayúsculas."""
    s = " ".join((s or "").split())
    if not s:
        return ""
    protegido = _protegido(s)

    def palabra(m: re.Match) -> str:
        p = m.group(0)
        limpia = p.rstrip(".")
        if protegido(m.start()) or _abreviatura(p) and len(p) > 2 or limpia in _SIGLAS:
            return p
        if u := _unidad(p, s[:m.start()]):
            return u
        if limpia == "SE" and _es_subestacion(s[:m.start()], s[m.end():]) and s[:m.start()].strip():
            return p
        return p.lower()

    t = acentuar(_PALABRA.sub(palabra, s))
    t = re.sub(r"\s+([,;:])", r"\1", t)
    t = re.sub(r"(\d m)([23])\b", lambda m: m.group(1) + ("²" if m.group(2) == "2" else "³"), t)
    # Mayúscula al empezar cada oración (el punto de «S.A. de C.V.» no la termina).
    t = re.sub(r"(^\W*|(?<![A-ZÁÉÍÓÚÑ])\.\s+)([a-záéíóúñü])", lambda m: m.group(1) + m.group(2).upper(), t)
    for patron, limpia in _RAZONES:
        t = patron.sub(limpia, t)
    # Lo que va entre comillas es un nombre.
    t = re.sub(r"([“«\"])([^“”«»\"]{3,110})([”»\"])", lambda m: m.group(1) + capitalizar(m.group(2).upper()) + m.group(3), t)
    t = re.sub(r"\bSE ((?:(?!que\b|y\b|e\b|o\b|de\b|del\b|en\b|a\b|con\b|mediante\b|hasta\b|asociada|existente|elevadora|colectora|denominada|reductora)"
               r"[^\W\d_]+ ?){1,3})", lambda m: "SE " + capitalizar(m.group(1).upper()) + (" " if m.group(1).endswith(" ") else ""), t)
    t = re.sub(r"\b((?:hidro|termo|carbo|geotermo)eléctrica) (?!que\b|con\b|para\b|existente|del?\b|en\b)([a-záéíóúñü]{4,})",
               lambda m: f"{m.group(1)} {m.group(2).capitalize()}", t)
    for nombre in sorted({n for n in (*propios, *_PROPIOS) if n and len(n) > 3}, key=len, reverse=True):
        t = _con_mayusculas(t, nombre)
    return t


def _con_mayusculas(t: str, nombre: str) -> str:
    """Escribe `nombre` con sus mayúsculas donde aparezca en `t`, con o sin acentos."""
    llano = "".join(sin_acentos(c)[:1].lower() or " " for c in t)     # mismas posiciones que t
    buscado = "".join(sin_acentos(c)[:1].lower() or " " for c in nombre)
    desde, trozos = 0, []
    while (i := llano.find(buscado, desde)) >= 0:
        fin = i + len(buscado)
        suelto = not llano[i - 1:i].isalnum() and not llano[fin:fin + 1].isalnum()
        bien = capitalizar(t[i:fin].upper()) if nombre.isupper() else nombre
        trozos.append(t[desde:i] + (bien if suelto else t[i:fin]))
        desde = fin
    return "".join(trozos) + t[desde:]
