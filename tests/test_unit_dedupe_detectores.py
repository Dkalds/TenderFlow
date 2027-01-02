"""Los detectores de duplicados sin base de datos: qué marcan, qué cuentan y dónde se quedan.

Con varias filas por pasada, y alguna que el detector tenga que saltarse antes de las
buenas: con un solo par no se nota un ``continue`` cambiado por ``break``, un contador
que asigna en vez de sumar o un watermark que no avanza.
"""

from __future__ import annotations

from typing import Any
from unittest.mock import MagicMock

import pytest
from prometheus_client import REGISTRY

import services.dedupe as sd
from db.repositories import dedupe as dedupe_repo
from scraper.connectors.base import _post_ingestion
from shared.identidad_placsp import expediente_comparable
from tests.dedupe_comun import RepoEnMemoria

_UUID = "38d06b2c-6449-44f1-b47f-60ef10cc0ff6"
_UUID2 = "11111111-2222-3333-4444-555555555555"


@pytest.fixture
def repo(monkeypatch: pytest.MonkeyPatch) -> RepoEnMemoria:
    return RepoEnMemoria(monkeypatch)


def _metrica(nombre: str, **labels: str) -> float:
    return REGISTRY.get_sample_value(nombre, labels) or 0.0


def _marcadas(source_pair: str, status: str) -> float:
    return _metrica("dedupe_marked_total", source_pair=source_pair, status=status)


def _fila(id_externo: str, **campos: Any) -> dict[str, Any]:
    return {
        "id_externo": id_externo,
        "fuente": "pscp",
        "organo_contratacion": "Departament de Salut",
        "cpv": "72000000",
        "titulo": "Manteniment del SAP de l'hospital",
        "fecha_publicacion": "2026-05-01",
        "fecha_extraccion": "2026-05-02T00:00:00",
        **dict.fromkeys(("estado", "importe", "importe_tipo", "valor_estimado", "fecha_limite")),
        **campos,
    }


def _ted(numero: str, **campos: Any) -> dict[str, Any]:
    return {"id_externo": f"ted:{numero}", "fuente": "ted", **campos}


def _deeplink(id_evl: str) -> str:
    return (
        f"https://contrataciondelestado.es/wps/poc?uri=deeplink:detalle_licitacion&idEvl={id_evl}"
    )


def _ficha(uuid: str) -> str:
    return f"https://contractaciopublica.cat/ca/detall-publicacio/{uuid}/1"


# ── detect_duplicates: el mismo expediente en otra fuente ───────────────────


def test_detect_duplicates_cuenta_cada_par_y_no_se_para_en_las_que_salta(
    repo: RepoEnMemoria,
) -> None:
    """Una fila sin órgano, una candidata de otro órgano y un anuncio previo que
    taparía la licitación se saltan sin cortar la pasada."""
    repo.nuevas = [
        _fila("pscp:EXP-0", organo_contratacion=None),
        _fila("pscp:EXP-1", fecha_extraccion="2026-05-03T00:00:00"),
        _fila("pscp:EXP-2", fecha_extraccion="2026-05-05T00:00:00"),
        _fila("pscp:EXP-3", cpv="48000000", fecha_extraccion="2026-05-04T00:00:00"),
        _fila("pscp:EXP-4", cpv="48000000", fecha_extraccion=None),
    ]
    repo.otras = [
        _fila("EXP-1", fuente="placsp", organo_contratacion="Ajuntament de Girona"),
        _fila("EXP-1", fuente="placsp", estado="PRE"),
        _fila("EXP-1", fuente="placsp"),
        _fila("EXP-2", fuente="placsp"),
        _fila("EXP-3", fuente="placsp"),
        _fila("EXP-4", fuente="placsp"),
    ]
    pendientes_antes = _marcadas("placsp|pscp", "pending")

    resultado = sd.detect_duplicates(fuente="pscp")

    # Ni con el CPV igual se confirma aquí: lo decide `services.dedupe_revision`.
    assert resultado.as_dict() == {
        "fuente": "pscp",
        "evaluadas": 5,
        "confirmados": 0,
        "pendientes": 4,
    }
    assert repo.marcas == [
        ("pscp:EXP-1", "EXP-1", "departament de salut|EXP-1|7200", 0.8, "pending"),
        ("pscp:EXP-2", "EXP-2", "departament de salut|EXP-2|7200", 0.8, "pending"),
        ("pscp:EXP-3", "EXP-3", "departament de salut|EXP-3|4800", 0.8, "pending"),
        ("pscp:EXP-4", "EXP-4", "departament de salut|EXP-4|4800", 0.8, "pending"),
    ]
    assert _marcadas("placsp|pscp", "pending") - pendientes_antes == 4
    # La fracción marcada de la pasada: 4 de 5.
    assert _metrica("dedupe_match_rate", fuente="pscp") == 0.8
    # El watermark avanza hasta la extracción más reciente, no hasta la última
    # leída, y una fila sin fecha no lo mueve.
    assert repo.cursores == {"dedupe_pscp": "2026-05-05T00:00:00"}


