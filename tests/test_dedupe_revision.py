"""La cola de duplicados dudosos se resuelve sola (ADR-026).

Primero la regla (``services.dedupe_revision.decidir``) con los casos que salieron
al medir la cola de producción, con datos inventados; después el SQL contra
Postgres: qué pares toca, qué no pisa y cómo se deshace.
"""

from __future__ import annotations

from typing import Any

import pytest

from db.database import connect, connect_read
from db.repositories import dedupe as repo
from observability.runtime_metrics import dedupe_marked_total
from services.dedupe_revision import decidir, resolver_cola

CLAVE_REPUBLICACION = "organo de prueba|7226|2026-05|mantenimiento del portal"
CLAVE_EXPEDIENTE = "organo de prueba|EXP-1/2026|7226"
NIF_A = "A58818501"
NIF_B = "B65410011"
#: Una fecha de extracción posterior a cualquier decisión: la fila «cambió».
FUTURO = "2999-01-01T00:00:00+00:00"


def _fila(id_externo: str, **cambios: Any) -> Any:
    return {
        "id_externo": id_externo,
        "fuente": id_externo.split(":")[0],
        "titulo": "Mantenimiento del portal",
        "cpv": "72267100",
        "estado": "PUB",
        "importe": None,
        "importe_tipo": None,
        "valor_estimado": None,
        "fecha_publicacion": "2026-05-04",
        "fecha_limite": None,
    } | cambios


def _dos_ted(**cambios: Any) -> tuple[Any, Any]:
    return _fila("ted:1-2026", **cambios), _fila("ted:2-2026", **cambios)


def _pscp(n: int, expediente: str, **cambios: Any) -> Any:
    return _fila(f"pscp:0f1e2d3c-0000-4000-8000-00000000000{n}:{expediente}", **cambios)


def _adj(nif: str, nombre: str = "Empresa", importe: float | None = None) -> Any:
    return {
        "licitacion_id": "x",
        "nif": nif,
        "nombre": nombre,
        "empresa_id": None,
        "importe": importe,
    }


def _republicacion(a: Any, b: Any, **kw: Any) -> tuple[str, str]:
    d = decidir(a, b, clave_match=CLAVE_REPUBLICACION, **kw)
    return d.estado, d.regla


IMPORTE_Y_PLAZO = {"valor_estimado": 5e4, "fecha_limite": "2026-06-01"}
CERRADA = _fila("ted:1-2026", estado="RES", **IMPORTE_Y_PLAZO)
VIVA = _fila("ted:2-2026", fecha_publicacion="2026-05-28", **IMPORTE_Y_PLAZO)
#: Un aviso previo TED: ni importe ni fecha límite con los que comparar.
PREVIO = _fila("ted:1-2026", estado="PRE")
AGREGADA = _fila("placsp_agregadas:org:EXP 9/26", estado="EV", valor_estimado=5e4)


