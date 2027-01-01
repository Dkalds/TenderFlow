"""Las UTE del maestro de empresas contra Postgres: qué ficha tienen y quién es su socio.

El resto de la resolución está en tests/test_entity_resolution.py. Nombres y NIF
inventados.
"""

from __future__ import annotations

import pytest

from db.database import connect
from db.empresas import (
    add_alias,
    add_ute_member,
    apply_review,
    create_empresa,
    enqueue_review,
    filas_en_revision,
    list_reviews,
    set_nif_canonico_if_null,
)
from db.empresas_mezcladas import fijar_miembros, utes_por_revisar
from db.repositories.empresas import EmpresasReadRepository
from db.repositories.organization_nifs import OrganizationNifRepository
from services.competitive.mercado import perfil_empresa
from services.empresas_dudosas import resolver_cola
from services.empresas_mezcladas import separar_lote
from services.entity_resolution import resolve_unlinked_adjudicaciones
from shared.normalization import normalize_company
from tests.empresas_comun import OTRA_SL, SL, adjudicar, filas
from tests.usuarios import crear_organizacion

pytestmark = pytest.mark.usefixtures("tmp_db")

#: NIF de UTE inventados, con el control correcto.
NIF_UTE, OTRO_NIF_UTE = "U12345674", "U11111119"


def fichas() -> dict[str, tuple[int, str | None, int]]:
    """``{nombre: (empresa_id, nif_canonico, es_ute)}``."""
    return {
        nombre: (id_, nif, ute)
        for id_, nombre, nif, ute in filas(
            "SELECT empresa_id, nombre_canonico, nif_canonico, es_ute FROM empresas"
        )
    }


def miembros() -> dict[str, set[str]]:
    """``{UTE: sus socios}``, por nombre."""
    socios: dict[str, set[str]] = {}
    for ute, socio in filas(
        "SELECT u.nombre_canonico, m.nombre_canonico FROM ute_miembros x "
        "JOIN empresas u ON u.empresa_id = x.ute_empresa_id "
        "JOIN empresas m ON m.empresa_id = x.miembro_empresa_id"
    ):
        socios.setdefault(ute, set()).add(socio)
    return socios


def test_los_socios_de_una_ute_no_cuelgan_de_una_ficha_que_no_es_ute() -> None:
    """La UTE publicada con el NIF de una empresa tiene ficha propia, y una sola."""
    ute = "UTE Gamma Redes SL - Delta Datos SL"
    adjudicar("L1", ("Alfa Sistemas SL", SL))
    adjudicar("L2", ("Gamma Redes SL", OTRA_SL))
    adjudicar("L3", (ute, SL))
    resolve_unlinked_adjudicaciones()
    for lic in ("L4", "L5"):
        adjudicar(lic, (ute, SL))
        resolve_unlinked_adjudicaciones()

    maestro = fichas()
    alfa = maestro["Alfa Sistemas SL"]
    assert alfa[1:] == (SL, 0)
    # El NIF de otra empresa no es el de la UTE.
    assert maestro[ute][1:] == (None, 1)
    assert set(miembros()) == {ute}
    assert "Gamma Redes SL" in miembros()[ute]
    assert filas("SELECT count(*) FROM adjudicaciones WHERE empresa_id = %s", maestro[ute][0]) == [
        (3,)
    ]
    assert filas("SELECT count(*) FROM empresa_aliases WHERE empresa_id = %s", alfa[0]) == [(1,)]


