"""La cola de duplicados dudosos se resuelve sola (ADR-026).

Primero la regla (``services.dedupe_revision.decidir``) con los casos que salieron
al medir la cola de producción, con datos inventados; después el SQL contra
Postgres: qué pares toca, qué no pisa y cómo se deshace.
"""

from __future__ import annotations

from typing import Any

import pytest

from services.dedupe_revision import decidir, resolver_cola

CLAVE_REPUBLICACION = "organo de prueba|7226|2026-05|mantenimiento del portal"
CLAVE_EXPEDIENTE = "organo de prueba|EXP-1/2026|7226"
NIF_A = "A58818501"
NIF_B = "B65410011"


def _fila(id_externo: str, fuente: str, **cambios: Any) -> Any:
    return {
        "id_externo": id_externo,
        "fuente": fuente,
        "titulo": "Mantenimiento del portal",
        "cpv": "72267100",
        "estado": "PUB",
        "importe": None,
        "importe_tipo": None,
        "valor_estimado": None,
        "fecha_publicacion": "2026-05-04",
        "fecha_limite": None,
    } | cambios


def _adj(nif: str | None, nombre: str = "Empresa", importe: float | None = None) -> Any:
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


# ---------------------------------------------------------------------------
# La regla
# ---------------------------------------------------------------------------


def test_dos_expedientes_hermanos_no_se_fusionan_aunque_todo_lo_demas_coincida() -> None:
    # El falso positivo típico: contratos menores del mismo órgano, mes y precio.
    uuid = "0f1e2d3c-0000-4000-8000-00000000000{}"
    a = _fila(f"pscp:{uuid.format(1)}:C-10-1", "pscp", importe=900.0, fecha_limite="2026-05-20")
    b = _fila(f"pscp:{uuid.format(2)}:C-10-2", "pscp", importe=900.0, fecha_limite="2026-05-20")
    assert _republicacion(a, b) == ("rejected", "expediente_distinto")


def test_el_mismo_expediente_en_dos_fichas_con_el_mismo_importe_se_confirma() -> None:
    uuid = "0f1e2d3c-0000-4000-8000-00000000000{}"
    a = _fila(f"pscp:{uuid.format(1)}:C-10", "pscp", importe=900.0)
    b = _fila(f"pscp:{uuid.format(2)}:C-10", "pscp", importe=900.4)
    assert _republicacion(a, b) == ("confirmed", "expediente+importe")


def test_un_prefijo_de_ejercicio_no_es_el_codigo_de_entidad() -> None:
    a = _fila("placsp_agregadas:org:25_07_L1", "placsp_agregadas", importe=900.0)
    b = _fila("placsp_agregadas:org:26_07_L1", "placsp_agregadas", importe=900.0)
    assert _republicacion(a, b) == ("rejected", "expediente_distinto")
    # Con el prefijo solo en un lado, sí: lo antepone la plataforma agregada.
    c = _fila("placsp:org:07_L1", "placsp", importe=900.0)
    assert _republicacion(b, c) == ("confirmed", "expediente+importe+cpv+fecha_publicacion")


def test_con_el_mismo_expediente_otro_importe_no_contradice() -> None:
    # PSCP publica a veces el importe de un solo lote (7 % de los confirmados).
    a = _fila("pscp:EXP-1/2026", "pscp", importe=1_000.0, importe_tipo="sin_iva")
    b = _fila(
        "placsp_agregadas:org:EXP-1/2026",
        "placsp_agregadas",
        importe=9_000.0,
        importe_tipo="sin_iva",
        cpv="72260000",
    )
    decision = decidir(a, b, clave_match=CLAVE_EXPEDIENTE)
    assert (decision.estado, decision.regla) == ("confirmed", "titulo+fecha_publicacion")


def test_dos_anuncios_ted_sin_nada_en_comun_se_separan() -> None:
    a, b = _fila("ted:1-2026", "ted"), _fila("ted:2-2026", "ted")
    # Mismo título, CPV y día de publicación: son la clave, no evidencia nueva.
    assert _republicacion(a, b) == ("rejected", "sin_evidencia")