@pytest.mark.parametrize(
    ("a", "b", "esperado"),
    [
        # El falso positivo típico: contratos menores del mismo órgano, mes y precio.
        pytest.param(
            _pscp(1, "C-10-1", importe=900.0, fecha_limite="2026-05-20"),
            _pscp(2, "C-10-2", importe=900.0, fecha_limite="2026-05-20"),
            ("rejected", "expediente_distinto"),
            id="expedientes-hermanos",
        ),
        pytest.param(
            _pscp(1, "C-10", importe=900.0),
            _pscp(2, "C-10", importe=900.4),
            ("confirmed", "expediente+importe"),
            id="mismo-expediente-en-dos-fichas",
        ),
        pytest.param(
            _fila("placsp_agregadas:org:25_07_L1", importe=900.0),
            _fila("placsp_agregadas:org:26_07_L1", importe=900.0),
            ("rejected", "expediente_distinto"),
            id="prefijo-de-ejercicio-en-los-dos-lados",
        ),
        # Con el prefijo solo en un lado, sí: lo antepone la plataforma agregada.
        pytest.param(
            _fila("placsp_agregadas:org:26_07_L1", importe=900.0),
            _fila("placsp:org:07_L1", importe=900.0),
            ("confirmed", "expediente+importe+cpv+fecha_publicacion"),
            id="prefijo-solo-en-la-agregada",
        ),
        # Mismo título, CPV y día de publicación: son la clave, no evidencia nueva.
        pytest.param(*_dos_ted(), ("rejected", "sin_evidencia"), id="ted-sin-nada-en-comun"),
        pytest.param(
            _fila("ted:1-2026", valor_estimado=5e4, fecha_limite="2026-06-01T12:00:00"),
            _fila("ted:2-2026", valor_estimado=5e4, fecha_limite="2026-06-01T23:59:00"),
            ("confirmed", "importe+fecha_limite"),
            id="ted-importe-y-plazo-iguales",
        ),
        pytest.param(
            _fila("ted:1-2026", importe=100.0, importe_tipo="sin_iva", fecha_limite="2026-06-01"),
            _fila("ted:2-2026", importe=900.0, importe_tipo="sin_iva", fecha_limite="2026-06-01"),
            ("rejected", "importe_distinto"),
            id="importes-de-la-misma-base-muy-distintos",
        ),
        pytest.param(
            _fila("ted:1-2026", importe=100.0, importe_tipo="sin_iva"),
            _fila("ted:2-2026", importe=121.0, importe_tipo="con_iva"),
            ("rejected", "sin_evidencia"),
            id="importes-de-bases-distintas",
        ),
        pytest.param(VIVA, CERRADA, ("rejected", "relanzamiento"), id="relanzada-de-desierto"),
        pytest.param(CERRADA, VIVA, ("rejected", "relanzamiento"), id="desierto-y-relanzada"),
        # Collserola: la vista publica el relanzado (v208); esta regla no puede taparlo.
        pytest.param(
            _pscp(
                2,
                "X2026000761.1",
                fecha_publicacion="2026-05-08",
                importe=9e4,
                fecha_limite="2026-12-01",
            ),
            _pscp(1, "X2026000761", estado="ANUL", importe=9e4, fecha_limite="2026-12-01"),
            ("rejected", "expediente_distinto"),
            id="relanzamiento-de-pscp-tras-el-anulado",
        ),
        # Entre dos plataformas, el día y el CPV sí son evidencia.
        pytest.param(
            PREVIO, AGREGADA, ("confirmed", "cpv+fecha_publicacion"), id="plataformas-mismo-dia"
        ),
        pytest.param(
            PREVIO | {"fecha_publicacion": "2026-05-20"},
            AGREGADA,
            ("rejected", "sin_evidencia"),
            id="plataformas-otro-dia",
        ),
        pytest.param(
            _fila("sin-expediente-1", fuente="bulk_202605"),
            _fila("ted:2-2026"),
            ("confirmed", "cpv+fecha_publicacion"),
            id="bulk-y-ted",
        ),
        # Las dos etiquetas de PLACSP son la misma plataforma.
        pytest.param(
            _fila("placsp:org:X"),
            _fila("placsp:org:X", fuente="bulk_202605"),
            ("rejected", "sin_evidencia"),
            id="las-dos-etiquetas-de-placsp",
        ),
    ],
)
def test_la_regla_de_republicacion(a: Any, b: Any, esperado: tuple[str, str]) -> None:
    assert _republicacion(a, b) == esperado


def test_con_el_mismo_expediente_otro_importe_no_contradice() -> None:
    # PSCP publica a veces el importe de un solo lote (7 % de los confirmados).
    a = _fila("pscp:EXP-1/2026", importe=1_000.0, importe_tipo="sin_iva")
    b = _fila(
        "placsp_agregadas:org:EXP-1/2026", importe=9_000.0, importe_tipo="sin_iva", cpv="72260000"
    )
    decision = decidir(a, b, clave_match=CLAVE_EXPEDIENTE)
    assert (decision.estado, decision.regla) == ("confirmed", "titulo+fecha_publicacion")