def test_detect_duplicates_no_relee_lo_que_ya_vio(repo: RepoEnMemoria) -> None:
    repo.nuevas = [_fila("pscp:EXP-1")]
    repo.otras = [_fila("EXP-1", fuente="placsp")]

    sd.detect_duplicates(fuente="pscp")
    segunda = sd.detect_duplicates(fuente="pscp")

    assert repo.pedido_desde == ["", "2026-05-02T00:00:00"]
    assert segunda.evaluadas == 0


def test_la_marca_por_expediente_espera_a_que_la_agregada_deje_de_ser_un_previo(
    repo: RepoEnMemoria,
) -> None:
    """La canónica no cambia con el estado: la marca se escribe una vez, sin recíproca,
    cuando ya no tapa una licitación."""
    agregada = _fila("placsp_agregadas:1:1033/25", fuente="placsp_agregadas", estado="PRE")
    pscp = _fila(f"pscp:{_UUID}:1033/25", estado="PUB", fecha_publicacion="2026-05-08")

    repo.nuevas, repo.otras = [pscp], [agregada]
    sd.detect_duplicates(fuente="pscp")
    assert repo.marcas == []

    repo.nuevas, repo.otras = [{**agregada, "estado": "PUB"}], [pscp]
    sd.detect_duplicates(fuente="placsp_agregadas")
    assert [m[:2] for m in repo.marcas] == [(pscp["id_externo"], agregada["id_externo"])]


# ── detect_republicaciones: el mismo contrato reemitido con otro id ─────────


def test_las_reemisiones_van_a_revision_contadas_y_con_su_canonica(repo: RepoEnMemoria) -> None:
    """Todas ``pending``: coincidir en órgano, CPV4, mes y título no basta para
    confirmar. Una fila sin título, una sin gemela y la propia canónica se saltan."""
    repo.nuevas = [
        _fila("pscp:sin-titulo", titulo=None),
        _fila("pscp:solitaria", titulo="Un contrato que nadie más publica"),
        _fila("pscp:1", fecha_extraccion="2026-04-01T00:00:00"),
        _fila("pscp:2", fecha_extraccion="2026-05-06T00:00:00"),
        _fila("pscp:3", fecha_extraccion=None),
        # El orden de lectura no está fijado: la última no es la más reciente.
        _fila("pscp:4", titulo=None, fecha_extraccion="2026-05-05T00:00:00"),
    ]
    repo.otras = [
        _fila("pscp:1", fecha_extraccion="2026-04-01T00:00:00"),
        _fila("pscp:2"),
        _fila("pscp:3"),
        _fila("pscp:otro-organo", organo_contratacion="Ajuntament de Girona"),
    ]
    pendientes_antes = _marcadas("pscp|pscp", "pending")

    resultado = sd.detect_republicaciones(fuente="pscp")

    assert (resultado.evaluadas, resultado.pendientes, resultado.confirmados) == (6, 2, 0)
    assert [(m[0], m[1], m[3], m[4]) for m in repo.marcas] == [
        ("pscp:2", "pscp:1", 0.8, "pending"),
        ("pscp:3", "pscp:1", 0.8, "pending"),
    ]
    assert _marcadas("pscp|pscp", "pending") - pendientes_antes == 2
    assert repo.cursores == {"republicacion_pscp": "2026-05-06T00:00:00"}


