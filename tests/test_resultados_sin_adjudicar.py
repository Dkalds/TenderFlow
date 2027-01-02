"""Lo que se cierra sin adjudicar se guarda, por lote cuando la fuente lo dice (CU-65).

Las entries de PLACSP son mínimas y siguen la lista ``TenderResultCode`` de CODICE: el
corpus real de ``tests/fixtures/placsp`` no trae ningún resultado desierto. Las filas de
TED y de PSCP repiten la forma de las publicadas (20521-2026 y el dataset ``ybgg-dgi6``).
"""

from __future__ import annotations

from collections.abc import Iterator
from typing import Any
from unittest.mock import patch

import pytest

from db.alembic.versions import v260_resultados_sin_adjudicar as migracion
from db.database import Adjudicacion, Licitacion, Lote, connect
from db.repositories.resultados import (
    ResultadoSinAdjudicar,
    motivos_de_expedientes,
    sin_adjudicar_de,
)
from scraper.codice_parser import parse_adjudicaciones, parse_resultados_sin_adjudicar
from scraper.connectors.base import ParsedTender, RawNotice, run_connector
from scraper.connectors.placsp import _PlacspParseCore
from scraper.connectors.pscp import PscpConnector
from tests.codice_comun import adjudicacion, entry
from tests.conectores_comun import REGISTRO_PSCP, parsear_pscp, parsear_ted


def _resultado(codigo: str, *, lote: str | None = None, fecha: str = "2026-11-20") -> str:
    """``TenderResult`` sin ``WinningParty``, con el lote donde lo publica PLACSP."""
    proyecto = (
        "<cac:AwardedTenderedProject>"
        f"<cbc:ProcurementProjectLotID>{lote}</cbc:ProcurementProjectLotID>"
        "</cac:AwardedTenderedProject>"
        if lote
        else ""
    )
    return (
        f"<cac:TenderResult><cbc:ResultCode>{codigo}</cbc:ResultCode>"
        "<cbc:Description>No se presentan ofertas</cbc:Description>"
        f"<cbc:AwardDate>{fecha}</cbc:AwardDate>"
        "<cbc:ReceivedTenderQuantity>0</cbc:ReceivedTenderQuantity>"
        f"{proyecto}</cac:TenderResult>"
    )


@pytest.mark.parametrize(
    ("codigo", "motivo"),
    [
        ("3", "desierto"),
        ("4", "desistimiento"),
        ("5", "renuncia"),
        ("6", "desierto"),
        ("7", "desierto"),
    ],
)
def test_placsp_lee_el_resultado_sin_ganador(codigo: str, motivo: str) -> None:
    desierta = entry(_resultado(codigo))

    assert parse_resultados_sin_adjudicar(desierta, "X") == [
        ResultadoSinAdjudicar("X", motivo, "", "No se presentan ofertas", "2026-11-20", 0)
    ]
    assert parse_adjudicaciones(desierta, "X") == []


def test_placsp_reparte_por_lote_y_no_confunde_lo_adjudicado() -> None:
    mixta = entry(adjudicacion(lote="1") + _resultado("3", lote="2", fecha="0026-11-20"))

    (desierto,) = parse_resultados_sin_adjudicar(mixta, "X")
    # Un año de dos cifras no es una fecha: sin dato.
    assert (desierto.lote_numero, desierto.fecha) == ("2", None)
    assert [a.lote_numero_raw for a in parse_adjudicaciones(mixta, "X")] == ["1"]


def test_el_conector_de_placsp_lo_entrega() -> None:
    organo = (
        "<cacext:LocatedContractingParty><cac:Party><cac:PartyIdentification>"
        '<cbc:ID schemeName="ID_PLATAFORMA">10000</cbc:ID>'
        "</cac:PartyIdentification></cac:Party></cacext:LocatedContractingParty>"
    )
    parsed = _PlacspParseCore().parse_entry_elem(
        entry(f"<cbc:ContractFolderID>E/1</cbc:ContractFolderID>{organo}{_resultado('3')}"),
        fuente="placsp",
    )
    assert parsed is not None
    assert [(r.licitacion_id, r.motivo) for r in parsed.sin_adjudicar] == [
        (parsed.licitacion.id_externo, "desierto")
    ]


