"""«Este dato está mal» se contrasta con la fuente y se cierra solo (F6.2, v210).

La red es lo único simulado: el parser del conector, el upsert, el reparto de
eventos y la campana son los reales.
"""

from __future__ import annotations

import copy
from typing import Any

import pytest
import requests

from scraper import reportes_dato as paso
from scraper.connectors.base import RawNotice, escribir_relectura
from scraper.connectors.pscp import PscpConnector
from scraper.connectors.ted import TedConnector
from services.reportes_dato import cerrar, contrastar, huella, registrar_reporte
from tests import conectores_comun as comun
from tests.usuarios import crear_usuario_con_organizacion

AVISO_TED = comun.AVISO_TED | {
    "notice-type": "can-standard",
    "estimated-value-proc": "100000",
    "winner-name": {"spa": ["Empresa Alfa S.A."]},
    "result-value-notice": "90000",
}
TED_ID = f"ted:{AVISO_TED['publication-number']}"
REGISTRO_PSCP = comun.REGISTRO_PSCP | {"pressupost_licitacio_sense": "120000"}
PSCP_ID = f"pscp:{comun.UUID_PSCP}:{REGISTRO_PSCP['codi_expedient']}"


class _Fuente:
    """La red de TED y de Socrata: responde lo que la fuente publica hoy."""

    def __init__(self) -> None:
        self.ted = [copy.deepcopy(AVISO_TED)]
        self.pscp = [copy.deepcopy(REGISTRO_PSCP)]
        self.caida = False
        self.peticiones = 0

    def _responder(self, cuerpo: object) -> requests.Response:
        self.peticiones += 1
        if self.caida:
            raise RuntimeError("la fuente no contesta")
        return comun.respuesta(cuerpo)

    def post(self, *_a: object, **_kw: object) -> requests.Response:
        return self._responder({"notices": self.ted})

    def get(self, *_a: object, **_kw: object) -> requests.Response:
        return self._responder(self.pscp)


@pytest.fixture()
def avisos(monkeypatch: pytest.MonkeyPatch) -> list[str]:
    enviados: list[str] = []
    monkeypatch.setattr(paso, "notify", lambda _nivel, _titulo, cuerpo: enviados.append(cuerpo))
    return enviados


@pytest.fixture()
def fuente(tmp_db: object, avisos: list[str], monkeypatch: pytest.MonkeyPatch) -> _Fuente:
    """Una fila de TED y otra de PSCP ingeridas, y la red de las dos simulada."""
    red: Any = _Fuente()
    ted = TedConnector(session=red)
    pscp = PscpConnector(dataset_id="abcd-1234", session=red)
    monkeypatch.setattr(paso, "_CONECTORES", {"ted": lambda: ted, "pscp": lambda: pscp})
    for conector, id_externo, crudo in ((ted, TED_ID, AVISO_TED), (pscp, PSCP_ID, REGISTRO_PSCP)):
        aviso = RawNotice(natural_id=id_externo.split(":", 1)[1], payload=crudo)
        parsed = conector.parse(aviso)
        assert parsed is not None
        escribir_relectura(conector, [parsed])
    return red


def _sql(consulta: str, *params: object) -> list[tuple[Any, ...]]:
    from db.database import connect

    with connect() as c:
        cur = c.execute(consulta, params)
        return [tuple(f) for f in cur.fetchall()] if cur.description else []


def _reportar(id_externo: str, tipo: Any, user_id: int | None = None) -> None:
    registrar_reporte(id_externo=id_externo, tipo=tipo, comentario=None, user_id=user_id)


def _estados() -> list[tuple[Any, ...]]:
    return _sql("SELECT reporte_estado, reporte_resuelto_por FROM ml_feedback ORDER BY id")


# La regla


def _datos(**cambios: Any) -> Any:
    return {
        "id_externo": "X",
        "fuente": "placsp",
        "fecha_extraccion": "2026-05-01T00:00:00+00:00",
        "importe": 100.0,
        "importe_base_sin_iva": 100.0,
        "importe_con_iva": None,
        "valor_estimado": None,
        "ccaa": "Aragón",
        "provincia": None,
        "adjudicatarios": [],
        "marcas_duplicado": [],
    } | cambios