_CONSULTA = _fila("placsp_consultas:L01:1/2026", fuente="placsp_consultas", estado="CPM")
_CONSULTA_REEMITIDA = {
    **_CONSULTA,
    "id_externo": "placsp_consultas:L01:1-2026",
    "fecha_publicacion": "2026-05-20",
}
_TED = _fila("ted:2-2026", fuente="ted", estado="PUB", fecha_publicacion="2026-05-10")
_TED_CORRIGENDO = {**_TED, "id_externo": "ted:3-2026", "fecha_publicacion": "2026-05-20"}
_TED_PREVIO = _fila("ted:1-2026", fuente="ted", estado="PRE")
_PLACSP = _fila("placsp:L01:EXP-1", fuente="placsp", estado="PUB", fecha_publicacion="2026-05-20")
_PSCP_PREVIO = _fila("pscp:previo", estado="PRE")
_RELANZADA = _fila("placsp:7738", fuente="placsp", estado="PUB", fecha_publicacion="2026-05-26")
_CERRADA = _fila("placsp:6486", fuente="placsp", estado="RES", fecha_publicacion="2026-05-10")


@pytest.mark.parametrize(
    ("nuevas", "publicables", "marcas"),
    [
        # Fuera del índice por no llegar al umbral de sustancia: se esconde la copia pobre.
        pytest.param(
            [_fila("pscp:B", fecha_publicacion="2026-05-19")],
            [_fila("pscp:A")],
            [("pscp:B", "pscp:A")],
            id="la-nueva-no-es-publicable",
        ),
        # Más antigua que la licitación de TED, la consulta era su canónica.
        pytest.param([_TED], [_CONSULTA, _TED], [], id="una-consulta-no-tapa-la-licitacion"),
        pytest.param([_TED], [_CONSULTA], [], id="ni-aunque-la-licitacion-no-sea-publicable"),
        # Con el caso de arriba: dos pasadas sobre el mismo par no dejan marcas recíprocas.
        pytest.param([_CONSULTA], [_CONSULTA, _TED], [], id="ni-la-consulta-tras-ted"),
        pytest.param([_CONSULTA], [_CONSULTA, _PLACSP], [], id="ni-la-consulta-tras-placsp"),
        pytest.param(
            [_CONSULTA_REEMITIDA],
            [_CONSULTA, _CONSULTA_REEMITIDA],
            [(_CONSULTA_REEMITIDA["id_externo"], _CONSULTA["id_externo"])],
            id="dos-consultas-si-colapsan",
        ),
        pytest.param([_TED], [_TED_PREVIO, _TED], [], id="un-previo-no-tapa-la-licitacion"),
        pytest.param(
            [_TED_CORRIGENDO],
            [_TED_PREVIO, _TED, _TED_CORRIGENDO],
            [("ted:3-2026", "ted:2-2026")],
            id="la-reemision-colapsa-aunque-haya-un-previo",
        ),
        # Al revés no esconde nada que se pueda presentar.
        pytest.param(
            [_PSCP_PREVIO],
            [_PSCP_PREVIO, _PLACSP],
            [("pscp:previo", "placsp:L01:EXP-1")],
            id="el-previo-si-va-tras-la-licitacion",
        ),
        pytest.param(
            [_fila("pscp:2026")],
            [_fila("pscp:2019", fecha_publicacion="2019-05-01")],
            [],
            id="la-edicion-de-2019-no-tapa-la-viva",
        ),
        # El aviso TED del relanzamiento sí: su estado no dice si sigue en plazo.
        pytest.param(
            [_RELANZADA, _TED],
            [_CERRADA, _RELANZADA, _TED],
            [("ted:2-2026", "placsp:6486")],
            id="el-relanzamiento-no-va-tras-el-cerrado",
        ),
    ],
)
def test_que_reemisiones_se_marcan(
    repo: RepoEnMemoria,
    nuevas: list[dict[str, Any]],
    publicables: list[dict[str, Any]],
    marcas: list[tuple[str, str]],
) -> None:
    repo.nuevas, repo.otras = nuevas, publicables

    sd.detect_republicaciones(fuente="pscp")

    assert [m[:2] for m in repo.marcas] == marcas