def test_dos_anuncios_ted_con_importe_y_plazo_iguales_se_confirman() -> None:
    a = _fila("ted:1-2026", "ted", valor_estimado=50_000.0, fecha_limite="2026-06-01T12:00:00")
    b = _fila("ted:2-2026", "ted", valor_estimado=50_000.0, fecha_limite="2026-06-01T23:59:00")
    assert _republicacion(a, b) == ("confirmed", "importe+fecha_limite")


def test_importes_de_la_misma_base_muy_distintos_contradicen() -> None:
    a = _fila("ted:1-2026", "ted", importe=100.0, importe_tipo="sin_iva", fecha_limite="2026-06-01")
    b = _fila("ted:2-2026", "ted", importe=900.0, importe_tipo="sin_iva", fecha_limite="2026-06-01")
    assert _republicacion(a, b) == ("rejected", "importe_distinto")


def test_importes_de_bases_distintas_no_dicen_nada() -> None:
    a = _fila("ted:1-2026", "ted", importe=100.0, importe_tipo="sin_iva")
    b = _fila("ted:2-2026", "ted", importe=121.0, importe_tipo="con_iva")
    assert _republicacion(a, b) == ("rejected", "sin_evidencia")


def test_adjudicatarios_distintos_contradicen_y_enmascarados_no() -> None:
    a = _fila("ted:1-2026", "ted", estado="RES", valor_estimado=5e4, fecha_limite="2026-06-01")
    b = _fila("ted:2-2026", "ted", estado="RES", valor_estimado=5e4, fecha_limite="2026-06-01")
    assert _republicacion(
        a, b, adj_duplicada=[_adj(NIF_A, "Uno")], adj_canonica=[_adj(NIF_B, "Dos")]
    ) == ("rejected", "adjudicatario_distinto")
    assert _republicacion(
        a, b, adj_duplicada=[_adj("***1234**", "Uno")], adj_canonica=[_adj("***9876**", "Dos")]
    ) == ("confirmed", "importe+fecha_limite")


def test_un_adjudicatario_en_comun_no_es_evidencia_entre_lotes_de_un_marco() -> None:
    a = _fila("ted:1-2026", "ted", estado="RES", valor_estimado=5e4)
    b = _fila("ted:2-2026", "ted", estado="RES", valor_estimado=5e4)
    comun, otro = _adj(NIF_A, "Uno"), _adj(NIF_B, "Dos")
    assert _republicacion(a, b, adj_duplicada=[comun], adj_canonica=[comun, otro]) == (
        "rejected",
        "sin_evidencia",
    )
    assert _republicacion(a, b, adj_duplicada=[comun], adj_canonica=[comun]) == (
        "confirmed",
        "importe+adjudicatario",
    )


def test_el_relanzamiento_de_un_desierto_se_separa() -> None:
    cerrada = _fila(
        "ted:1-2026", "ted", estado="RES", valor_estimado=5e4, fecha_limite="2026-06-01"
    )
    viva = _fila(
        "ted:2-2026",
        "ted",
        valor_estimado=5e4,
        fecha_limite="2026-06-01",
        fecha_publicacion="2026-05-28",
    )
    assert _republicacion(viva, cerrada) == ("rejected", "relanzamiento")
    assert _republicacion(cerrada, viva) == ("rejected", "relanzamiento")


def test_el_relanzamiento_de_pscp_no_se_esconde_detras_del_anulado() -> None:
    """Collserola: la vista publica el relanzado (v208); esta regla no puede taparlo."""
    uuid = "0f1e2d3c-0000-4000-8000-00000000000{}"
    igual = {"importe": 9e4, "fecha_limite": "2026-12-01"}
    anulado = _fila(f"pscp:{uuid.format(1)}:X2026000761", "pscp", estado="ANUL", **igual)
    relanzado = _fila(
        f"pscp:{uuid.format(2)}:X2026000761.1", "pscp", fecha_publicacion="2026-05-08", **igual
    )
    assert _republicacion(relanzado, anulado) == ("rejected", "expediente_distinto")