def _veredicto(tipo: str, antes: Any, ahora: Any) -> str | None:
    veredicto = contrastar(
        tipo,
        creado_en="2026-05-05T00:00:00+00:00",
        huella_reportada=huella(tipo, antes),
        datos=ahora,
    )
    return veredicto.estado if veredicto else None


@pytest.mark.parametrize(
    ("tipo", "despues", "esperado"),
    [
        # La ingesta no ha vuelto a traer la fila: todavía no se sabe.
        ("importe", {}, None),
        ("importe", {"fecha_extraccion": "2026-05-09"}, "coincide_con_la_fuente"),
        ("importe", {"fecha_extraccion": "2026-05-09", "importe": 200.0}, "corregido"),
        # Lo que cambió no es lo que se reportó.
        ("ccaa", {"fecha_extraccion": "2026-05-09", "importe": 200.0}, "coincide_con_la_fuente"),
        # Cambió sin releer la fuente: es un relleno nuestro, no una corrección.
        ("importe", {"importe": 200.0}, None),
        ("ccaa", {"provincia": "Teruel"}, None),
        ("tecnologia", {}, "no_contrastable"),
        ("otro", {}, "no_contrastable"),
    ],
)
def test_contrastar(tipo: str, despues: dict[str, Any], esperado: str | None) -> None:
    assert _veredicto(tipo, _datos(), _datos(**despues)) == esperado


@pytest.mark.parametrize(
    ("antes", "despues", "esperado"),
    [
        ([], [], None),
        ([], ["pending X Y", "rejected Z X"], None),
        ([], ["confirmed X Y"], "corregido"),
        ([], ["rejected X Y"], "coincide_con_la_fuente"),
        # Una marca de antes del reporte no le da la razón.
        (["confirmed T X"], ["confirmed T X"], None),
        (["rejected T X"], ["rejected T X"], None),
        # Esta sí es nueva: la pareja que se reportó, decidida después.
        (["confirmed T X"], ["confirmed T X", "confirmed X Y"], "corregido"),
        (["pending X Y"], ["confirmed X Y"], "corregido"),
        (
            ["confirmed T X", "pending X Y"],
            ["confirmed T X", "rejected X Y"],
            "coincide_con_la_fuente",
        ),
    ],
)
def test_un_duplicado_se_decide_por_las_marcas_nuevas(
    antes: list[str], despues: list[str], esperado: str | None
) -> None:
    datos = _datos(marcas_duplicado=antes), _datos(marcas_duplicado=despues)
    assert _veredicto("duplicado", *datos) == esperado


@pytest.mark.parametrize(
    ("antes", "despues", "esperado"),
    [
        ([], [["B1", "uno"]], "corregido"),
        ([["B1", "uno"]], [["B2", "dos"]], "corregido"),
        ([["B1", "uno"], ["B2", "dos"]], [["B2", "dos"]], "corregido"),
        ([["B1", "uno"]], [["B1", "uno"]], "coincide_con_la_fuente"),
        # Se adjudicó otro lote: B1, el que se reportó, sigue ahí.
        ([["B1", "uno"]], [["B1", "uno"], ["B2", "dos"]], None),
        # La misma empresa, que ahora además trae su NIF.
        ([[None, "uno"]], [["B1", "uno"]], None),
    ],
)
def test_el_adjudicatario_solo_se_corrige_si_se_va_el_reportado(
    antes: list[Any], despues: list[Any], esperado: str | None
) -> None:
    reportado = _datos(adjudicatarios=antes)
    releido = _datos(adjudicatarios=despues, fecha_extraccion="2026-05-09")
    assert _veredicto("adjudicatario", reportado, releido) == esperado
    # Sin releer la fuente no hay veredicto, haya cambiado o no la lista.
    assert _veredicto("adjudicatario", reportado, _datos(adjudicatarios=despues)) is None


def test_un_expediente_que_ya_no_esta_no_se_puede_contrastar() -> None:
    veredicto = contrastar("importe", creado_en="2026", huella_reportada=None, datos=None)
    assert veredicto is not None and veredicto.estado == "no_contrastable"