@pytest.mark.parametrize("en_un_lote", [True, False])
@pytest.mark.parametrize(
    "ute", ["UTE Gamma Redes SL - Delta Datos SL", "Gamma Redes SL UTE"], ids=["prefijo", "sufijo"]
)
def test_la_empresa_que_firma_por_la_ute_tiene_su_propia_ficha(ute: str, en_un_lote: bool) -> None:
    """Aunque la UTE llegue antes, con el NIF de su socio o con su mismo nombre."""
    adjudicar("L1", (ute, SL))
    if not en_un_lote:
        resolve_unlinked_adjudicaciones()
    adjudicar("L2", ("Gamma Redes SL", SL))
    adjudicar("L3", (ute, SL))
    resolve_unlinked_adjudicaciones()

    [(de_la_ute,), (de_la_empresa,), (otra_vez,)] = filas(
        "SELECT empresa_id FROM adjudicaciones ORDER BY licitacion_id"
    )
    assert de_la_ute == otra_vez != de_la_empresa
    assert filas("SELECT nif_canonico, es_ute FROM empresas WHERE empresa_id = %s", de_la_ute) == [
        (None, 1)
    ]
    assert filas(
        "SELECT nif_canonico, es_ute FROM empresas WHERE empresa_id = %s", de_la_empresa
    ) == [(SL, 0)]
    assert (de_la_ute, de_la_empresa) in filas(
        "SELECT ute_empresa_id, miembro_empresa_id FROM ute_miembros"
    )


_UTE = "Gamma Redes SL UTE"


@pytest.mark.parametrize("nif", [SL, "***3456**"])
@pytest.mark.parametrize(
    ("con_socia", "decision"),
    [(True, ("accepted", "auto:sin_nif")), (False, ("rejected", "auto:nif_incompatible"))],
    ids=["la-empresa-ya-tiene-ficha", "solo-esta-la-ute"],
)
def test_la_cola_no_une_una_empresa_con_la_ute_de_su_nombre(
    nif: str, con_socia: bool, decision: tuple[str, str]
) -> None:
    with connect() as c:
        ute = create_empresa(c, nombre_canonico=_UTE, es_ute=True)
        add_alias(c, ute, "GAMMA REDES")
        if con_socia:
            socia = create_empresa(c, nombre_canonico="Gamma Redes SL")
            add_alias(c, socia, "GAMMA REDES")
    adjudicar("L1", ("Gamma Redes SL", nif))
    with connect() as c:
        enqueue_review(
            c,
            nombre_original="Gamma Redes SL",
            alias_normalizado="GAMMA REDES",
            nif=nif,
            candidato_empresa_id=ute,
            score=1.0,
        )
    resolver_cola()

    assert fichas()[_UTE] == (ute, None, 1)
    empresa = fichas()["Gamma Redes SL"]
    assert empresa[1:] == (SL if nif == SL else None, 0)
    assert filas("SELECT empresa_id FROM adjudicaciones") == [(empresa[0],)]
    assert filas("SELECT status, resolved_by FROM empresa_review_queue") == [decision]


@pytest.mark.parametrize("ute_antes", [True, False])
def test_al_separar_una_ficha_cada_nombre_va_con_los_suyos(ute_antes: bool) -> None:
    """La empresa, a una que no es UTE; la UTE, a una marcada como tal y con su socio aparte."""
    adjudicar("L1", ("Alfa Sistemas SL", "0"))
    adjudicar("L2", ("Gamma Redes SL", SL))
    adjudicar("L3", ("UTE Delta Datos SL - Epsilon Nubes SL", None))
    with connect() as c:
        mezclada = create_empresa(c, nombre_canonico="Alfa Sistemas SL")
        c.execute("UPDATE empresas SET nif_canonico = '0' WHERE empresa_id = %s", (mezclada,))
        c.execute("UPDATE adjudicaciones SET empresa_id = %s", (mezclada,))
        for alias in ("ALFA SISTEMAS", "GAMMA REDES"):
            add_alias(c, mezclada, alias, nif_variante="0")
        if ute_antes:
            ute = create_empresa(c, nombre_canonico=_UTE, es_ute=True)
            add_alias(c, ute, "GAMMA REDES")
        separar_lote(c, [mezclada])

    maestro = fichas()
    assert maestro["Gamma Redes SL"][1:] == (SL, 0)
    assert maestro["UTE Delta Datos SL - Epsilon Nubes SL"][1:] == (None, 1)
    if ute_antes:
        assert maestro[_UTE][1:] == (None, 1)


