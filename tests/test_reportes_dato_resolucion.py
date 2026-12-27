"""«Este dato está mal» se contrasta con la fuente y se cierra solo (F6.2, v210).

La red es lo único simulado: el parser del conector, el upsert, el reparto de
eventos y la campana son los reales.
"""

from __future__ import annotations

import copy
from typing import Any

import pytest

from scraper import reportes_dato as paso
from scraper.connectors.base import RawNotice, escribir_relectura
from scraper.connectors.pscp import PscpConnector
from scraper.connectors.ted import TedConnector
from services.reportes_dato import contrastar, huella, registrar_reporte

TED_ID = "ted:100001-2026"
AVISO_TED: dict[str, Any] = {
    "publication-number": "100001-2026",
    "notice-type": "can-standard",
    "notice-title": {"spa": ["España - Servicios TIC - Soporte de una plataforma"]},
    "buyer-name": {"spa": ["Organo de prueba"]},
    "classification-cpv": ["72000000"],
    "publication-date": "2026-06-01+02:00",
    "estimated-value-proc": "100000",
    "place-of-performance": ["ESP", "ES618"],
    "contract-nature": ["services"],
    "winner-name": {"spa": ["Empresa Alfa S.A."]},
    "result-value-notice": "90000",
}

FICHA = "11111111-2222-3333-4444-555555555555"
PSCP_ID = f"pscp:{FICHA}:EXP/1"
REGISTRO_PSCP: dict[str, Any] = {
    "codi_expedient": "EXP/1",
    "objecte_contracte": "Manteniment de SAP",
    "nom_organ": "Organ de prova",
    "codi_cpv": "72000000",
    "fase_publicacio": "Anunci de licitació",
    "data_publicacio_anunci": "2026-05-20T00:00:00.000",
    "pressupost_licitacio_sense": "120000",
    "codi_nuts": "ES511",
    "enllac_publicacio": {"url": f"https://contractaciopublica.cat/ca/detall-publicacio/{FICHA}/1"},
}


class _Respuesta:
    def __init__(self, cuerpo: object) -> None:
        self._cuerpo = cuerpo

    def raise_for_status(self) -> None: ...

    def json(self) -> object:
        return self._cuerpo


class _Fuente:
    """La red de TED y de Socrata: responde lo que la fuente publica hoy."""

    def __init__(self) -> None:
        self.ted = [copy.deepcopy(AVISO_TED)]
        self.pscp = [copy.deepcopy(REGISTRO_PSCP)]
        self.caida = False
        self.peticiones = 0

    def _responder(self, cuerpo: object) -> _Respuesta:
        self.peticiones += 1
        if self.caida:
            raise RuntimeError("la fuente no contesta")
        return _Respuesta(cuerpo)

    def post(self, *_a: object, **_kw: object) -> _Respuesta:
        return self._responder({"notices": self.ted})

    def get(self, *_a: object, **_kw: object) -> _Respuesta:
        return self._responder(self.pscp)


@pytest.fixture()
def avisos(monkeypatch: pytest.MonkeyPatch) -> list[str]:
    enviados: list[str] = []
    monkeypatch.setattr(paso, "notify", lambda _nivel, _titulo, cuerpo: enviados.append(cuerpo))
    return enviados


@pytest.fixture()
def fuente(tmp_db: object, avisos: list[str], monkeypatch: pytest.MonkeyPatch) -> _Fuente:
    """Una fila de TED y otra de PSCP ingeridas, y la red de las dos simulada."""
    red = _Fuente()
    ted = lambda: TedConnector(session=red)  # type: ignore[arg-type]  # noqa: E731  # red simulada
    pscp = lambda: PscpConnector(  # noqa: E731
        dataset_id="abcd-1234",
        session=red,  # type: ignore[arg-type]  # red simulada
    )
    monkeypatch.setattr(paso, "_CONECTORES", {"ted": ted, "pscp": pscp})
    for conector, natural_id, crudo in (
        (ted(), "100001-2026", AVISO_TED),
        (pscp(), f"{FICHA}:EXP/1", REGISTRO_PSCP),
    ):
        parsed = conector.parse(RawNotice(natural_id=natural_id, payload=crudo))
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