def test_el_real_de_antes_de_v156_no_parece_una_correccion() -> None:
    assert huella("importe", _datos(importe=1234567.875)) == huella(
        "importe", _datos(importe=1234567.89)
    )


# El paso, contra Postgres


@pytest.mark.parametrize("id_externo", [TED_ID, PSCP_ID])
def test_si_la_fuente_publica_lo_mismo_se_cierra(fuente: _Fuente, id_externo: str) -> None:
    _reportar(id_externo, "importe")

    resumen = paso.resolver_reportes(presupuesto_s=30)

    assert resumen.releidos == 1
    assert _estados() == [("coincide_con_la_fuente", "auto:la_fuente_dice_lo_mismo")]


def test_repetir_el_reporte_de_un_dato_que_cambio_contrasta_el_dato_nuevo(fuente: _Fuente) -> None:
    """Lo que se contrasta es lo que la persona vio la última vez, no lo de la primera."""
    user_id, _ = crear_usuario_con_organizacion("repite@example.test")
    _reportar(TED_ID, "importe", user_id)
    _sql("UPDATE ml_feedback SET reporte_intentos = 6")
    fuente.ted[0]["estimated-value-proc"] = "250000"
    _sql("UPDATE licitaciones SET importe = 250000, valor_estimado = 250000")
    _reportar(TED_ID, "importe", user_id)

    paso.resolver_reportes(presupuesto_s=30)

    assert _estados() == [("coincide_con_la_fuente", "auto:la_fuente_dice_lo_mismo")]
    # Los intentos eran del dato anterior.
    assert _sql("SELECT reporte_intentos FROM ml_feedback") == [(0,)]


def test_repetir_un_reporte_de_duplicado_no_descarta_lo_que_ya_se_decidio(fuente: _Fuente) -> None:
    user_id, _ = crear_usuario_con_organizacion("repite@example.test")
    _reportar(TED_ID, "duplicado", user_id)
    paso.resolver_reportes(presupuesto_s=30)
    abierto = _sql("SELECT created_at, reporte_huella, reporte_intentos FROM ml_feedback")
    _sql(
        "INSERT INTO licitaciones_duplicados "
        "(licitacion_id, canonical_id, clave_match, confianza, status) "
        "VALUES (%s, %s, 'x', 1, 'confirmed')",
        TED_ID,
        PSCP_ID,
    )
    comentario = "Es el mismo que el otro."
    registrar_reporte(id_externo=TED_ID, tipo="duplicado", comentario=comentario, user_id=user_id)

    assert _sql("SELECT created_at, reporte_huella, reporte_intentos FROM ml_feedback") == abierto
    assert _sql("SELECT nota FROM ml_feedback") == [(comentario,)]
    paso.resolver_reportes(presupuesto_s=30)
    assert _estados() == [("corregido", "auto:duplicado_confirmado")]


@pytest.mark.parametrize("publica", ["250000", None], ids=["la-fuente-corrige", "la-fuente-calla"])
def test_un_reporte_repetido_durante_la_pasada_espera_a_la_siguiente(
    fuente: _Fuente, monkeypatch: pytest.MonkeyPatch, publica: str | None
) -> None:
    """El veredicto es del dato que se leyó al empezar, no del que se reporta después."""
    user_id, _ = crear_usuario_con_organizacion("repite@example.test")
    _reportar(TED_ID, "importe", user_id)
    fuente.caida = publica is None
    fuente.ted[0]["estimated-value-proc"] = publica
    releer = paso._releer

    def _releer_y_repetir(*args: Any) -> int:
        releidos = releer(*args)
        _sql("UPDATE licitaciones SET importe = 250000, valor_estimado = 250000")
        _reportar(TED_ID, "importe", user_id)
        return releidos

    monkeypatch.setattr(paso, "_releer", _releer_y_repetir)
    paso.resolver_reportes(presupuesto_s=30)

    abierto = "SELECT reporte_estado, reporte_intentos FROM ml_feedback"
    assert _sql(abierto) == [(None, 0)]

    monkeypatch.setattr(paso, "_releer", releer)
    fuente.caida = False
    fuente.ted[0]["estimated-value-proc"] = "250000"
    paso.resolver_reportes(presupuesto_s=30)
    assert _estados() == [("coincide_con_la_fuente", "auto:la_fuente_dice_lo_mismo")]