def test_no_se_esconde_la_unica_adjudicacion_del_contrato() -> None:
    # PSCP ya adjudicó; la agregada, mismo expediente, sigue en evaluación.
    a = _fila("pscp:EXP-1/2026", "pscp", estado="ADJ", valor_estimado=5e4)
    b = _fila(
        "placsp_agregadas:org:EXP-1/2026", "placsp_agregadas", estado="EV", valor_estimado=5e4
    )
    gana = [_adj(NIF_A, importe=4e4)]
    sola = decidir(a, b, clave_match=CLAVE_EXPEDIENTE, adj_duplicada=gana)
    assert (sola.estado, sola.regla) == ("pending", "adjudicada_solo_la_duplicada")
    for adj in ({"adj_duplicada": gana, "adj_canonica": gana}, {"adj_canonica": gana}, {}):
        assert decidir(a, b, clave_match=CLAVE_EXPEDIENTE, **adj).estado == "confirmed"


def test_entre_dos_plataformas_el_dia_y_el_cpv_si_son_evidencia() -> None:
    # Un aviso previo TED: ni importe ni fecha límite con los que comparar.
    previo = _fila("ted:1-2026", "ted", estado="PRE")
    agregada = _fila(
        "placsp_agregadas:org:EXP 9/26", "placsp_agregadas", estado="EV", valor_estimado=5e4
    )
    assert _republicacion(previo, agregada) == ("confirmed", "cpv+fecha_publicacion")
    assert _republicacion(previo | {"fecha_publicacion": "2026-05-20"}, agregada) == (
        "rejected",
        "sin_evidencia",
    )
    # Las dos etiquetas de PLACSP son la misma plataforma.
    bulk = _fila("sin-expediente-1", "bulk_202605")
    assert _republicacion(bulk, _fila("ted:2-2026", "ted"))[0] == "confirmed"
    mismas = _fila("placsp:org:X", "placsp"), _fila("placsp:org:X", "bulk_202605")
    assert _republicacion(*mismas) == ("rejected", "sin_evidencia")


def test_no_se_confirma_detras_de_una_canonica_que_no_se_publica() -> None:
    a = _fila("ted:1-2026", "ted", valor_estimado=5e4, fecha_limite="2026-06-01")
    b = _fila("ted:2-2026", "ted", valor_estimado=5e4, fecha_limite="2026-06-01")
    assert _republicacion(a, b, canonica_sin_sustancia=True) == (
        "rejected",
        "canonica_no_publicable",
    )


# ---------------------------------------------------------------------------
# La cola, contra Postgres
# ---------------------------------------------------------------------------


@pytest.fixture()
def db(tmp_db):
    db_mod, _ = tmp_db
    return db_mod