def test_una_ute_no_es_socia_de_si_misma() -> None:
    """Al rehacer los socios, la UTE que se normaliza como su empresa no la sustituye."""
    adjudicar("L1", ("Alfa Sistemas SL", "0"))
    adjudicar("L2", (_UTE, None))
    with connect() as c:
        mezclada = create_empresa(c, nombre_canonico="Alfa Sistemas SL")
        c.execute("UPDATE empresas SET nif_canonico = '0' WHERE empresa_id = %s", (mezclada,))
        c.execute("UPDATE adjudicaciones SET empresa_id = %s", (mezclada,))
        for alias in ("ALFA SISTEMAS", "GAMMA REDES"):
            add_alias(c, mezclada, alias, nif_variante="0")
        separar_lote(c, [mezclada])
    assert filas("SELECT count(*) FROM ute_miembros WHERE ute_empresa_id = miembro_empresa_id") == [
        (0,)
    ]
    assert miembros() == {_UTE: {"GAMMA REDES"}}


def test_una_ute_solo_recibe_un_nif_de_ute() -> None:
    with connect() as c:
        ute = create_empresa(c, nombre_canonico=_UTE, es_ute=True)
        empresa = create_empresa(c, nombre_canonico="Gamma Redes SL")
        assert not set_nif_canonico_if_null(c, ute, SL)
        assert set_nif_canonico_if_null(c, ute, NIF_UTE)
        assert set_nif_canonico_if_null(c, empresa, SL)


@pytest.mark.parametrize("en_un_lote", [True, False])
def test_el_nif_de_un_socio_no_lleva_a_la_ute_que_lo_tiene_guardado(en_un_lote: bool) -> None:
    ute = "UTE Gamma Redes SL - Delta Datos SL"
    with connect() as c:
        vieja = create_empresa(c, nombre_canonico=ute, nif_canonico=SL, es_ute=True)
        add_alias(c, vieja, "UTE GAMMA REDES SL DELTA DATOS", nif_variante=SL)
    # También por la cola, con un nombre que nadie tiene.
    adjudicar("L0", ("Gamma Networks SL", SL))
    with connect() as c:
        enqueue_review(
            c,
            nombre_original="Gamma Networks SL",
            alias_normalizado="GAMMA NETWORKS",
            nif=SL,
            candidato_empresa_id=None,
            score=0.9,
        )
    resolver_cola()
    for lic, nombre in (("L1", "Gamma Redes SL"), ("L2", "Gamma Redes SL"), ("L3", ute)):
        adjudicar(lic, (nombre, SL))
        if not en_un_lote:
            resolve_unlinked_adjudicaciones()
    resolve_unlinked_adjudicaciones()

    [(por_cola,), (l1,), (l2,), (l3,)] = filas(
        "SELECT empresa_id FROM adjudicaciones ORDER BY licitacion_id"
    )
    assert l3 == vieja
    # La empresa tiene una sola ficha, y la reconoce por su NIF con cualquier nombre.
    assert por_cola == l1 == l2 != vieja
    assert fichas()[ute][1:] == (None, 1)
    assert filas("SELECT nif_canonico FROM empresas WHERE empresa_id = %s", por_cola) == [(SL,)]


@pytest.mark.parametrize("ficha_previa", ["ninguna", "sin-nif", "con-el-nif-de-variante"])
@pytest.mark.parametrize("guardado", [SL, f"ES{SL}"])
def test_el_nif_que_guardaba_la_ute_pasa_a_la_ficha_de_su_empresa(
    guardado: str, ficha_previa: str
) -> None:
    """Quien declara ese NIF reconoce su ficha, con los contratos publicados sin él."""
    ute = "UTE Gamma Redes SL - Delta Datos SL"
    with connect() as c:
        vieja = create_empresa(c, nombre_canonico=ute, nif_canonico=guardado, es_ute=True)
        add_alias(c, vieja, "UTE GAMMA REDES SL DELTA DATOS", nif_variante=guardado)
        if ficha_previa != "ninguna":
            gamma = create_empresa(c, nombre_canonico="Gamma Redes SL")
            variante = SL if ficha_previa == "con-el-nif-de-variante" else None
            add_alias(c, gamma, "GAMMA REDES", nif_variante=variante)
    org = crear_organizacion("Equipo de ofertas")
    OrganizationNifRepository().replace_all(
        org, nifs=[{"nif": SL, "razon_social": "Gamma Redes SL", "principal": True}]
    )
    adjudicar("L1", ("Gamma Redes SL", SL))
    adjudicar("L2", ("Gamma Redes SL", None))
    # Repetirlo no cambia nada, y la UTE no lo recupera.
    for lic in ("L3", "L4"):
        resolve_unlinked_adjudicaciones()
        adjudicar(lic, (ute, SL))
    resolve_unlinked_adjudicaciones()

    maestro = fichas()
    assert maestro[ute] == (vieja, None, 1)
    empresa_id, *resto = maestro["Gamma Redes SL"]
    assert resto == [SL, 0]
    assert filas(
        "SELECT licitacion_id FROM adjudicaciones WHERE empresa_id = %s ORDER BY 1", empresa_id
    ) == [("L1",), ("L2",)]
    assert OrganizationNifRepository().empresa_ids(org) == [empresa_id]