@pytest.mark.parametrize(
    ("campos", "esperado"),
    [
        ({"resultat": "Desert", "numero_lot": "Lot 6"}, ("desierto", "6", None)),
        (
            {"resultat": "Desistiment", "data_publicacio_anul": "2026-03-02T00:00:00.000"},
            ("desistimiento", "", "2026-03-02"),
        ),
        ({"resultat": "Renúncia"}, ("renuncia", "", None)),
        ({"resultat": "Adjudicació"}, None),
        ({}, None),
    ],
)
def test_pscp_lee_resultat(campos: dict[str, str], esperado: tuple[str, str, str | None]) -> None:
    filas = parsear_pscp(**campos).sin_adjudicar
    assert [(r.motivo, r.lote_numero, r.fecha) for r in filas] == ([esperado] if esperado else [])


@pytest.mark.parametrize(
    ("estados", "motivos", "esperado"),
    [
        # 20521-2026: seis lotes adjudicados y el séptimo sin ofertas.
        (["selec-w", "clos-nw"], ["no-rece"], [("2", "desierto")]),
        # Cerrados todos: el expediente entero, sin lote.
        (["clos-nw", "clos-nw"], ["no-rece", "all-rej"], [("", "desierto")]),
        (["clos-nw", "clos-nw"], ["no-rece", "ins-fund"], [("", "sin_adjudicar")]),
        # `open-nw` aún no se ha decidido, y un motivo de menos no se reparte a ciegas.
        (["open-nw", "clos-nw"], None, [("2", "sin_adjudicar")]),
        (["selec-w", "selec-w"], None, []),
    ],
)
def test_ted_lee_los_lotes_cerrados_sin_ganador(
    estados: list[str], motivos: list[str] | None, esperado: list[tuple[str, str]]
) -> None:
    aviso = {
        "notice-type": "can-standard",
        "winner-selection-status": estados,
        "BT-13713-LotResult": ["LOT-0001", "LOT-0002"],
        "non-award-justification": motivos,
    }
    assert [(r.lote_numero, r.motivo) for r in parsear_ted(aviso).sin_adjudicar] == esperado


@pytest.mark.parametrize(
    ("lotes", "esperado"),
    [
        (["LOT-0007"], ["7"]),
        (["LOT-0002", "LOT-0003"], ["2", "3"]),
        (["LOT-0000"], [""]),
        (["LOT-0001"], [""]),
    ],
)
def test_ted_no_da_por_entero_el_aviso_que_solo_trae_algunos_lotes(
    lotes: list[str], esperado: list[str]
) -> None:
    aviso = {
        "notice-type": "can-standard",
        "winner-selection-status": ["clos-nw"] * len(lotes),
        "BT-13713-LotResult": lotes,
        "non-award-justification": ["no-rece"] * len(lotes),
    }
    assert [r.lote_numero for r in parsear_ted(aviso).sin_adjudicar] == esperado


# ── Ingesta ──────────────────────────────────────────────────────────────────


class _Fuente:
    """Un conector que entrega lecturas ya hechas, para probar lo que se guarda."""

    source_id = "fake"

    def __init__(self, *lecturas: ParsedTender) -> None:
        self.lecturas = lecturas

    def fetch(self, cursor: object) -> Iterator[RawNotice]:
        yield from (RawNotice(natural_id=str(i), payload=p) for i, p in enumerate(self.lecturas))

    def parse(self, raw: RawNotice) -> Any:
        return raw.payload

    def new_cursor(self) -> None:
        return None


class _Relectura(_Fuente):
    """La de PSCP, que lo lee todo antes de escribir."""

    relectura = repite_filas_sin_lote = True