@pytest.mark.parametrize(
    ("cambios", "esperado"),
    [
        # Órgano y expediente ya son la clave: el CPV y el día no la refuerzan.
        ({}, ("rejected", "sin_evidencia")),
        ({"titulo": "Mantenimiento del portal"}, ("confirmed", "titulo+cpv+fecha_publicacion")),
        ({"valor_estimado": 5e4}, ("confirmed", "importe+cpv+fecha_publicacion")),
        ({"fecha_limite": "2026-06-01"}, ("confirmed", "fecha_limite+cpv+fecha_publicacion")),
    ],
)
def test_el_mismo_expediente_pide_algo_que_identifique_el_contrato(
    cambios: dict[str, Any], esperado: tuple[str, str]
) -> None:
    a = _fila("pscp:EXP-1/2026", valor_estimado=5e4, fecha_limite="2026-06-01")
    b = _fila("placsp_agregadas:org:EXP-1/2026", titulo="Otro objeto") | cambios
    decision = decidir(a, b, clave_match=CLAVE_EXPEDIENTE)
    assert (decision.estado, decision.regla) == esperado


def test_el_adjudicatario_en_comun_tambien_identifica_el_contrato() -> None:
    a = _fila("pscp:EXP-1/2026")
    b = _fila("placsp_agregadas:org:EXP-1/2026", titulo="Otro objeto")
    gana = [_adj(NIF_A)]
    decision = decidir(a, b, clave_match=CLAVE_EXPEDIENTE, adj_duplicada=gana, adj_canonica=gana)
    assert (decision.estado, decision.regla) == (
        "confirmed",
        "adjudicatario+cpv+fecha_publicacion",
    )


@pytest.mark.parametrize("clave", [CLAVE_EXPEDIENTE, CLAVE_REPUBLICACION])
@pytest.mark.parametrize(
    ("a", "b", "estado"),
    [
        # Dentro de PLACSP cada órgano tiene un solo identificador.
        ("placsp:100:EXP-1/2026", "placsp:200:EXP-1/2026", "rejected"),
        # Sin el órgano en la clave (la forma anterior) no hay nada que comparar.
        ("placsp:100:EXP-1/2026", "EXP-1/2026", "confirmed"),
        # Las agregadas identifican al órgano con otro código: no contradice.
        ("placsp:100:EXP-1/2026", "placsp_agregadas:P0000000A:EXP-1/2026", "confirmed"),
    ],
)
def test_el_identificador_del_organo_solo_contradice_dentro_de_placsp(
    a: str, b: str, estado: str, clave: str
) -> None:
    otra = {"fuente": "placsp_agregadas" if "agregadas" in b else "bulk_202605"}
    decision = decidir(
        _fila(a, **IMPORTE_Y_PLAZO), _fila(b, **IMPORTE_Y_PLAZO, **otra), clave_match=clave
    )
    assert decision.estado == estado
    assert estado == "confirmed" or decision.regla == "expediente_distinto"


def test_adjudicatarios_distintos_contradicen_y_enmascarados_no() -> None:
    a, b = _dos_ted(estado="RES", **IMPORTE_Y_PLAZO)
    assert _republicacion(
        a, b, adj_duplicada=[_adj(NIF_A, "Uno")], adj_canonica=[_adj(NIF_B, "Dos")]
    ) == ("rejected", "adjudicatario_distinto")
    assert _republicacion(
        a, b, adj_duplicada=[_adj("***1234**", "Uno")], adj_canonica=[_adj("***9876**", "Dos")]
    ) == ("confirmed", "importe+fecha_limite")


def test_un_adjudicatario_en_comun_no_es_evidencia_entre_lotes_de_un_marco() -> None:
    a, b = _dos_ted(estado="RES", valor_estimado=5e4)
    comun, otro = _adj(NIF_A, "Uno"), _adj(NIF_B, "Dos")
    assert _republicacion(a, b, adj_duplicada=[comun], adj_canonica=[comun, otro]) == (
        "rejected",
        "sin_evidencia",
    )
    assert _republicacion(a, b, adj_duplicada=[comun], adj_canonica=[comun]) == (
        "confirmed",
        "importe+adjudicatario",
    )


