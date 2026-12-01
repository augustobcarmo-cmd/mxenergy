"""Vigilancia del grupo Canadian Solar, sus competidores y el mercado (sin IA).

Las listas viven en config/vigilancia.yaml; este módulo solo las interpreta.
Cada publicación (noticia, DOF o nota de las fuentes de vigilancia) recibe:

    empresas     a quién se refiere: «Canadian Solar, Recurrent Energy, LONGi»
    vigilancia   etiquetas: grupo, competencia, oficial, cotizacion y los temas
                 de mercado (modulos, baterias, comercio)
    alerta       alarma | atencion | vacío
    alerta_motivo  el término que la disparó

Los términos se comparan sin acentos ni signos; con «=» delante son nombres
propios y cada palabra debe empezar con mayúscula, para no confundir a
Canadian Solar con «a Canadian solar factory».
"""

from __future__ import annotations

import hashlib
import re
import unicodedata
from dataclasses import dataclass, field
from pathlib import Path
from typing import Iterable

import yaml

from mxenergy.reglas import RAIZ

RUTA_VIGILANCIA = RAIZ / "config" / "vigilancia.yaml"
SEP = ", "
_NO_ALFANUM = re.compile(r"[^A-Za-z0-9]+")


def conservar(s: str | None) -> str:
    """Sin acentos y con los signos como espacios, pero respetando mayúsculas."""
    if not s:
        return ""
    s = unicodedata.normalize("NFKD", str(s))
    s = "".join(c for c in s if not unicodedata.combining(c))
    return " ".join(_NO_ALFANUM.sub(" ", s).split())


@dataclass
class TerminoV:
    texto: str
    patron: re.Pattern
    propio: bool = False

    def busca(self, textos: Iterable[str], sin_mayusculas: Iterable[str] = ()) -> str | None:
        """Primera coincidencia. En `sin_mayusculas` (etiquetas de la fuente, que
        suelen venir en minúsculas) no se exige la mayúscula del nombre propio."""
        for t in textos:
            if not t:
                continue
            for m in self.patron.finditer(t):
                hallado = m.group(0)
                if not self.propio or all(p[:1].isupper() or p[:1].isdigit() for p in hallado.split()):
                    return hallado
        for t in sin_mayusculas:
            if t:
                m = self.patron.search(t)
                if m:
                    return m.group(0)
        return None


def compilar(termino: str) -> TerminoV:
    termino = str(termino).strip()
    propio = termino.startswith("=")
    if propio:
        termino = termino[1:].strip()
    prefijo = termino.endswith("*")
    limpio = termino.rstrip("*").strip()
    partes = conservar(limpio).split()
    cuerpo = " ".join(re.escape(p) for p in partes)
    fin = r"[A-Za-z0-9]*" if prefijo else r"(?![A-Za-z0-9])"
    patron = re.compile(r"(?<![A-Za-z0-9])" + cuerpo + fin, re.IGNORECASE)
    return TerminoV(limpio + ("…" if prefijo else ""), patron, propio)


@dataclass
class Empresa:
    nombre: str
    grupo: bool
    tipo: str
    terminos: list[TerminoV]
    excluir: list[TerminoV] = field(default_factory=list)   # «first solar plant» no es First Solar


@dataclass
class Tema:
    id: str
    nombre: str
    terminos: list[TerminoV]


@dataclass
class Etiquetas:
    empresas: list[str] = field(default_factory=list)
    vigilancia: list[str] = field(default_factory=list)
    alerta: str = ""
    motivo: str = ""
    hallazgos: list[str] = field(default_factory=list)   # lo hallado, tal como aparece

    def aplicar(self, item: dict) -> dict:
        item["empresas"] = SEP.join(self.empresas) or None
        item["vigilancia"] = ",".join(self.vigilancia) or None
        item["alerta"] = self.alerta or None
        item["alerta_motivo"] = self.motivo or None
        return item