def test_una_empresa_que_ya_tiene_otro_nif_no_se_lo_quita_a_la_ute() -> None:
    with connect() as c:
        ute = create_empresa(c, nombre_canonico=_UTE, nif_canonico=SL, es_ute=True)
        empresa = create_empresa(c, nombre_canonico="Gamma Redes SL", nif_canonico=OTRA_SL)
        assert not set_nif_canonico_if_null(c, empresa, SL)
    assert fichas()[_UTE] == (ute, SL, 1)
    assert fichas()["Gamma Redes SL"] == (empresa, OTRA_SL, 0)


_NORTE, _GAMMA_DELTA = "Mantenimiento Norte 2026", "Gamma Redes SL - Delta Datos SL UTE"


@pytest.mark.parametrize("guardado", [NIF_UTE, f"ES{NIF_UTE}"])
@pytest.mark.parametrize("publicado", [NIF_UTE, f"ES{NIF_UTE}"])
def test_una_ute_tiene_una_sola_ficha_con_prefijo_de_pais_o_sin_el(
    guardado: str, publicado: str
) -> None:
    with connect() as c:
        norte = create_empresa(c, nombre_canonico=_NORTE, nif_canonico=guardado)
        add_alias(c, norte, "MANTENIMIENTO NORTE 2026", nif_variante=guardado)
        fijar_miembros(c, {norte: []})
    adjudicar("L1", (_NORTE, publicado), fuente="ted")
    adjudicar("L2", (_GAMMA_DELTA, publicado), fuente="ted")
    adjudicar("L3", ("Servicios del Norte 2026", publicado), fuente="ted")
    resolve_unlinked_adjudicaciones()

    assert filas("SELECT DISTINCT empresa_id FROM adjudicaciones") == [(norte,)]
    # La marca no se pierde y las lecturas la ven como UTE.
    ficha = EmpresasReadRepository().get_empresa(norte)
    assert ficha is not None
    assert fichas()[_NORTE][2] == 1
    assert {m["nombre_canonico"] for m in ficha["ute_miembros"]} == {"GAMMA REDES", "DELTA DATOS"}


def test_lo_que_entra_con_prefijo_de_pais_se_guarda_sin_el() -> None:
    adjudicar("L1", ("Gamma Redes SL", f"ES{SL}"), fuente="ted")
    adjudicar("L2", (_NORTE, f"ES{NIF_UTE}"), fuente="ted")
    # Un identificador de otro país se conserva entero.
    adjudicar("L3", ("Zeta Nubes Lda", "PT123456789"), fuente="ted")
    resolve_unlinked_adjudicaciones()
    assert fichas()["Gamma Redes SL"][1:] == (SL, 0)
    assert fichas()[_NORTE][1:] == (NIF_UTE, 1)
    assert fichas()["Zeta Nubes Lda"][1:] == ("PT123456789", 0)

    # Y el buscador la encuentra de las dos formas.
    for q, nombre in (
        (SL, "Gamma Redes SL"),
        (f"es{SL}", "Gamma Redes SL"),
        (f"ES{NIF_UTE}", _NORTE),
        ("PT123456789", "Zeta Nubes Lda"),
    ):
        encontradas, _ = EmpresasReadRepository().list_empresas(q, 10, 0)
        assert [e["nombre_canonico"] for e in encontradas] == [nombre], q


