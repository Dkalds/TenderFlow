"""El CSV del Investigador: todos los contratos de una lista, no solo los de la pantalla."""

from __future__ import annotations

from datetime import date

from db.repositories import investigador_ficha as repo
from services.investigador.preguntas import palabras_firmes
from shared.dto import ContratoEncontrado, Ficha
from shared.dto.investigador import Duda

#: Como la descarga de Licitaciones. El mismo número, en ``web``: ``TOPE_CSV``.
MAX_CONTRATOS = 10_000

_DUDAS: dict[Duda, str] = {
    "tecnologia_posible": "Puede que no sea de esa tecnología",
    "iva_desconocido": "No consta si el presupuesto lleva IVA",
    "varias_adjudicaciones": "Hay varias adjudicaciones y se compara su suma",
}


def filas(ficha: Ficha, *, hoy: date) -> list[dict[str, object]]:
    """Los que cumplen y, detrás, los dudosos con lo que les falta en ``dudas``."""
    encontrado = repo.listado(
        ficha,
        palabras_firmes(ficha),
        hoy=hoy,
        limite=MAX_CONTRATOS,
        desde=0,
        max_dudosos=MAX_CONTRATOS,
    )
    return [_fila(c) for c in (*encontrado.contratos, *encontrado.dudosos)][:MAX_CONTRATOS]


def _fila(c: ContratoEncontrado) -> dict[str, object]:
    return {
        "id_externo": c.id_externo,
        "titulo": c.titulo,
        "organo": c.organo,
        "ccaa": c.ccaa,
        "estado": c.estado,
        "fecha_publicacion": c.fecha_publicacion,
        "fecha_limite": c.fecha_limite,
        "fecha_adjudicacion": c.fecha_adjudicacion,
        "vence": c.vence,
        "adjudicatarias": "; ".join(c.adjudicatarias),
        "presupuesto": c.presupuesto,
        "adjudicado": c.adjudicado,
        "baja_pct": c.baja_pct,
        "tarifa_perfil": c.tarifa and c.tarifa.perfil,
        "tarifa_eur_hora": c.tarifa and c.tarifa.eur_hora,
        "dudas": "; ".join(_DUDAS[d] for d in c.dudas),
    }