def test_una_pasada_sin_ninguna_clave_mueve_igualmente_el_watermark(repo: RepoEnMemoria) -> None:
    """Si no, la misma pasada se repite para siempre sobre las mismas filas."""
    repo.nuevas = [_fila("pscp:C", organo_contratacion=None)]

    assert sd.detect_republicaciones(fuente="pscp").evaluadas == 1
    assert repo.cursores == {"republicacion_pscp": "2026-05-02T00:00:00"}


def test_sin_cursor_las_reemisiones_empiezan_donde_se_les_dice(repo: RepoEnMemoria) -> None:
    sd.detect_republicaciones(fuente="pscp", sin_cursor_desde="2026-05-01")
    repo.cursores["republicacion_pscp"] = "2026-06-01"
    sd.detect_republicaciones(fuente="pscp", sin_cursor_desde="2026-05-01")

    assert repo.pedido_desde == ["2026-05-01", "2026-06-01"]


# ── Referencias cruzadas de TED (qué pareja elige: test_dedupe_referencias.py) ──


def _candidatas_de_referencia() -> list[dict[str, Any]]:
    return [
        _ted("9-2026", url=_deeplink("EVL1")),
        _ted("7-2026", url=_deeplink("EVL7")),
        {"id_externo": "pscp:a", "fuente": "pscp", "url": _deeplink("EVL1")},
        {"id_externo": "EXP-1", "fuente": "placsp", "url": _deeplink("EVL1")},
        {"id_externo": "EXP-PRE", "fuente": "placsp", "url": _deeplink("EVL2"), "estado": "PRE"},
        {"id_externo": f"pscp:{_UUID}:2026/1", "fuente": "pscp", "url": _ficha(_UUID)},
        {"id_externo": f"pscp:{_UUID2}:2026/2", "fuente": "pscp", "url": _ficha(_UUID2)},
        {"id_externo": "EXP-3", "fuente": "placsp", "organo_contratacion": "Ajuntament de Girona"},
    ]


def test_cada_aviso_ted_cuelga_del_expediente_que_identifica_su_referencia(
    repo: RepoEnMemoria,
) -> None:
    """``idEvl`` manda sobre la ficha catalana y esta sobre BT-22, que además exige
    el mismo órgano. PLACSP gana a otra fuente, y TED nunca es la respuesta."""
    repo.candidatas = _candidatas_de_referencia()
    girona = "Ajuntament de Girona"
    avisos = {
        "evl": ("Otro", sd.ReferenciaCruzada(id_evl="EVL1")),
        "solo-ted": ("Otro", sd.ReferenciaCruzada(id_evl="EVL7")),
        "ficha": ("Otro", sd.ReferenciaCruzada(procedimiento=_UUID)),
        "bt22": (girona, sd.ReferenciaCruzada(expediente="exp-3")),
        "bt22-otro-organo": ("Diputació de Lleida", sd.ReferenciaCruzada(expediente="EXP-3")),
        "vacio": (girona, sd.ReferenciaCruzada()),
        "manda-evl": (
            girona,
            sd.ReferenciaCruzada(id_evl="EVL1", procedimiento=_UUID2, expediente="EXP-3"),
        ),
        "manda-ficha": (girona, sd.ReferenciaCruzada(procedimiento=_UUID2, expediente="EXP-3")),
    }

    assert sd.expedientes_por_referencia(avisos) == {
        "evl": "EXP-1",
        "ficha": f"pscp:{_UUID}:2026/1",
        "bt22": "EXP-3",
        "manda-evl": "EXP-1",
        "manda-ficha": f"pscp:{_UUID2}:2026/2",
    }
    # Solo se piden candidatas para lo que los avisos referencian, sin repetir.
    assert repo.referencias_pedidas == [
        ("ted", [expediente_comparable("EXP-3")], ["EVL1", "EVL7"], [_UUID2, _UUID])
    ]