def _sembrar(c: Any, id_externo: str, fuente: str = "ted", **columnas: Any) -> None:
    fila = {
        "id_externo": id_externo,
        "titulo": "Mantenimiento del portal corporativo",
        "organo_contratacion": "Organo de prueba",
        "cpv": "72267100",
        "estado": "PUB",
        "fuente": fuente,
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


def _marcar(c: Any, duplicada: str, canonica: str, status: str = "pending", **extra: Any) -> None:
    c.execute(
        "INSERT INTO licitaciones_duplicados (licitacion_id, canonical_id, clave_match, "
        "confianza, status, resolved_at, resolved_by) VALUES (%s, %s, %s, 0.8, %s, %s, %s)",
        (
            duplicada,
            canonica,
            CLAVE_REPUBLICACION,
            status,
            extra.get("resolved_at"),
            extra.get("resolved_by"),
        ),
    )


def _marca(licitacion_id: str) -> tuple[str, str | None]:
    from db.database import connect_read

    with connect_read() as c:
        fila = c.execute(
            "SELECT status, resolved_by FROM licitaciones_duplicados WHERE licitacion_id = %s",
            (licitacion_id,),
        ).fetchone()
    return str(fila[0]), fila[1]


def test_la_pasada_vacia_la_cola_y_deja_dicho_por_que(db) -> None:
    from db.database import connect
    from db.repositories import dedupe as repo

    with connect() as c:
        _sembrar(c, "ted:1-2026")
        _sembrar(c, "ted:2-2026")
        _sembrar(c, "ted:3-2026", importe=None, valor_estimado=900.0, fecha_limite=None)
        _marcar(c, "ted:2-2026", "ted:1-2026")
        _marcar(c, "ted:3-2026", "ted:1-2026")

    resumen = resolver_cola(presupuesto_s=30)

    assert (resumen.evaluados, resumen.aplicados) == (2, 2)
    assert _marca("ted:2-2026") == ("confirmed", "auto:importe+fecha_limite")
    assert _marca("ted:3-2026") == ("rejected", "auto:importe_distinto")
    assert repo.pendientes_count() == 0
    # Nada cambió: la segunda pasada no vuelve a mirarlos.
    assert resolver_cola(presupuesto_s=30).evaluados == 0


def test_una_decision_automatica_se_revisa_cuando_la_fila_cambia(db) -> None:
    from db.database import connect

    with connect() as c:
        _sembrar(c, "ted:1-2026")
        _sembrar(c, "ted:2-2026", importe=None, valor_estimado=None, fecha_limite=None)
        _marcar(c, "ted:2-2026", "ted:1-2026")
    resolver_cola(presupuesto_s=30)
    assert _marca("ted:2-2026") == ("rejected", "auto:sin_evidencia")

    with connect() as c:
        c.execute(
            "UPDATE licitaciones SET valor_estimado = 50000, fecha_limite = '2026-06-01', "
            "fecha_extraccion = '2999-01-01T00:00:00+00:00' WHERE id_externo = 'ted:2-2026'"
        )
    resolver_cola(presupuesto_s=30)

    assert _marca("ted:2-2026") == ("confirmed", "auto:importe+fecha_limite")


def _adjudicar(c: Any, licitacion_id: str) -> None:
    c.execute(
        "INSERT INTO adjudicaciones (licitacion_id, nombre, nif, importe_adjudicado, "
        "fecha_extraccion) VALUES (%s, 'Empresa', %s, 90, '2026-05-05')",
        (licitacion_id, NIF_A),
    )


def test_la_adjudicacion_sigue_contando_hasta_que_la_canonica_la_trae(db) -> None:
    from db.database import connect, connect_read
    from db.repositories import dedupe as repo
    from db.sql_fragments import exclude_duplicados_sql

    with connect() as c:
        _sembrar(c, "ted:1-2026")
        _sembrar(c, "ted:2-2026")
        _adjudicar(c, "ted:2-2026")
        _marcar(c, "ted:2-2026", "ted:1-2026")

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
            "UPDATE licitaciones SET fecha_extraccion = '2999-01-01T00:00:00+00:00' "
            "WHERE id_externo = 'ted:1-2026'"
        )
    resolver_cola(presupuesto_s=30)

    assert _marca("ted:2-2026")[0] == "confirmed"


def test_la_cola_admite_el_mayor_offset_que_deja_pasar_la_api(db) -> None:
    from api.pagination import MAX_OFFSET
    from db.repositories.dedupe import pendientes_de_revision

    assert pendientes_de_revision(500, offset=MAX_OFFSET) == []


def test_se_llega_a_cualquier_decision_automatica_no_solo_a_las_primeras(db) -> None:
    from db.database import connect
    from db.repositories.dedupe import pendientes_de_revision, revisables_count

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

    def ids(**kw: Any) -> list[str]:
        return [str(f["licitacion_id"])[4] for f in pendientes_de_revision(2, **kw)]

    # Lo último decidido delante, sea lo que sea: una rechazada no espera a las confirmadas.
    assert [ids(), ids(offset=2), ids(offset=4), ids(offset=6)] == [
        ["6", "5"],
        ["4", "3"],
        ["2", "1"],
        [],
    ]
    assert (revisables_count(), ids(estado="rejected")) == (6, ["5", "3"])
    assert revisables_count(estado="rejected") == 3
    assert (ids(buscar="ted:4-2026"), ids(buscar="100% rem"), ids(buscar="%")) == (
        ["4"],
        ["1"],
        ["1"],
    )
    assert revisables_count(buscar="TED:0-") == 6