def test_no_se_esconde_la_unica_adjudicacion_del_contrato() -> None:
    # PSCP ya adjudicó; la agregada, mismo expediente, sigue en evaluación.
    a = _fila("pscp:EXP-1/2026", estado="ADJ", valor_estimado=5e4)
    b = _fila("placsp_agregadas:org:EXP-1/2026", estado="EV", valor_estimado=5e4)
    gana = [_adj(NIF_A, importe=4e4)]
    sola = decidir(a, b, clave_match=CLAVE_EXPEDIENTE, adj_duplicada=gana)
    assert (sola.estado, sola.regla) == ("pending", "adjudicada_solo_la_duplicada")
    for adj in ({"adj_duplicada": gana, "adj_canonica": gana}, {"adj_canonica": gana}, {}):
        assert decidir(a, b, clave_match=CLAVE_EXPEDIENTE, **adj).estado == "confirmed"


def test_no_se_confirma_detras_de_una_canonica_que_no_se_publica() -> None:
    assert _republicacion(*_dos_ted(**IMPORTE_Y_PLAZO), canonica_sin_sustancia=True) == (
        "rejected",
        "canonica_no_publicable",
    )


# La cola, contra Postgres.


def _sembrar(c: Any, id_externo: str, **columnas: Any) -> None:
    fila = {
        "id_externo": id_externo,
        "titulo": "Mantenimiento del portal corporativo",
        "organo_contratacion": "Organo de prueba",
        "cpv": "72267100",
        "estado": "PUB",
        "fuente": id_externo.split(":")[0],
        "fecha_publicacion": "2026-05-04",
        "fecha_extraccion": "2026-05-05T00:00:00+00:00",
        "importe": 100.0,
        "valor_estimado": 50_000.0,
        "fecha_limite": "2026-06-01",
    } | columnas
    c.execute(
        f"INSERT INTO licitaciones ({', '.join(fila)}) "  # noqa: S608 -- columnas del test
        f"VALUES ({', '.join(['%s'] * len(fila))})",
        list(fila.values()),
    )


def _marcar(
    c: Any,
    duplicada: str,
    canonica: str = "ted:1-2026",
    status: str = "pending",
    *,
    resolved_by: str | None = None,
    resolved_at: str = "2026-06-01T00:00:00+00:00",
) -> None:
    c.execute(
        "INSERT INTO licitaciones_duplicados (licitacion_id, canonical_id, clave_match, "
        "confianza, status, resolved_at, resolved_by) VALUES (%s, %s, %s, 0.8, %s, %s, %s)",
        (
            duplicada,
            canonica,
            CLAVE_REPUBLICACION,
            status,
            resolved_at if resolved_by else None,
            resolved_by,
        ),
    )


def _marca(licitacion_id: str) -> tuple[str, str | None]:
    with connect_read() as c:
        fila = c.execute(
            "SELECT status, resolved_by FROM licitaciones_duplicados WHERE licitacion_id = %s",
            (licitacion_id,),
        ).fetchone()
    return str(fila[0]), fila[1]


def test_la_pasada_vacia_la_cola_y_deja_dicho_por_que(db) -> None:
    with connect() as c:
        _sembrar(c, "ted:1-2026")
        _sembrar(c, "ted:2-2026")
        _sembrar(c, "ted:3-2026", importe=None, valor_estimado=900.0, fecha_limite=None)
        _marcar(c, "ted:2-2026")
        _marcar(c, "ted:3-2026")
    contador = dedupe_marked_total.labels(source_pair="ted|ted", status="confirmed")
    antes = contador._value.get()

    resumen = resolver_cola(presupuesto_s=30)

    # Lo que vigila la alerta de ráfaga: un confirmado nuevo cuenta uno.
    assert contador._value.get() - antes == 1

    assert (resumen.evaluados, resumen.aplicados) == (2, 2)
    assert _marca("ted:2-2026") == ("confirmed", "auto:importe+fecha_limite")
    assert _marca("ted:3-2026") == ("rejected", "auto:importe_distinto")
    assert repo.pendientes_count() == 0
    # Nada cambió: la segunda pasada no vuelve a mirarlos.
    assert resolver_cola(presupuesto_s=30).evaluados == 0