# ---------------------------------------------------------------------------
# La regla
# ---------------------------------------------------------------------------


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
        ("duplicado", {}, None),
        ("duplicado", {"marcas_duplicado": ["pending X Y", "rejected Z X"]}, None),
        ("duplicado", {"marcas_duplicado": ["confirmed X Y"]}, "corregido"),
        ("duplicado", {"marcas_duplicado": ["rejected X Y"]}, "coincide_con_la_fuente"),
    ],
)
def test_contrastar(tipo: str, despues: dict[str, Any], esperado: str | None) -> None:
    assert _veredicto(tipo, _datos(), _datos(**despues)) == esperado


def _veredicto(tipo: str, antes: Any, ahora: Any) -> str | None:
    veredicto = contrastar(
        tipo,
        creado_en="2026-05-05T00:00:00+00:00",
        huella_reportada=huella(tipo, antes),
        datos=ahora,
    )
    return veredicto.estado if veredicto else None


@pytest.mark.parametrize(
    ("antes", "despues", "esperado"),
    [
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
def test_una_marca_de_antes_del_reporte_no_le_da_la_razon(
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
    ahora = _datos(adjudicatarios=despues, fecha_extraccion="2026-05-09")
    assert _veredicto("adjudicatario", _datos(adjudicatarios=antes), ahora) == esperado
    # Sin releer la fuente no hay veredicto, haya cambiado o no la lista.
    sin_releer = _datos(adjudicatarios=despues)
    assert _veredicto("adjudicatario", _datos(adjudicatarios=antes), sin_releer) is None


def test_un_expediente_que_ya_no_esta_no_se_puede_contrastar() -> None:
    veredicto = contrastar("importe", creado_en="2026", huella_reportada=None, datos=None)
    assert veredicto is not None and veredicto.estado == "no_contrastable"


def test_el_real_de_antes_de_v156_no_parece_una_correccion() -> None:
    assert huella("importe", _datos(importe=1234567.875)) == huella(
        "importe", _datos(importe=1234567.89)
    )


# ---------------------------------------------------------------------------
# El paso, contra Postgres
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("id_externo", [TED_ID, PSCP_ID])
def test_si_la_fuente_publica_lo_mismo_se_cierra(fuente: _Fuente, id_externo: str) -> None:
    _reportar(id_externo, "importe")

    resumen = paso.resolver_reportes(presupuesto_s=30)

    assert resumen.releidos == 1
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
    ajeno["enllac_publicacio"]["url"] = ajeno["enllac_publicacio"]["url"].replace("1111", "9999")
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
    marca = (
        "INSERT INTO licitaciones_duplicados "
        "(licitacion_id, canonical_id, clave_match, confianza, status) "
        "VALUES (%s, %s, 'x', 1, 'confirmed')"
    )
    _sql(marca, TED_ID, PSCP_ID)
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
    cerrar = paso.cerrar

    def _falla_el_segundo(reporte_id: int, **kw: Any) -> bool:
        if reporte_id == ids[1]:
            raise RuntimeError("la base no contesta")
        return cerrar(reporte_id, **kw)

    ids = [f[0] for f in _sql("SELECT id FROM ml_feedback ORDER BY id")]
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


def test_un_reporte_anterior_a_v210_se_contrasta_con_el_dato_de_hoy(fuente: _Fuente) -> None:
    _reportar(TED_ID, "importe")
    _sql("UPDATE ml_feedback SET reporte_huella = NULL")
    fuente.ted[0]["estimated-value-proc"] = "250000"

    paso.resolver_reportes(presupuesto_s=30)

    assert _estados()[0][0] == "corregido"


def test_quien_reporto_se_entera_y_una_persona_manda_sobre_la_regla(fuente: _Fuente) -> None:
    from db.repositories.organizations import OrganizationRepository
    from db.users import create_user
    from scheduler.jobs.event_dispatch import dispatch_pending
    from services.reportes_dato import cerrar

    user_id = create_user(
        email="reporta@example.test",
        password_hash="test-hash",  # pragma: allowlist secret
    )
    OrganizationRepository().ensure_personal_organization(user_id)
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