def _lectura(
    *, ganados: str = "", desiertos: str = "", estado: str | None = "RES", **campos: Any
) -> ParsedTender:
    """Un expediente de dos lotes: ``ganados`` y ``desiertos`` dicen qué pasó con cada uno."""
    return ParsedTender(
        licitacion=Licitacion(id_externo="E", titulo="Redes", fuente="fake", estado=estado),
        lotes=[Lote(licitacion_id="E", numero=n) for n in "12"],
        adjudicaciones=[
            Adjudicacion(licitacion_id="E", nombre=f"Empresa {n}", lote_numero_raw=n)
            for n in ganados
        ],
        sin_adjudicar=[ResultadoSinAdjudicar("E", "desierto", n.strip()) for n in desiertos],
        **campos,
    )


def _guardado() -> tuple[list[str], list[str]]:
    """``(lotes con ganador, lotes sin adjudicar)``."""
    with connect() as c:
        ganados = c.execute(
            "SELECT lo.numero FROM adjudicaciones a JOIN lotes lo ON lo.id = a.lote_id ORDER BY 1"
        ).fetchall()
        desiertos = c.execute(
            "SELECT lote_numero FROM resultados_sin_adjudicar ORDER BY 1"
        ).fetchall()
    return [f[0] for f in ganados], [f[0] for f in desiertos]


def test_releer_no_duplica_y_cada_lectura_sustituye_a_la_anterior(tmp_db: Any) -> None:
    for lectura, esperado in (
        (_lectura(ganados="1", desiertos="2"), (["1"], ["2"])),
        (_lectura(ganados="1", desiertos="2"), (["1"], ["2"])),
        # El desierto se adjudica después…
        (_lectura(ganados="12"), (["1", "2"], [])),
        # … y al revés: la adjudicación que la fuente ya no da deja de contar.
        (_lectura(desiertos="12"), ([], ["1", "2"])),
        # Una lectura sin resultados no dice nada de ellos.
        (_lectura(), ([], ["1", "2"])),
        # Con ganador en el mismo lote, manda el ganador.
        (_lectura(ganados="1", desiertos="12"), (["1"], ["2"])),
    ):
        run_connector(_Fuente(lectura))
        assert _guardado() == esperado


def test_pscp_trae_cada_lote_en_su_fila(tmp_db: Any) -> None:
    por_fila = {"acumular_lotes": True}
    run_connector(_Fuente(_lectura(ganados="1", **por_fila), _lectura(desiertos="2", **por_fila)))
    assert _guardado() == (["1"], ["2"])

    # El ganador del 1 renuncia y el 2 se adjudica: cada fila cambia la de su lote.
    run_connector(_Fuente(_lectura(desiertos="1", **por_fila), _lectura(ganados="2", **por_fila)))
    assert _guardado() == (["2"], ["1"])


def test_el_lote_de_pscp_que_llega_solo_no_toca_los_demas(tmp_db: Any) -> None:
    """La fila de un lote cambia un día en que las de los otros no: cada una es solo la suya."""
    por_fila = {"acumular_lotes": True}
    primera = _lectura(ganados="1", **por_fila)
    primera.lotes = primera.lotes[:1]
    segunda = _lectura(desiertos="2", **por_fila)
    segunda.lotes = segunda.lotes[1:]
    run_connector(_Fuente(primera))
    run_connector(_Fuente(segunda))
    assert _guardado() == (["1"], ["2"])

    # El 2 se adjudica después, también solo.
    segunda = _lectura(ganados="2", **por_fila)
    segunda.lotes = segunda.lotes[1:]
    run_connector(_Fuente(segunda))
    assert _guardado() == (["1", "2"], [])

    # Y el 1 renuncia: se va su ganador y se queda el del 2.
    primera = _lectura(desiertos="1", **por_fila)
    primera.lotes = primera.lotes[:1]
    run_connector(_Fuente(primera))
    assert _guardado() == (["2"], ["1"])