@pytest.mark.parametrize(
    ("servicio", "repositorio"),
    [
        ("retirar_marcas_que_tapan", "retirar_marcas_que_tapan_una_licitacion"),
        ("retirar_marcas_reciprocas", "retirar_marcas_reciprocas"),
    ],
)
def test_retirar_marcas_dice_cuantas_quito(
    monkeypatch: pytest.MonkeyPatch, servicio: str, repositorio: str
) -> None:
    monkeypatch.setattr(dedupe_repo, repositorio, lambda: 3)

    assert getattr(sd, servicio)() == 3


def test_detect_duplicados_por_referencia_confirma_y_cuenta_cada_par(repo: RepoEnMemoria) -> None:
    """Un aviso sin pareja y otro cuya pareja es un anuncio previo se saltan sin
    cortar la pasada; uno sin referencia ni se evalúa."""
    repo.candidatas = _candidatas_de_referencia()
    repo.por_id = {f"ted:{n}": _ted(str(n)) for n in range(6)}
    referencias = {
        "ted:0": sd.ReferenciaCruzada(id_evl="NADA", expediente="p.a. 23/2026"),
        "ted:1": sd.ReferenciaCruzada(id_evl="EVL2"),
        "ted:2": sd.ReferenciaCruzada(id_evl="EVL1"),
        "ted:3": sd.ReferenciaCruzada(procedimiento=_UUID),
        "ted:4": sd.ReferenciaCruzada(),
        "ted:5": sd.ReferenciaCruzada(expediente="EXP-A"),
    }
    antes = _marcadas("placsp|ted", "confirmed")

    resultado = sd.detect_duplicados_por_referencia(fuente="ted", referencias=referencias)

    assert (resultado.evaluadas, resultado.confirmados, resultado.pendientes) == (5, 2, 0)
    assert repo.marcas == [
        ("ted:2", "EXP-1", "idEvl:EVL1", 1.0, "confirmed"),
        ("ted:3", f"pscp:{_UUID}:2026/1", f"procedimiento:{_UUID}", 1.0, "confirmed"),
    ]
    assert _marcadas("placsp|ted", "confirmed") - antes == 1
    # El índice se acota a las referencias de la pasada, con el expediente comparable.
    assert repo.referencias_pedidas == [
        ("ted", ["EXP-A", "P.A.23/2026"], ["EVL1", "EVL2", "NADA"], [_UUID])
    ]


def test_sin_referencias_el_detector_no_toca_la_base(
    repo: RepoEnMemoria, monkeypatch: pytest.MonkeyPatch
) -> None:
    filas_por_id = MagicMock()
    monkeypatch.setattr(dedupe_repo, "filas_por_id", filas_por_id)

    resultado = sd.detect_duplicados_por_referencia(
        fuente="ted", referencias={"ted:1": sd.ReferenciaCruzada()}
    )

    assert (resultado.evaluadas, repo.referencias_pedidas) == (0, [])
    filas_por_id.assert_not_called()


def test_un_id_evl_anulado_y_republicado_empareja_con_la_republicacion(
    repo: RepoEnMemoria,
) -> None:
    """FUNDAE anuló el expediente que enlazaba su aviso TED y lo publicó de nuevo."""
    repo.candidatas = _candidatas_de_referencia()
    repo.anuladas = {
        "EVL-ANULADO": {"id_externo": "EXP-2026", "fuente": "placsp", "estado": "PUB"},
        "EVL1": {"id_externo": "NO-DEBE-USARSE", "fuente": "placsp", "estado": "PUB"},
    }
    repo.por_id = {"ted:0": _ted("0"), "ted:1": _ted("1")}

    resultado = sd.detect_duplicados_por_referencia(
        fuente="ted",
        referencias={
            "ted:0": sd.ReferenciaCruzada(id_evl="EVL-ANULADO"),
            "ted:1": sd.ReferenciaCruzada(id_evl="EVL1"),
        },
    )

    assert resultado.confirmados == 2
    assert repo.marcas == [
        ("ted:0", "EXP-2026", "idEvl:EVL-ANULADO", 1.0, "confirmed"),
        ("ted:1", "EXP-1", "idEvl:EVL1", 1.0, "confirmed"),
    ]
    # Solo se pregunta por el idEvl que ninguna fila visible lleva.
    assert repo.anuladas_pedidas == [["EVL-ANULADO"]]