def test_una_decision_automatica_se_revisa_cuando_la_fila_cambia(db) -> None:
    with connect() as c:
        _sembrar(c, "ted:1-2026")
        _sembrar(c, "ted:2-2026", importe=None, valor_estimado=None, fecha_limite=None)
        _marcar(c, "ted:2-2026")
    resolver_cola(presupuesto_s=30)
    assert _marca("ted:2-2026") == ("rejected", "auto:sin_evidencia")

    with connect() as c:
        c.execute(
            "UPDATE licitaciones SET valor_estimado = 50000, fecha_limite = '2026-06-01', "
            "fecha_extraccion = %s WHERE id_externo = 'ted:2-2026'",
            (FUTURO,),
        )
    resolver_cola(presupuesto_s=30)

    assert _marca("ted:2-2026") == ("confirmed", "auto:importe+fecha_limite")


def test_el_rechazo_por_canonica_no_publicable_se_revisa_en_cuanto_se_publica(db) -> None:
    with connect() as c:
        # Fuera del universo del producto, y la otra dentro.
        _sembrar(c, "pscp:1", analysis_universe="pscp_observed")
        _sembrar(c, "ted:2-2026", tecnologia="SAP", analysis_universe="technology_all")
        _marcar(c, "ted:2-2026", "pscp:1")
    resolver_cola(presupuesto_s=30)
    assert _marca("ted:2-2026") == ("rejected", "auto:canonica_no_publicable")
    assert resolver_cola(presupuesto_s=30).evaluados == 0

    # La etiqueta la pone un clasificador, sin tocar ``fecha_extraccion``.
    with connect() as c:
        c.execute("UPDATE licitaciones SET ml_tecnologias = 'SAP' WHERE id_externo = 'pscp:1'")
    assert resolver_cola(presupuesto_s=30).evaluados == 1
    assert _marca("ted:2-2026")[0] == "confirmed"
    assert resolver_cola(presupuesto_s=30).evaluados == 0


def _adjudicar(c: Any, licitacion_id: str) -> None:
    c.execute(
        "INSERT INTO adjudicaciones (licitacion_id, nombre, nif, importe_adjudicado, "
        "fecha_extraccion) VALUES (%s, 'Empresa', %s, 90, '2026-05-05')",
        (licitacion_id, NIF_A),
    )


def test_la_adjudicacion_sigue_contando_hasta_que_la_canonica_la_trae(db) -> None:
    from db.sql_fragments import exclude_duplicados_sql

    with connect() as c:
        _sembrar(c, "ted:1-2026")
        _sembrar(c, "ted:2-2026")
        _adjudicar(c, "ted:2-2026")
        _marcar(c, "ted:2-2026")

    resolver_cola(presupuesto_s=30)

    assert _marca("ted:2-2026") == ("pending", "auto:adjudicada_solo_la_duplicada")
    with connect_read() as c:
        cuentan = c.execute(
            "SELECT a.licitacion_id FROM adjudicaciones a WHERE "  # noqa: S608 -- fragmento fijo
            + exclude_duplicados_sql("a.licitacion_id")
        ).fetchall()
    assert [f[0] for f in cuentan] == ["ted:2-2026"]
    # No espera a una persona ni se vuelve a mirar en cada pasada.
    assert repo.pendientes_count() == 0
    assert resolver_cola(presupuesto_s=30).evaluados == 0

    with connect() as c:
        _adjudicar(c, "ted:1-2026")
        c.execute(
            "UPDATE licitaciones SET fecha_extraccion = %s WHERE id_externo = 'ted:1-2026'",
            (FUTURO,),
        )
    resolver_cola(presupuesto_s=30)

    assert _marca("ted:2-2026")[0] == "confirmed"


def test_la_cola_admite_el_mayor_offset_que_deja_pasar_la_api(db) -> None:
    from api.pagination import MAX_OFFSET

    assert repo.pendientes_de_revision(500, offset=MAX_OFFSET) == []