def test_lo_que_decidio_una_persona_no_se_toca_y_lo_automatico_se_puede_corregir(db) -> None:
    from db.database import connect
    from db.repositories.dedupe import pendientes_de_revision, resolver_pendiente

    with connect() as c:
        for n in (1, 2, 3):
            _sembrar(c, f"ted:{n}-2026", fecha_extraccion="2999-01-01T00:00:00+00:00")
        _marcar(
            c,
            "ted:2-2026",
            "ted:1-2026",
            "rejected",
            resolved_at="2026-06-01T00:00:00+00:00",
            resolved_by="7",
        )
        _marcar(c, "ted:3-2026", "ted:1-2026")
    resolver_cola(presupuesto_s=0.5)

    assert _marca("ted:2-2026") == ("rejected", "7")
    assert _marca("ted:3-2026")[0] == "confirmed"
    # La consola la enseña con su regla, y una persona la cambia.
    (visible,) = pendientes_de_revision()
    assert visible["licitacion_id"] == "ted:3-2026"
    assert visible["resolved_by"] == "auto:importe+fecha_limite"
    assert resolver_pendiente("ted:3-2026", accept=False, resolved_by="7")
    resolver_cola(presupuesto_s=0.5)
    assert _marca("ted:3-2026") == ("rejected", "7")
    assert not resolver_pendiente("ted:3-2026", accept=True, resolved_by="8")


def test_una_referencia_explicita_gana_al_rechazo_de_la_regla(db) -> None:
    from db.database import connect
    from db.repositories.dedupe import marcar_duplicados_por_referencia, ted_sin_pareja_con_id_evl

    url = "https://contrataciondelestado.es/wps/poc?uri=deeplink:detalle_licitacion&idEvl=abc"
    with connect() as c:
        _sembrar(c, "placsp:org:EXP-1", "placsp")
        _sembrar(c, "ted:1-2026")
        _sembrar(c, "ted:2-2026", url=url)
        _marcar(
            c,
            "ted:2-2026",
            "ted:1-2026",
            "rejected",
            resolved_at="2026-06-01T00:00:00+00:00",
            resolved_by="auto:sin_evidencia",
        )

    assert [f["id_externo"] for f in ted_sin_pareja_con_id_evl()] == ["ted:2-2026"]
    marcar_duplicados_por_referencia(
        [("ted:2-2026", "placsp:org:EXP-1", "idevl:abc", 1.0, "confirmed")]
    )

    assert _marca("ted:2-2026") == ("confirmed", None)


def test_la_confirmacion_automatica_se_retira_si_tapa_a_una_licitacion(db) -> None:
    from db.database import connect, connect_read
    from db.repositories.dedupe import retirar_marcas_que_tapan_una_licitacion

    with connect() as c:
        _sembrar(c, "ted:1-2026", estado="PRE")
        _sembrar(c, "ted:2-2026", estado="PUB")
        _marcar(
            c,
            "ted:2-2026",
            "ted:1-2026",
            "confirmed",
            resolved_at="2026-06-01T00:00:00+00:00",
            resolved_by="auto:importe+fecha_limite",
        )

    assert retirar_marcas_que_tapan_una_licitacion() == 1
    with connect_read() as c:
        assert c.execute("SELECT count(*) FROM licitaciones_duplicados").fetchone()[0] == 0


def test_sin_presupuesto_no_decide_nada(db) -> None:
    from db.database import connect

    with connect() as c:
        _sembrar(c, "ted:1-2026")
        _sembrar(c, "ted:2-2026")
        _marcar(c, "ted:2-2026", "ted:1-2026")

    resumen = resolver_cola(presupuesto_s=-1)

    assert resumen.agotado_por_tiempo
    assert _marca("ted:2-2026") == ("pending", None)