# ── detect_duplicados_euskadi: el RSS vasco que reenvían las agregadas ──────


def test_cada_gemela_del_rss_vasco_se_confirma_salvo_la_que_taparia_una_licitacion(
    repo: RepoEnMemoria, monkeypatch: pytest.MonkeyPatch
) -> None:
    pares = [
        {"duplicada": "euskadi_rss:111", "canonica": "agregadas:A", "estado": "PUB"},
        {"duplicada": "euskadi_rss:222", "canonica": "agregadas:B", "estado": "PRE"},
        {"duplicada": "euskadi_rss:333", "canonica": "agregadas:C", "estado": "PUB"},
    ]
    monkeypatch.setattr(dedupe_repo, "gemelas_euskadi_en_agregadas", lambda: pares)
    antes = _marcadas(f"{sd.FUENTE_EUSKADI}|{sd.FUENTE_AGREGADAS}", "confirmed")

    resultado = sd.detect_duplicados_euskadi()

    assert (resultado.evaluadas, resultado.confirmados) == (3, 2)
    assert repo.marcas == [
        ("euskadi_rss:111", "agregadas:A", "carpeta_euskadi:111", 1.0, "confirmed"),
        ("euskadi_rss:333", "agregadas:C", "carpeta_euskadi:333", 1.0, "confirmed"),
    ]
    assert _marcadas(f"{sd.FUENTE_EUSKADI}|{sd.FUENTE_AGREGADAS}", "confirmed") - antes == 2


# ── Republicaciones que cita la ficha de la plataforma del comprador ────────


@pytest.mark.parametrize(
    ("fuente", "source_pair"), [("bulk_202610", "placsp|ted"), ("pscp", "pscp|ted")]
)
def test_la_ficha_marca_sus_anuncios_ted_y_los_cuenta_con_su_fuente(
    repo: RepoEnMemoria, fuente: str, source_pair: str
) -> None:
    """El carril bulk es PLACSP. El 0, sin nada en común con la ficha, no se marca ni cuenta."""
    repo.por_id = {
        "C": _fila("C", fuente=fuente),
        "ted:0": _ted("0"),
        "ted:1": _fila("ted:1", fuente="ted"),
        "ted:2": _fila("ted:2", fuente="ted"),
    }
    repo.visibles = {"C"}
    antes = _marcadas(source_pair, "confirmed")

    resultado = sd.marcar_republicaciones_ted("C", ["0", "2", "1", "99"])

    assert (resultado.marcadas, resultado.sin_canonica_visible) == (["ted:1", "ted:2"], [])
    assert repo.marcas == [
        ("ted:1", "C", "publicacion_oficial:ted:1", 1.0, "confirmed"),
        ("ted:2", "C", "publicacion_oficial:ted:2", 1.0, "confirmed"),
    ]
    assert _marcadas(source_pair, "confirmed") - antes == 2


def test_si_la_canonica_no_se_publica_los_anuncios_ted_quedan_como_cara_visible(
    repo: RepoEnMemoria,
) -> None:
    """Solo una pareja **confirmada** con otra fila les quita los pliegos."""
    repo.por_id = {"C": _fila("C")}
    repo.por_id |= {f"ted:{n}": _fila(f"ted:{n}", fuente="ted") for n in (1, 2, 3)}
    repo.pendientes = {"ted:2": "Y"}
    repo.confirmadas = {"ted:3": "Z"}

    resultado = sd.marcar_republicaciones_ted("C", ["1", "2", "3"])

    assert resultado.marcadas == []
    assert resultado.sin_canonica_visible == ["ted:1", "ted:2"]
    assert repo.marcas == []