def test_si_ted_publica_otra_cosa_se_corrige_por_el_upsert(fuente: _Fuente) -> None:
    _sql("UPDATE licitaciones SET ccaa = 'Aragón' WHERE id_externo = %s", TED_ID)
    _sql(
        "UPDATE adjudicaciones SET nombre = 'Otra Empresa', nombre_normalizado = 'otra' "
        "WHERE licitacion_id = %s",
        TED_ID,
    )
    fuente.ted[0]["estimated-value-proc"] = "250000"
    for tipo in ("ccaa", "importe", "adjudicatario"):
        _reportar(TED_ID, tipo)

    paso.resolver_reportes(presupuesto_s=30)

    assert _estados() == [("corregido", "auto:la_fuente_dice_otra_cosa")] * 3
    assert _sql("SELECT ccaa, importe FROM licitaciones WHERE id_externo = %s", TED_ID) == [
        ("Andalucía", 250_000.0)
    ]
    assert _sql("SELECT nombre FROM adjudicaciones WHERE licitacion_id = %s", TED_ID) == [
        ("Empresa Alfa S.A.",)
    ]
    # Reversible: el valor anterior queda en el historial.
    assert _sql("SELECT changed_fields FROM licitaciones_history") == [("importe",)]


def test_si_la_pscp_publica_otra_cosa_se_corrige(fuente: _Fuente) -> None:
    # El código de expediente se repite entre órganos: esa ficha no es la suya.
    ajeno = copy.deepcopy(REGISTRO_PSCP)
    url = ajeno["enllac_publicacio"]["url"]
    ajeno["enllac_publicacio"]["url"] = url.replace(comun.UUID_PSCP[:4], "9999")
    ajeno["pressupost_licitacio_sense"] = "1"
    fuente.pscp[0]["pressupost_licitacio_sense"] = "150000"
    fuente.pscp.insert(0, ajeno)
    _reportar(PSCP_ID, "importe")

    paso.resolver_reportes(presupuesto_s=30)

    assert _estados() == [("corregido", "auto:la_fuente_dice_otra_cosa")]
    assert _sql("SELECT importe FROM licitaciones WHERE id_externo = %s", PSCP_ID) == [(150_000.0,)]


def test_sin_fuente_reintenta_y_acaba_avisando_al_propietario(
    fuente: _Fuente, avisos: list[str]
) -> None:
    fuente.caida = True
    _reportar(TED_ID, "importe")

    for _ in range(paso.MAX_INTENTOS - 1):
        paso.resolver_reportes(presupuesto_s=30)
        assert _estados() == [(None, None)]
    assert avisos == []
    paso.resolver_reportes(presupuesto_s=30)

    assert _estados() == [("no_contrastable", "auto:intentos_agotados")]
    assert len(avisos) == 1 and TED_ID in avisos[0]


def test_un_duplicado_antiguo_no_cierra_el_reporte_de_otro(fuente: _Fuente) -> None:
    _sql(
        "INSERT INTO licitaciones_duplicados "
        "(licitacion_id, canonical_id, clave_match, confianza, status) "
        "VALUES (%s, %s, 'x', 1, 'confirmed')",
        TED_ID,
        PSCP_ID,
    )
    _reportar(PSCP_ID, "duplicado")

    paso.resolver_reportes(presupuesto_s=30)
    assert _estados() == [(None, None)]

    _sql(
        "UPDATE licitaciones_duplicados SET licitacion_id = %s, canonical_id = %s", PSCP_ID, TED_ID
    )
    paso.resolver_reportes(presupuesto_s=30)
    assert _estados() == [("corregido", "auto:duplicado_confirmado")]


