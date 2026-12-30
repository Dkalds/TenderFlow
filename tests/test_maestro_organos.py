"""El criterio con que un nombre o un DIR3 resuelven a un órgano del maestro (ADR-032).

La resolución contra la BD es de ``test_organos_resolve_integration.py`` y la lectura
dual de las vistas, de ``test_organos_clave_vistas.py``.
"""

from __future__ import annotations

import pytest
from lxml import etree

from scraper.codice_parser import NS, _dir3_del_organo
from services.organos import UMBRAL_SOSPECHA, normalizar, similitud


@pytest.mark.parametrize(
    ("una", "otra"),
    [
        ("Ayuntamiento de Madrid", "AYUNTAMIENTO DE MADRID"),
        ("Excmo. Ayuntamiento de Madrid", "Ayuntamiento de Madrid"),
        ("Diputación de Málaga", "Diputacion de Malaga"),
        ("  Ayuntamiento   de  Madrid ", "Ayuntamiento de Madrid"),
    ],
    ids=["mayusculas", "tratamiento", "tildes", "espaciado"],
)
def test_dos_grafias_del_mismo_organo_colapsan(una: str, otra: str) -> None:
    assert normalizar(una) == normalizar(otra)


@pytest.mark.parametrize("vacio", [None, "", "   ", "..."])
def test_sin_nombre_utilizable_devuelve_none(vacio: str | None) -> None:
    """`None` es distinto de un órgano llamado «»: no se crea nada."""
    assert normalizar(vacio) is None


class TestSimilitud:
    def test_dos_municipios_distintos_no_se_parecen_bastante(self) -> None:
        """Una distancia de edición daría ~0,93 y los fusionaría; Jaccard da 0,6."""
        a = normalizar("Ayuntamiento de Alcalá de Henares")
        b = normalizar("Ayuntamiento de Alcalá de Guadaíra")
        assert a and b
        assert similitud(a, b) < UMBRAL_SOSPECHA

    def test_identicos_dan_uno(self) -> None:
        a = normalizar("Consejería de Sanidad de la Comunidad de Madrid")
        assert a and similitud(a, a) == 1.0

    def test_sin_palabras_en_comun_da_cero(self) -> None:
        assert similitud("hospital", "universidad") == 0.0


def test_la_clave_dual_no_confunde_un_id_con_un_nombre() -> None:
    """Un `organo_id` 42 no es el órgano cuyo nombre plegado sea literalmente «42»."""
    from db.sql_fragments import clave_organo_sql

    sql = clave_organo_sql("f")
    assert "'id:'" in sql and "'txt:'" in sql


def test_el_nombre_prefiere_el_canonico_a_la_grafia_de_la_fila() -> None:
    from db.sql_fragments import nombre_organo_sql

    assert nombre_organo_sql("f", "o") == "COALESCE(o.nombre_canonico, f.organo_contratacion)"


@pytest.mark.parametrize("campo", ["organo_id", "dir3", "url_perfil"])
def test_sin_resolver_la_identidad_del_ranking_es_none_no_cero(campo: str) -> None:
    from services.analytics.organos import OrganoEntry

    assert OrganoEntry.model_fields[campo].default is None


@pytest.mark.parametrize(
    ("ids", "dir3"),
    [
        ([("A28000001", None), ("L01280796", "DIR3")], "L01280796"),
        # CODICE publica el identificador sin `schemeName` con frecuencia.
        ([("E00003801", None)], "E00003801"),
        # Un NIF crearía un órgano fantasma con clave única.
        ([("28000001A", None)], None),
        ([], None),
    ],
    ids=["prefiere-el-que-declara-esquema", "por-su-forma", "un-nif-no-vale", "sin-ids"],
)
def test_dir3_del_organo(ids: list[tuple[str, str | None]], dir3: str | None) -> None:
    xmlns = " ".join(f'xmlns:{p}="{u}"' for p, u in NS.items())
    partes = "".join(
        "<cac:PartyIdentification><cbc:ID"
        + (f' schemeName="{esquema}"' if esquema else "")
        + f">{valor}</cbc:ID></cac:PartyIdentification>"
        for valor, esquema in ids
    )
    entry = etree.fromstring(
        f"<root {xmlns}><cacext:LocatedContractingParty><cac:Party>"
        f"{partes}</cac:Party></cacext:LocatedContractingParty></root>"
    )
    assert _dir3_del_organo(entry, ".") == dir3