@pytest.mark.parametrize("con_la_otra", [False, True])
def test_una_ficha_guardada_con_prefijo_de_pais_es_la_de_ese_nif(con_la_otra: bool) -> None:
    """Se le corrige al reconocerla; si otra ficha ya lo tiene sin prefijo, manda esa."""
    otra = 0
    with connect() as c:
        if con_la_otra:
            otra = create_empresa(c, nombre_canonico="Gamma Networks SL", nif_canonico=SL)
        con_prefijo = create_empresa(c, nombre_canonico="Gamma Redes SL", nif_canonico=f"ES{SL}")
        add_alias(c, con_prefijo, "GAMMA REDES", nif_variante=f"ES{SL}")
    adjudicar("L1", ("Gamma Redes SL", SL))
    adjudicar("L2", ("Gamma Redes SL", f"ES{SL}"), fuente="ted")
    resolve_unlinked_adjudicaciones()

    suya = otra or con_prefijo
    assert filas("SELECT DISTINCT empresa_id FROM adjudicaciones") == [(suya,)]
    assert filas("SELECT nif_canonico FROM empresas WHERE empresa_id = %s", suya) == [(SL,)]


def _en_la_cola(nombre: str, nif: str | None, candidata: int) -> int:
    """La entrada, sin resolver, de un contrato que se parece a ``candidata``."""
    with connect() as c:
        enqueue_review(
            c,
            nombre_original=nombre,
            alias_normalizado=normalize_company(nombre) or "",
            nif=nif,
            candidato_empresa_id=candidata,
            score=1.0,
        )
    return max(r["id"] for r in list_reviews())


@pytest.mark.parametrize("decide", ["una-persona", "una-regla"])
@pytest.mark.parametrize("nif", [SL, f"ES{SL}", "***3456**"])
def test_solo_una_persona_une_una_empresa_a_una_ute(nif: str, decide: str) -> None:
    """Lo que unió se queda unido para los contratos que lleguen después."""
    with connect() as c:
        ute = create_empresa(c, nombre_canonico=_UTE, es_ute=True)
        add_alias(c, ute, "GAMMA REDES")
        # La fuente ya la publicó con ese NIF: la variante no es de quien decide.
        add_alias(c, ute, "GAMMA REDES", nif_variante=nif, fuente="placsp")
    if decide == "una-persona":
        adjudicar("L0", ("Gamma Redes SL", nif))
        revision = _en_la_cola("Gamma Redes SL", nif, ute)
        assert apply_review(revision, accept=True, resolved_by="ana") == ute
    adjudicar("L1", ("Gamma Redes SL", nif))
    resolve_unlinked_adjudicaciones()
    # Y para lo que esperaba en la cola.
    adjudicar("L2", ("Gamma Redes SL", nif))
    _en_la_cola("Gamma Redes SL", nif, ute)
    resolver_cola()

    unidas = filas("SELECT empresa_id FROM adjudicaciones ORDER BY licitacion_id")
    if decide == "una-persona":
        assert unidas == [(ute,)] * 3
    else:
        assert (ute,) not in unidas
        assert len(set(unidas)) == 1
    assert fichas()[_UTE] == (ute, None, 1)


def test_el_nif_que_una_persona_unio_a_una_ute_vale_con_otro_nombre() -> None:
    with connect() as c:
        ute = create_empresa(c, nombre_canonico=_UTE, es_ute=True)
        add_alias(c, ute, "GAMMA REDES")
    apply_review(_en_la_cola("Gamma Redes SL", SL, ute), accept=True, resolved_by="ana")
    adjudicar("L1", ("Gamma Networks SL", SL))
    with connect() as c:
        otra = create_empresa(c, nombre_canonico="Gamma Netwarks SL")
        add_alias(c, otra, "GAMMA NETWARKS")
    _en_la_cola("Gamma Networks SL", SL, otra)
    resolver_cola()
    assert filas("SELECT empresa_id FROM adjudicaciones") == [(ute,)]