@pytest.mark.parametrize("guardada", [_fila("C"), _fila("ted:1", fuente="ted")])
def test_sin_la_ficha_o_sin_su_anuncio_ted_guardados_no_hay_nada_que_marcar(
    repo: RepoEnMemoria, guardada: dict[str, Any]
) -> None:
    repo.por_id = {guardada["id_externo"]: guardada}
    repo.visibles = {"C"}

    resultado = sd.marcar_republicaciones_ted("C", ["1"])

    assert (resultado.marcadas, resultado.sin_canonica_visible) == ([], [])


def test_los_pliegos_de_varios_expedientes_salen_solo_de_sus_canonicas_confirmadas(
    repo: RepoEnMemoria,
) -> None:
    """Un par pendiente puede ser otro contrato: sus pliegos no se enseñan como propios."""
    repo.confirmadas = {"ted:1": "EXP-1"}
    repo.pendientes = {"ted:2": "EXP-2"}

    assert sd.expedientes_del_pliego(["ted:1", "ted:2"]) == {"ted:1": "EXP-1", "ted:2": "ted:2"}


# ── El cierre de la pasada del runner ───────────────────────────────────────


@pytest.fixture
def pasos(monkeypatch: pytest.MonkeyPatch) -> MagicMock:
    """Los pasos del dedupe en ``_post_ingestion``, doblados junto a los ajenos."""
    dobles = MagicMock()
    for nombre in (
        "detect_duplicates",
        "detect_republicaciones",
        "detect_duplicados_por_referencia",
        "detect_duplicados_euskadi",
        "detect_contratos_en_varios_perfiles",
        "retirar_marcas_que_tapan",
        "retirar_marcas_reciprocas",
    ):
        monkeypatch.setattr(sd, nombre, getattr(dobles, nombre))
    for ajeno in (
        "services.dedupe_revision.resolver_cola",
        "services.entity_resolution.resolve_all_unlinked",
        "services.contract_events.derive_new_events",
        "db.cache_signal.signal_cache_invalidation",
    ):
        monkeypatch.setattr(ajeno, MagicMock())
    return dobles


@pytest.mark.parametrize(
    ("fuente", "veces"), [("euskadi_rss", 1), ("placsp_agregadas", 1), ("pscp", 0)]
)
def test_el_cierre_lanza_el_dedupe_de_euskadi_solo_en_sus_fuentes(
    pasos: MagicMock, fuente: str, veces: int
) -> None:
    _post_ingestion(fuente)
    assert pasos.detect_duplicados_euskadi.call_count == veces


@pytest.mark.parametrize(("fuente", "veces"), [("placsp", 1), ("bulk_202611", 1), ("ted", 0)])
def test_el_cierre_busca_contratos_en_varios_perfiles_solo_tras_placsp(
    pasos: MagicMock, fuente: str, veces: int
) -> None:
    _post_ingestion(fuente)
    assert pasos.detect_contratos_en_varios_perfiles.call_count == veces


def test_el_cierre_pasa_las_referencias_al_detector_solo_si_las_hay(pasos: MagicMock) -> None:
    _post_ingestion("ted")
    _post_ingestion("ted", referencias={})
    pasos.detect_duplicados_por_referencia.assert_not_called()

    refs = {"ted:1": sd.ReferenciaCruzada(expediente="EXP-1")}
    _post_ingestion("ted", referencias=refs)
    pasos.detect_duplicados_por_referencia.assert_called_once_with(fuente="ted", referencias=refs)


def test_un_dedupe_roto_en_la_ingesta_deja_senal_y_no_la_tumba(pasos: MagicMock) -> None:
    """Sin el contador, un dedupe que reventara siempre no se vería en ninguna serie."""
    pasos.detect_duplicates.side_effect = RuntimeError("índice roto")
    antes = _metrica("dedupe_run_failed_total", fuente="pscp")

    _post_ingestion("pscp")

    assert _metrica("dedupe_run_failed_total", fuente="pscp") - antes == 1