def test_un_reporte_que_falla_no_calla_el_aviso_de_los_demas(
    fuente: _Fuente, avisos: list[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    _reportar(TED_ID, "otro")
    _reportar(PSCP_ID, "tecnologia")
    _reportar(TED_ID, "tecnologia")
    ids = [f[0] for f in _sql("SELECT id FROM ml_feedback ORDER BY id")]

    def _falla_el_segundo(reporte_id: int, **kw: Any) -> bool:
        if reporte_id == ids[1]:
            raise RuntimeError("la base no contesta")
        return cerrar(reporte_id, **kw)

    monkeypatch.setattr(paso, "cerrar", _falla_el_segundo)

    resumen = paso.resolver_reportes(presupuesto_s=30)

    assert resumen.por_estado == {"no_contrastable": 2, "fallido": 1}
    assert [e for e, _ in _estados()] == ["no_contrastable", None, "no_contrastable"]
    assert len(avisos) == 1 and avisos[0].count(TED_ID) == 2


def test_sin_presupuesto_no_se_pide_nada(fuente: _Fuente) -> None:
    _reportar(TED_ID, "importe")

    paso.resolver_reportes(presupuesto_s=0)

    assert fuente.peticiones == 0
    assert _estados() == [(None, None)]


def test_cada_persona_tiene_su_turno_en_la_pasada(
    fuente: _Fuente, monkeypatch: pytest.MonkeyPatch
) -> None:
    """También el que ya lleva un intento, y los que envió una clave sin persona."""
    monkeypatch.setattr(paso, "_MAX_POR_PASADA", 3)
    fuente.caida = True
    una, otra = (crear_usuario_con_organizacion(f"{n}@example.test")[0] for n in ("una", "otra"))
    _reportar(TED_ID, "importe", otra)
    _reportar(TED_ID, "importe")
    paso.resolver_reportes(presupuesto_s=30)
    for tipo in ("importe", "ccaa", "adjudicatario"):
        _reportar(TED_ID, tipo, una)

    paso.resolver_reportes(presupuesto_s=30)

    intentos = "SELECT user_id, reporte_intentos FROM ml_feedback ORDER BY id"
    assert _sql(intentos) == [(otra, 2), (None, 2), (una, 1), (una, 0), (una, 0)]


def test_el_aviso_al_propietario_lleva_cada_reporte_en_una_linea(
    fuente: _Fuente, avisos: list[str]
) -> None:
    _reportar("REP\notra línea", "importe")

    paso.resolver_reportes(presupuesto_s=30)

    (aviso,) = avisos
    assert aviso.splitlines()[-1] == "- importe · REP otra línea"


def test_un_reporte_anterior_a_v210_se_contrasta_con_el_dato_de_hoy(fuente: _Fuente) -> None:
    _reportar(TED_ID, "importe")
    _sql("UPDATE ml_feedback SET reporte_huella = NULL")
    fuente.ted[0]["estimated-value-proc"] = "250000"

    paso.resolver_reportes(presupuesto_s=30)

    assert _estados()[0][0] == "corregido"


def test_quien_reporto_se_entera_y_una_persona_manda_sobre_la_regla(fuente: _Fuente) -> None:
    from scheduler.jobs.event_dispatch import dispatch_pending

    user_id, _ = crear_usuario_con_organizacion("reporta@example.test")
    _reportar(TED_ID, "importe", user_id)
    paso.resolver_reportes(presupuesto_s=30)
    ((reporte_id,),) = _sql("SELECT id FROM ml_feedback")

    # Un administrador le da la razón; después, ni la regla ni otra persona lo cambian.
    assert cerrar(reporte_id, estado="corregido", resuelto_por="7")
    assert not cerrar(reporte_id, estado="no_contrastable", resuelto_por="auto:x")
    assert not cerrar(reporte_id, estado="no_contrastable", resuelto_por="8")
    dispatch_pending()

    assert _estados() == [("corregido", "7")]
    assert _sql("SELECT type, user_id, licitacion_id FROM user_notifications ORDER BY id") == [
        (f"reporte_resuelto:{reporte_id}:{estado}", user_id, TED_ID)
        for estado in ("coincide_con_la_fuente", "corregido")
    ]