@pytest.mark.parametrize("nombre", ["Gamma Redes SL", "Gamma Networks SL"])
def test_lo_que_unio_una_persona_manda_sobre_otra_ficha_con_ese_nif(nombre: str) -> None:
    """La ficha que hizo la regla conserva el NIF con otro nombre, y no se lo lleva."""
    with connect() as c:
        ute = create_empresa(c, nombre_canonico=_UTE, es_ute=True)
        add_alias(c, ute, "GAMMA REDES")
    adjudicar("L0", ("Gamma Redes SL", SL))
    _en_la_cola("Gamma Redes SL", SL, ute)
    resolver_cola()
    adjudicar("L1", ("Gamma Networks SL", SL))
    resolve_unlinked_adjudicaciones()
    [revision] = list_reviews(estado="separadas")
    assert apply_review(revision["id"], accept=True, resolved_by="ana") == ute

    adjudicar("L2", (nombre, SL))
    resolve_unlinked_adjudicaciones()
    # Y para lo que esperaba en la cola.
    adjudicar("L3", (nombre, SL))
    _en_la_cola(nombre, SL, ute)
    resolver_cola()

    por_contrato = dict(filas("SELECT licitacion_id, empresa_id FROM adjudicaciones"))
    separada = por_contrato.pop("L1")
    assert separada != ute
    assert por_contrato == {"L0": ute, "L2": ute, "L3": ute}
    assert filas("SELECT nif_canonico FROM empresas WHERE empresa_id = %s", separada) == [(None,)]


def test_deshacer_una_decision_mueve_el_nif_con_prefijo_de_pais_o_sin_el() -> None:
    with connect() as c:
        ute = create_empresa(c, nombre_canonico=_UTE, es_ute=True)
        add_alias(c, ute, "GAMMA REDES")
        empresa = create_empresa(c, nombre_canonico="Gamma Redes SL", nif_canonico=f"ES{SL}")
        add_alias(c, empresa, "GAMMA REDES", nif_variante=f"ES{SL}")
        c.execute(
            "INSERT INTO empresa_review_queue (nombre_original, alias_normalizado, nif, "
            " candidato_empresa_id, score, status, created_at, resolved_by, empresa_resuelta_id) "
            "VALUES ('Gamma Redes SL', 'GAMMA REDES', %s, %s, 1, 'rejected', now(), "
            "        'auto:nif_incompatible', %s)",
            (f"ES{SL}", ute, empresa),
        )
    adjudicar("L1", ("Gamma Redes SL", f"ES{SL}"), fuente="ted")
    adjudicar("L2", ("Gamma Redes SL", SL))
    with connect() as c:
        c.execute("UPDATE adjudicaciones SET empresa_id = %s", (empresa,))
    [revision] = list_reviews(estado="separadas")
    assert apply_review(revision["id"], accept=True, resolved_by="ana") == ute
    adjudicar("L3", ("Gamma Redes SL", SL))
    resolve_unlinked_adjudicaciones()

    assert filas("SELECT DISTINCT empresa_id FROM adjudicaciones") == [(ute,)]
    assert fichas()["Gamma Redes SL"] == (empresa, None, 0)