def test_se_llega_a_cualquier_decision_automatica_no_solo_a_las_primeras(db) -> None:
    with connect() as c:
        _sembrar(c, "ted:0-2026")
        for n in range(1, 7):
            _sembrar(c, f"ted:{n}-2026", titulo="Soporte 100% remoto" if n == 1 else "Otro")
            _marcar(
                c,
                f"ted:{n}-2026",
                "ted:0-2026",
                "rejected" if n % 2 else "confirmed",
                resolved_at=f"2026-06-0{n}T00:00:00+00:00",
                resolved_by="auto:x",
            )

    def ids(**kw: Any) -> str:
        return "".join(str(f["licitacion_id"])[4] for f in repo.pendientes_de_revision(2, **kw))

    # Lo último decidido delante, sea lo que sea: una rechazada no espera a las confirmadas.
    assert [ids(), ids(offset=2), ids(offset=4), ids(offset=6)] == ["65", "43", "21", ""]
    assert (repo.revisables_count(), ids(estado="rejected")) == (6, "53")
    assert repo.revisables_count(estado="rejected") == 3
    assert [ids(buscar=b) for b in ("ted:4-2026", "100% rem", "%")] == ["4", "1", "1"]
    assert repo.revisables_count(buscar="TED:0-") == 6


def test_lo_que_decidio_una_persona_no_se_toca_y_lo_automatico_se_puede_corregir(db) -> None:
    with connect() as c:
        for n in (1, 2, 3):
            _sembrar(c, f"ted:{n}-2026", fecha_extraccion=FUTURO)
        _marcar(c, "ted:2-2026", status="rejected", resolved_by="7")
        _marcar(c, "ted:3-2026")
    resolver_cola(presupuesto_s=0.5)

    assert _marca("ted:2-2026") == ("rejected", "7")
    assert _marca("ted:3-2026")[0] == "confirmed"
    # La consola la enseña con su regla, y una persona la cambia.
    (visible,) = repo.pendientes_de_revision()
    assert visible["licitacion_id"] == "ted:3-2026"
    assert visible["resolved_by"] == "auto:importe+fecha_limite"
    assert repo.resolver_pendiente("ted:3-2026", accept=False, resolved_by="7")
    resolver_cola(presupuesto_s=0.5)
    assert _marca("ted:3-2026") == ("rejected", "7")
    assert not repo.resolver_pendiente("ted:3-2026", accept=True, resolved_by="8")


def test_una_referencia_explicita_gana_al_rechazo_de_la_regla(db) -> None:
    url = "https://contrataciondelestado.es/wps/poc?uri=deeplink:detalle_licitacion&idEvl=abc"
    with connect() as c:
        _sembrar(c, "placsp:org:EXP-1")
        _sembrar(c, "ted:1-2026")
        _sembrar(c, "ted:2-2026", url=url)
        _marcar(c, "ted:2-2026", status="rejected", resolved_by="auto:sin_evidencia")

    assert [f["id_externo"] for f in repo.ted_sin_pareja_con_id_evl()] == ["ted:2-2026"]
    repo.marcar_duplicados_por_referencia(
        [("ted:2-2026", "placsp:org:EXP-1", "idevl:abc", 1.0, "confirmed")]
    )

    assert _marca("ted:2-2026") == ("confirmed", None)


def test_la_confirmacion_automatica_se_retira_si_tapa_a_una_licitacion(db) -> None:
    with connect() as c:
        _sembrar(c, "ted:1-2026", estado="PRE")
        _sembrar(c, "ted:2-2026", estado="PUB")
        _marcar(c, "ted:2-2026", status="confirmed", resolved_by="auto:importe+fecha_limite")

    assert repo.retirar_marcas_que_tapan_una_licitacion() == 1
    with connect_read() as c:
        assert c.execute("SELECT count(*) FROM licitaciones_duplicados").fetchone()[0] == 0


def test_sin_presupuesto_no_decide_nada(db) -> None:
    with connect() as c:
        _sembrar(c, "ted:1-2026")
        _sembrar(c, "ted:2-2026")
        _marcar(c, "ted:2-2026")

    resumen = resolver_cola(presupuesto_s=-1)

    assert resumen.agotado_por_tiempo
    assert _marca("ted:2-2026") == ("pending", None)
