"""Avisos de TED donde el comprador se publica a sí mismo como ganador.

Naturgy rellena la organización ganadora con uno de sus departamentos
(«Corporación», «Redes Gas España») y repite su propio identificador y su propio
correo: el proveedor no está en ninguna parte del aviso. En el 507259-2026,
además, puso el número de expediente en la casilla del valor, y «Corporación»
salía la segunda de la lista de empresas con 3.108 M€ (2026-12-28).

Las formas son las de avisos reales; los correos, inventados.
"""

from __future__ import annotations

from typing import Any

import pytest

from scraper.connectors.base import ParsedTender, RawNotice, escribir_relectura
from scraper.connectors.ted import _FIELDS, TedConnector

NATURGY: dict[str, Any] = {
    "publication-number": "507259-2026",
    "notice-type": "can-social",
    "title-proc": {"spa": "WS3083263506"},
    "buyer-name": {"spa": ["NATURGY ENERGY GROUP"]},
    "buyer-identifier": ["SOPORTE COMPRAS"],
    "buyer-email": ["compras@comprador.example"],
    "winner-name": {"spa": ["Corporación"]},
    "winner-identifier": ["SOPORTE COMPRAS"],
    "winner-email": ["Compras@comprador.example"],
    "result-value-notice": "3083263506",
    "classification-cpv": ["72000000"],
    "publication-date": "2026-07-22+02:00",
    "place-of-performance": ["ESP", "ES300"],
}


def _parsear(**cambios: Any) -> ParsedTender:
    aviso = {**NATURGY, **cambios}
    parsed = TedConnector().parse(RawNotice(natural_id="507259-2026", payload=aviso))
    assert parsed is not None
    return parsed


def test_el_comprador_no_es_su_propio_adjudicatario() -> None:
    parsed = _parsear()

    assert parsed.adjudicaciones == []
    assert parsed.licitacion.estado == "RES"  # adjudicado está; lo que falta es a quién


@pytest.mark.parametrize(
    "cambios",
    [
        # 2203-2024 (EJIE): la plataforma copia el NIF del comprador al ganador.
        {
            "buyer-identifier": ["A01022664"],
            "winner-identifier": ["A01022664"],
            "winner-email": ["ofertas@proveedor.example"],
        },
        # 216885-2025 (Matadepera): copia el NIF y también el correo.
        {"buyer-identifier": ["P0811900J"], "winner-identifier": ["P0811900J"]},
        # 773176-2026 (Institut de Cultura): un relleno repetido, sin correo del ganador.
        {"buyer-identifier": ["b"], "winner-identifier": ["b"], "winner-email": None},
        # 208688-2024 (CTTI): solo se repite el correo.
        {"buyer-identifier": ["Q5856338H"], "winner-identifier": ["B88018098"]},
        # Un relleno sin cifras, pero el ganador tiene su propio correo.
        {"winner-email": ["ofertas@proveedor.example"]},
        # El correo del comprador, pero otro identificador.
        {"winner-identifier": ["PROVEEDOR"]},
        # Dos ganadores y un solo identificador: no se sabe de cuál es.
        {"winner-name": {"spa": ["Corporación", "Proveedor SL"]}},
    ],
    ids=[
        "nif-copiado",
        "nif-y-correo-copiados",
        "relleno",
        "solo-correo",
        "correo-propio",
        "identificador-propio",
        "varios",
    ],
)
def test_un_proveedor_real_se_conserva(cambios: dict[str, Any]) -> None:
    nombres = cambios.get("winner-name", NATURGY["winner-name"])["spa"]

    assert [a.nombre for a in _parsear(**cambios).adjudicaciones] == nombres


def test_el_numero_de_expediente_no_es_el_importe() -> None:
    otro_ganador = {"winner-identifier": ["B88018098"], "winner-email": ["a@proveedor.example"]}
    parsed = _parsear(**otro_ganador)

    assert parsed.licitacion.importe is None
    assert parsed.licitacion.importe_tipo is None
    assert [a.importe_adjudicado for a in parsed.adjudicaciones] == [None]


@pytest.mark.parametrize(
    ("titulo", "valor"),
    [
        ("WS3068362399 [2026-0224]PS_SERV. IT 2026", "4584000"),
        # Las mismas cifras, pero dentro de un número más largo.
        ("WS30832635061", "3083263506"),
        # Un año o una referencia corta coinciden por azar.
        ("Mantenimiento 2026", "2026"),
    ],
)
def test_un_importe_que_no_es_la_referencia_se_conserva(titulo: str, valor: str) -> None:
    parsed = _parsear(**{"title-proc": {"spa": titulo}, "result-value-notice": valor})

    assert parsed.licitacion.importe == float(valor)


def test_el_conector_pide_los_campos_que_lo_delatan() -> None:
    assert {"buyer-identifier", "buyer-email", "winner-email"} <= set(_FIELDS)


def _guardado() -> tuple[list[str], float | None]:
    from db.database import connect

    with connect() as c:
        nombres = [
            str(f[0])
            for f in c.execute(
                "SELECT nombre FROM adjudicaciones WHERE licitacion_id = 'ted:507259-2026'"
            ).fetchall()
        ]
        (importe,) = c.execute(
            "SELECT importe FROM licitaciones WHERE id_externo = 'ted:507259-2026'"
        ).fetchone()
    return nombres, importe


def test_releer_el_aviso_borra_el_ganador_falso_ya_guardado(tmp_db: object) -> None:
    """Un aviso sin adjudicatarios conserva los guardados; este dice que no valen."""
    conector = TedConnector()
    otro_titulo = {"title-proc": {"spa": "Servicios TI"}}
    antes = _parsear(**otro_titulo, **{"winner-identifier": ["B88018098"]})
    escribir_relectura(conector, [antes])
    assert _guardado() == (["Corporación"], 3083263506.0)

    sin_ganador = dict.fromkeys(("winner-name", "winner-identifier", "winner-email"))
    escribir_relectura(conector, [_parsear(**otro_titulo, **sin_ganador)])
    assert _guardado()[0] == ["Corporación"]

    escribir_relectura(conector, [_parsear()])
    assert _guardado() == ([], None)