def test_con_las_reglas_apagadas_lo_de_ted_espera_y_se_enlaza_al_resolverlo(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """La cola guarda el NIF como lo normaliza la ingesta, y casa con sus contratos."""
    monkeypatch.setattr("config.settings.EMPRESAS_DUDOSAS_AUTO", False)
    with connect() as c:
        empresa = create_empresa(c, nombre_canonico="Gamma Redes SL", nif_canonico=OTRA_SL)
        add_alias(c, empresa, "GAMMA REDES", nif_variante=OTRA_SL)
    adjudicar("L1", ("Gamma Redes SL", f"ES{SL}"), fuente="ted")
    for _ in range(2):
        resolve_unlinked_adjudicaciones()
        with connect() as c:
            assert filas_en_revision(c) == 1
    [revision] = list_reviews()
    apply_review(revision["id"], accept=False, resolved_by="ana")

    [(suya,)] = filas("SELECT empresa_id FROM adjudicaciones")
    assert suya not in (None, empresa)
    assert filas("SELECT nif_canonico FROM empresas WHERE empresa_id = %s", suya) == [(SL,)]


def test_una_empresa_marcada_como_ute_sin_serlo_conserva_su_nif() -> None:
    """Lo que dice que una ficha es una UTE es su nombre o su NIF, no solo la marca."""
    with connect() as c:
        alfa = create_empresa(c, nombre_canonico="Alfa Sistemas SL", nif_canonico=SL, es_ute=True)
        add_alias(c, alfa, "ALFA SISTEMAS", nif_variante=SL)
    adjudicar("L1", ("Alfa Sistemas SL", SL))
    resolve_unlinked_adjudicaciones()
    assert filas("SELECT empresa_id FROM adjudicaciones") == [(alfa,)]


def test_un_nif_de_ute_marca_la_ficha_aunque_el_nombre_no_lo_diga() -> None:
    adjudicar("L1", ("Mantenimiento Norte 2026", NIF_UTE))
    adjudicar("L2", ("Limpieza Sur 2026", None))
    resolve_unlinked_adjudicaciones()
    assert fichas()["Mantenimiento Norte 2026"][1:] == (NIF_UTE, 1)
    assert fichas()["Limpieza Sur 2026"][1:] == (None, 0)

    # Con su NIF, los socios van a la ficha que ya tenía.
    adjudicar("L3", ("UTE Gamma Redes SL - Delta Datos SL", NIF_UTE))
    adjudicar("L4", ("Limpieza Sur 2026", OTRO_NIF_UTE))
    resolve_unlinked_adjudicaciones()
    assert miembros() == {"Mantenimiento Norte 2026": {"GAMMA REDES", "DELTA DATOS"}}
    assert fichas()["Limpieza Sur 2026"][1:] == (OTRO_NIF_UTE, 1)


@pytest.mark.parametrize(
    ("nif", "es_ute", "se_ve"), [(SL, 0, False), (NIF_UTE, 0, True), (None, 1, True)]
)
def test_la_ficha_solo_ensena_socios_y_participaciones_de_una_ute(
    nif: str | None, es_ute: int, se_ve: bool
) -> None:
    """Las lecturas no dependen de que los enlaces antiguos sean de una UTE."""
    with connect() as c:
        socia = create_empresa(c, nombre_canonico="Gamma Redes SL")
        ute = create_empresa(c, nombre_canonico="Alfa Sistemas", nif_canonico=nif)
        c.execute("UPDATE empresas SET es_ute = %s WHERE empresa_id = %s", (es_ute, ute))
        add_ute_member(c, ute, socia)

    repo = EmpresasReadRepository()
    ficha_socia, ficha_ute = repo.get_empresa(socia), repo.get_empresa(ute)
    assert ficha_socia is not None and ficha_ute is not None
    assert bool(ficha_socia["participa_en_utes"]) is se_ve
    assert bool(ficha_ute["ute_miembros"]) is se_ve
    assert bool(perfil_empresa(socia)["participaciones_ute"]) is se_ve


def test_rehacer_los_socios_no_desmarca_una_ficha_con_nif_de_ute() -> None:
    with connect() as c:
        ute = create_empresa(c, nombre_canonico="Mantenimiento Norte 2026", nif_canonico=NIF_UTE)
        otra = create_empresa(c, nombre_canonico="Limpieza Sur 2026", es_ute=True)
        fijar_miembros(c, {ute: [], otra: []})
    assert fichas()["Mantenimiento Norte 2026"][2] == 1
    assert fichas()["Limpieza Sur 2026"][2] == 0


def test_un_contrato_a_nombre_de_una_ute_no_le_da_socios_a_la_empresa() -> None:
    """Al separar fichas, los socios salen de los nombres que son de la ficha."""
    adjudicar("L1", ("Alfa Sistemas SL", SL))
    resolve_unlinked_adjudicaciones()
    adjudicar("L2", ("UTE Gamma Redes SL - Delta Datos SL", SL))
    [(alfa,)] = filas("SELECT empresa_id FROM empresas")
    with connect() as c:
        c.execute("UPDATE adjudicaciones SET empresa_id = %s", (alfa,))
        assert utes_por_revisar(c, [alfa]) == {alfa: {"Alfa Sistemas SL"}}