def test_un_lote_suelto_desierto_no_borra_al_ganador_que_no_dice_su_lote(tmp_db: Any) -> None:
    """Lo de PSCP anterior a 2027 se guardó sin lote: no se sabe si el ganador es del que llega."""
    run_connector(_Fuente(_sin_lote(("Una", "B11111111"), ("Otra", "B22222222"), ("Tercera", ""))))

    run_connector(_Fuente(_lectura(desiertos="2", acumular_lotes=True)))
    assert _nombres() == ["Otra", "Tercera", "Una"]
    # Una dice ya su lote y sería la misma contada dos veces. Las demás siguen sin decirlo.
    con_lote = _lectura(ganados="1", acumular_lotes=True)
    con_lote.adjudicaciones[0].nif = "B11111111"
    run_connector(_Fuente(con_lote))
    assert _nombres() == ["Empresa 1", "Otra", "Tercera"]


def _sin_lote(*ganadores: tuple[str, str], **campos: Any) -> ParsedTender:
    """Una fila que no dice de qué lote es, con los ``(nombre, NIF)`` de quien ganó."""
    lectura = _lectura(**campos)
    lectura.lotes = []
    lectura.adjudicaciones = [
        Adjudicacion(licitacion_id="E", nombre=nombre, nif=nif or None) for nombre, nif in ganadores
    ]
    return lectura


def _nombres() -> list[str]:
    with connect() as c:
        filas = c.execute("SELECT nombre FROM adjudicaciones ORDER BY 1").fetchall()
    return [f[0] for f in filas]


@pytest.mark.parametrize("al_reves", [False, True])
def test_sin_lote_el_ganador_publicado_vale_mas_que_la_fila_desierta(
    tmp_db: Any, al_reves: bool
) -> None:
    """Dos filas de la misma versión, y solo una trae al adjudicatario."""
    filas = [_sin_lote(desiertos=" "), _sin_lote(("Empresa", ""))]
    run_connector(_Fuente(*(reversed(filas) if al_reves else filas)))
    assert (_nombres(), _guardado()[1]) == (["Empresa"], [])


@pytest.mark.parametrize("al_reves", [False, True])
def test_la_relectura_no_elige_entre_filas_pero_quita_el_desierto_con_ganador(
    tmp_db: Any, al_reves: bool
) -> None:
    run_connector(_Fuente(_sin_lote(desiertos=" ")))
    filas = [_sin_lote(desiertos=" "), _sin_lote(("Empresa", ""))]
    assert run_connector(_Relectura(*(reversed(filas) if al_reves else filas))).repetidos == 1
    assert (_nombres(), _guardado()[1]) == ([], [])


def test_el_lote_que_llega_sin_resultado_conserva_el_que_tenia(tmp_db: Any) -> None:
    """Trae los dos lotes y solo dice cómo acabó el 2: del 1 no dice nada."""
    for guardado, esperado in (
        (_lectura(ganados="1"), (["1", "2"], [])),
        (_lectura(desiertos="1"), (["2"], ["1"])),
    ):
        run_connector(_Fuente(guardado))
        run_connector(_Fuente(_lectura(ganados="2", acumular_lotes=True)))
        assert _guardado() == esperado


_DESIERTO = {"numero_lot": "1", "resultat": "Desert"}
_OBRAS = {"numero_lot": "2", "codi_cpv": "45000000", "objecte_contracte": "Pavimentació"}


def _pasada_pscp(
    monkeypatch: pytest.MonkeyPatch, *lotes: dict[str, str], **conector: Any
) -> dict[str, Any]:
    """Una pasada de PSCP que trae esos lotes del expediente ``E``, y cómo queda entero."""
    pscp = PscpConnector(dataset_id="test-test", **conector)
    filas = [
        RawNotice("E", {**REGISTRO_PSCP, "fase_publicacio": "Formalització", **lote})
        for lote in lotes
    ]
    monkeypatch.setattr(pscp, "fetch", lambda _cursor: iter(filas))
    run_connector(pscp)
    return motivos_de_expedientes(["pscp:E"])