class Vigilancia:
    def __init__(self, datos: dict, version: str = ""):
        self.version = version
        g = datos.get("grupo") or {}
        self.nombre_grupo = g.get("nombre", "Grupo")
        def empresa(e: dict, grupo: bool) -> Empresa:
            return Empresa(e["nombre"], grupo, e.get("tipo", ""),
                           [compilar(t) for t in e.get("terminos") or []],
                           [compilar(t) for t in e.get("excluir") or []])

        self.empresas: list[Empresa] = [empresa(e, True) for e in g.get("empresas") or []]
        self.empresas += [empresa(c, False) for c in datos.get("competidores") or []]
        self.grupo = [e.nombre for e in self.empresas if e.grupo]
        self.competidores = [e for e in self.empresas if not e.grupo]
        self.temas = [Tema(t["id"], t.get("nombre", t["id"]), [compilar(x) for x in t.get("terminos") or []])
                      for t in datos.get("mercado") or []]
        a = datos.get("alertas") or {}
        self.alarma = [compilar(t) for t in a.get("alarma") or []]
        self.atencion = [compilar(t) for t in a.get("atencion") or []]
        self.cotizaciones: dict = datos.get("cotizaciones") or {}
        self.avisos: dict = datos.get("avisos") or {}

    @classmethod
    def cargar(cls, ruta: Path | str | None = None) -> "Vigilancia":
        crudo = Path(ruta or RUTA_VIGILANCIA).read_bytes()
        return cls(yaml.safe_load(crudo) or {}, hashlib.sha1(crudo).hexdigest()[:12])

    def es_grupo(self, nombre: str) -> bool:
        return nombre in self.grupo

    def nombre_tema(self, tid: str) -> str:
        return next((t.nombre for t in self.temas if t.id == tid), tid)

    def hallazgos(self, *textos: str | None) -> list[str]:
        """Menciones de empresas en un texto largo (el cuerpo de una nota del DOF),
        tal como aparecen, para guardarlas con la publicación."""
        conservados = [conservar(t[:300_000]) for t in textos if t]
        out = []
        for e in self.empresas:
            for t in e.terminos:
                h = t.busca(conservados)
                if h:
                    out.append(h)
                    break
        return out

    def etiquetar(self, titulo: str, textos: Iterable[str | None] = (), etiquetas: str | None = None,
                  empresa: str | None = None, oficial: bool = False) -> Etiquetas:
        """Empresas, etiquetas y alerta de una publicación.

        `empresa` fuerza una empresa (fuentes oficiales: todo lo que publica
        Recurrent Energy es de Recurrent Energy aunque no la nombre).
        """
        todos = [conservar(titulo)] + [conservar(t) for t in textos if t]
        tags_fuente = [conservar(etiquetas)] if etiquetas else []
        empresas: list[str] = [empresa] if empresa else []
        hallazgos: list[str] = []
        for e in self.empresas:
            if e.nombre in empresas or any(t.busca(todos) for t in e.excluir):
                continue
            for t in e.terminos:
                h = t.busca(todos, tags_fuente)
                if h:
                    empresas.append(e.nombre)
                    hallazgos.append(h)
                    break
        grupo = any(self.es_grupo(n) for n in empresas)
        competencia = any(not self.es_grupo(n) for n in empresas)
        tags = (["grupo"] if grupo else []) + (["competencia"] if competencia else [])
        if oficial:
            tags.append("oficial")
        for tema in self.temas:       # temas de mercado: solo en el título
            if any(t.busca(todos[:1]) for t in tema.terminos):
                tags.append(tema.id)
        alerta = motivo = ""
        if grupo or competencia:
            h = next((h for t in self.alarma if (h := t.busca(todos))), None)
            if h:
                # Una alarma de un competidor (su quiebra, por ejemplo) se destaca, sin correo.
                alerta, motivo = ("alarma" if grupo else "atencion"), f"«{h}»"
            elif grupo:
                h = next((h for t in self.atencion if (h := t.busca(todos))), None)
                if h:
                    alerta, motivo = "atencion", f"«{h}»"
        return Etiquetas(empresas, tags, alerta, motivo, hallazgos)


def etiquetas_de(item: dict) -> set[str]:
    return set(filter(None, (item.get("vigilancia") or "").split(",")))


def empresas_de(item: dict) -> list[str]:
    return [x.strip() for x in (item.get("empresas") or "").split(",") if x.strip()]