def test_con_un_lote_de_otro_sector_no_se_dice_que_el_expediente_quedo_desierto(
    tmp_db: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    """La puerta tecnológica mira cada fila: del lote que descarta no queda cómo acabó."""
    assert _pasada_pscp(monkeypatch, _DESIERTO) == {"pscp:E": "desierto"}
    assert _pasada_pscp(monkeypatch, _DESIERTO, _OBRAS) == {}
    # Otro día llega solo el desierto: el otro lote sigue sin guardarse.
    assert _pasada_pscp(monkeypatch, _DESIERTO) == {}
    # Una relectura lo lee todo, y ya no está.
    assert _pasada_pscp(monkeypatch, _DESIERTO, desde="2026-01-01") == {"pscp:E": "desierto"}


@pytest.mark.parametrize("detras", [[], ["OTRO", "CORTE"]])
def test_el_lote_de_otro_sector_cuenta_aunque_llegue_con_lo_demas_ya_escrito(
    tmp_db: Any, monkeypatch: pytest.MonkeyPatch, detras: list[str]
) -> None:
    """Es el último de la pasada, o esta se corta con el cursor ya pasado de él."""

    def fetch(_cursor: object) -> Iterator[RawNotice]:
        yield RawNotice("E", {**REGISTRO_PSCP, "fase_publicacio": "Formalització", **_DESIERTO})
        yield RawNotice("E", {**REGISTRO_PSCP, **_OBRAS})
        for expediente in detras:
            if expediente == "CORTE":
                raise ConnectionError
            yield RawNotice(expediente, REGISTRO_PSCP)

    conector = PscpConnector(dataset_id="test-test")
    monkeypatch.setattr(conector, "fetch", fetch)
    run_connector(conector, batch_size=1)
    assert motivos_de_expedientes(["pscp:E"]) == {}


def test_la_relectura_de_un_cpv_no_toca_los_lotes_que_no_lee(
    tmp_db: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    de_un_cpv = {"desde": "2026-01-01", "solo_cpv": ("72",)}
    ganado = {"numero_lot": "2", "denominacio_adjudicatari": "Empresa"}
    _pasada_pscp(monkeypatch, _DESIERTO, ganado)
    _pasada_pscp(monkeypatch, _DESIERTO, **de_un_cpv)
    assert _guardado() == (["2"], ["1"])

    # Y del que solo se ha leído así no se sabe si tiene más lotes.
    with connect() as c:
        c.execute("DELETE FROM licitaciones")
    assert _pasada_pscp(monkeypatch, _DESIERTO, **de_un_cpv) == {}


def test_lo_que_se_reabre_deja_de_decir_que_quedo_desierto(tmp_db: Any) -> None:
    run_connector(_Fuente(_lectura(desiertos=" ")))
    assert [r.motivo for r in sin_adjudicar_de("E")] == ["desierto"]
    with connect() as c:
        c.execute("UPDATE licitaciones SET estado = 'PUB', fecha_limite = '2999-01-01'")
    assert sin_adjudicar_de("E") == []


@pytest.mark.parametrize(
    ("estado", "esperado"), [("PUB", []), ("EV", []), ("RES", ["2"]), (None, ["2"])]
)
def test_el_desierto_se_borra_si_la_fuente_reabre_el_concurso(
    tmp_db: Any, estado: str | None, esperado: list[str]
) -> None:
    """Sin resultados no se toca lo adjudicado, y sin un estado que lo diga, tampoco el desierto."""
    run_connector(_Fuente(_lectura(ganados="1", desiertos="2")))
    run_connector(_Fuente(_lectura(estado=estado)))
    assert _guardado() == (["1"], esperado)


def test_el_lote_de_pscp_que_se_reabre_deja_de_constar_desierto(tmp_db: Any) -> None:
    """Cada fila es de su lote: el 1 vuelve a salir, y del 2 no llega nada."""
    run_connector(_Fuente(_lectura(desiertos="12")))
    reabierto = _lectura(estado="PUB", acumular_lotes=True)
    reabierto.lotes = reabierto.lotes[:1]
    run_connector(_Fuente(reabierto))
    assert _guardado() == ([], ["2"])


@pytest.mark.parametrize("al_reves", [False, True])
def test_con_dos_filas_del_mismo_lote_vale_la_que_tiene_ganador(
    tmp_db: Any, al_reves: bool
) -> None:
    """La pasada diaria las lee de la más vieja a la más nueva, y la relectura al revés."""
    filas = [
        _lectura(ganados="1", acumular_lotes=True),
        _lectura(desiertos="12", acumular_lotes=True),
    ]
    run_connector(_Fuente(*(reversed(filas) if al_reves else filas)))
    assert _guardado() == (["1"], ["2"])


@pytest.mark.parametrize("fuente", [_Fuente, _Relectura])
@pytest.mark.parametrize(
    ("antes", "despues", "esperado"),
    [
        ({"ganados": "1"}, {"desiertos": "1"}, ([], ["1"])),
        ({"desiertos": "1"}, {"ganados": "1"}, (["1"], [])),
        ({"desiertos": "1"}, {"estado": "PUB"}, ([], [])),
    ],
)
def test_de_un_lote_manda_la_version_mas_nueva(
    tmp_db: Any,
    fuente: type[_Fuente],
    antes: dict[str, str],
    despues: dict[str, str],
    esperado: tuple[list[str], list[str]],
) -> None:
    """Juntas en una pasada dicen lo mismo que leídas cada una en la suya."""
    filas = [_lectura(**antes, acumular_lotes=True), _lectura(**despues, acumular_lotes=True)]
    for fila, mes in zip(filas, ("06", "09"), strict=True):
        fila.lotes = fila.lotes[:1]
        fila.licitacion.fecha_actualizacion_fuente = f"2026-{mes}-01T00:00:00"
    run_connector(fuente(*filas))
    assert _guardado() == esperado


@pytest.mark.parametrize(("fuente", "errores"), [(_Fuente, 0), (_Relectura, 1)])
def test_la_relectura_cuenta_los_desiertos_que_no_pudo_escribir(
    tmp_db: Any, fuente: type[_Fuente], errores: int
) -> None:
    """Si no, daría por leído un expediente que la fuente no va a volver a publicar."""
    with patch("scraper.connectors.base.resultados.reemplazar_de_expedientes", side_effect=OSError):
        assert run_connector(fuente(_lectura(desiertos="1"))).errores == errores


def test_el_expediente_solo_queda_desierto_si_lo_quedan_todos_sus_lotes(tmp_db: Any) -> None:
    for lectura, motivo in (
        (_lectura(ganados="1", desiertos="2"), {}),
        (_lectura(desiertos="2"), {}),
        (_lectura(desiertos="12"), {"E": "desierto"}),
        (_lectura(desiertos=" "), {"E": "desierto"}),
    ):
        run_connector(_Fuente(lectura))
        assert motivos_de_expedientes(["E"]) == motivo


def test_la_migracion_baja_y_vuelve_a_subir_sin_tocar_lo_adjudicado(tmp_db: Any) -> None:
    run_connector(_Fuente(_lectura(ganados="1", desiertos="2")))
    with connect() as c, patch.object(migracion, "op") as op_falso:
        op_falso.get_bind.return_value.dialect.name = "postgresql"
        op_falso.execute.side_effect = c.execute
        migracion.downgrade()
        assert c.execute("SELECT to_regclass('resultados_sin_adjudicar')").fetchone()[0] is None
        migracion.upgrade()
        migracion.upgrade()
    assert _guardado() == (["1"], [])
