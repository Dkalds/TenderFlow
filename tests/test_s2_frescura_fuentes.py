"""Frescura por fuente de ingesta (S2.3).

Hoy un conector puede llevar semanas muerto y el job sale verde: seis de los
siete corren con ``continue-on-error: true`` y el healthcheck solo miraba el
último ``extraction_run`` global, que el carril PLACSP mantiene fresco aunque
las demás fuentes estén paradas.

Sin BD: se inyecta el repositorio de salud.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import Any
from unittest.mock import patch

from scheduler.healthcheck import comprobar_frescura_fuentes
from scraper.connectors import REGISTERED_SOURCES, REGISTERED_SOURCES_BY_ID

AHORA = datetime(2026, 9, 3, 12, 0, tzinfo=UTC)


class _RepoFalso:
    """Repositorio de salud inyectable: solo necesita ``list_health``."""

    def __init__(self, filas: list[dict[str, Any]]) -> None:
        self._filas = filas

    def list_health(self) -> list[dict[str, Any]]:
        return self._filas


def _fila(
    source: str,
    *,
    horas: float | None,
    status: str = "success",
    cursor: str | None = None,
) -> dict[str, Any]:
    ultimo = None if horas is None else (AHORA - timedelta(hours=horas)).isoformat()
    return {
        "source": source,
        "status": status,
        "last_success_at": ultimo,
        "last_seen_updated": cursor,
    }


def _cursor_hace(horas: float) -> str:
    return (AHORA - timedelta(hours=horas)).isoformat()


def _con(fila: dict[str, Any]) -> list[dict[str, Any]]:
    """Todas frescas salvo ``fila``, que sustituye a la de su fuente."""
    return [*(f for f in _todas_frescas() if f["source"] != fila["source"]), fila]


def _todas_frescas() -> list[dict[str, Any]]:
    return [_fila(s.source_id, horas=1, cursor=_cursor_hace(1)) for s in REGISTERED_SOURCES]


# ---------------------------------------------------------------------------
# El inventario
# ---------------------------------------------------------------------------


def test_el_inventario_cubre_las_fuentes_vivas() -> None:
    assert set(REGISTERED_SOURCES_BY_ID) == {
        "placsp",
        "ted",
        "galicia_rss",
        "euskadi_rss",
        "pscp",
        "tacrc",
        "placsp_watched_company_awards",
        "placsp_agregadas",
        "placsp_menores",
        "placsp_consultas",
    }


def test_placsp_tiene_el_umbral_del_carril_diario() -> None:
    """36 h = nueve ciclos de 4 h, el mismo número que ``--freshness-hours``."""
    assert REGISTERED_SOURCES_BY_ID["placsp"].max_lag_hours == 36


def test_las_fuentes_de_descubrimiento_tienen_umbral_semanal() -> None:
    for source_id in ("ted", "galicia_rss", "euskadi_rss", "tacrc"):
        assert REGISTERED_SOURCES_BY_ID[source_id].max_lag_hours == 168


def test_toda_fuente_declara_por_que_tiene_ese_umbral() -> None:
    """Un umbral sin motivo escrito se relaja hasta que deja de alertar."""
    for fuente in REGISTERED_SOURCES:
        assert fuente.motivo.strip()
        assert fuente.max_lag_hours > 0
        assert fuente.modulo.startswith("scraper.connectors.")


def test_las_fuentes_gateadas_por_variable_de_entorno_son_opcionales() -> None:
    assert REGISTERED_SOURCES_BY_ID["pscp"].opcional
    assert REGISTERED_SOURCES_BY_ID["tacrc"].opcional
    assert REGISTERED_SOURCES_BY_ID["placsp_agregadas"].opcional
    assert REGISTERED_SOURCES_BY_ID["placsp_menores"].opcional
    assert REGISTERED_SOURCES_BY_ID["placsp_consultas"].opcional
    assert not REGISTERED_SOURCES_BY_ID["placsp"].opcional


def test_solo_se_vigila_el_dato_donde_el_cursor_es_una_marca_de_tiempo() -> None:
    """PLACSP (``<updated>`` del ATOM) y TED (``publication-date``) sí.

    El resto guarda posiciones de paginación o de recuperación —PSCP recorre un
    dataset de ~1,86 M filas en orden ascendente— y su cursor puede ir atrasado
    sin que la fuente esté parada: vigilarlo sería una alarma permanente.
    """
    umbrales = {s.source_id: s.max_antiguedad_dato_hours for s in REGISTERED_SOURCES}

    assert umbrales == {
        "placsp": 48,
        "ted": 168,
        "galicia_rss": None,
        "euskadi_rss": None,
        "pscp": None,
        "tacrc": None,
        # El mismo feed y el mismo cursor que "placsp", con un step de 5 min: si
        # no le da para llegar al cursor termina en `success` y solo esto lo dice.
        "placsp_watched_company_awards": 48,
        # Las sindicaciones secundarias son el mismo ATOM que PLACSP: su
        # cursor es el `<updated>` más reciente del feed, una marca de tiempo.
        "placsp_agregadas": 48,
        "placsp_menores": 168,
        "placsp_consultas": 168,
    }


# ---------------------------------------------------------------------------
# El chequeo
# ---------------------------------------------------------------------------


def test_todas_frescas_no_reporta_nada() -> None:
    resultado = comprobar_frescura_fuentes(_RepoFalso(_todas_frescas()), ahora=AHORA)

    assert resultado["atrasadas"] == []
    assert resultado["sin_registro"] == []
    assert resultado["apagadas"] == []
    assert resultado["sin_datos_nuevos"] == []
    assert resultado["fuentes"]["placsp"]["estado"] == "fresca"


# ---------------------------------------------------------------------------
# Antigüedad del dato: la fuente publica, además de que el conector corra
# ---------------------------------------------------------------------------


def test_un_feed_congelado_con_runs_exitosos_no_es_una_fuente_fresca() -> None:
    """El caso real del 2026-09-08 → 09-24.

    El run de PLACSP terminaba bien cada 4 h (``lag_hours`` 0,4) mientras el
    feed ATOM seguía sirviendo como más reciente una entrada del día 8: el
    cursor no se movió en 16 días y el informe decía «fresca».
    """
    congelado = _fila("placsp", horas=0.4, cursor=_cursor_hace(16 * 24))

    resultado = comprobar_frescura_fuentes(_RepoFalso(_con(congelado)), ahora=AHORA)

    assert resultado["sin_datos_nuevos"] == ["placsp"]
    assert resultado["atrasadas"] == []
    entrada = resultado["fuentes"]["placsp"]
    assert entrada["estado"] == "sin_datos_nuevos"
    assert entrada["lag_hours"] == 0.4
    assert entrada["antiguedad_dato_hours"] == 384.0
    assert entrada["max_antiguedad_dato_hours"] == 48


def test_un_cursor_al_dia_deja_la_fuente_fresca() -> None:
    al_dia = _fila("placsp", horas=0.4, cursor=_cursor_hace(2))

    resultado = comprobar_frescura_fuentes(_RepoFalso(_con(al_dia)), ahora=AHORA)

    assert resultado["sin_datos_nuevos"] == []
    assert resultado["fuentes"]["placsp"]["estado"] == "fresca"
    assert resultado["fuentes"]["placsp"]["antiguedad_dato_hours"] == 2.0


def test_el_cursor_con_desfase_horario_se_compara_en_utc() -> None:
    """El ``<updated>`` del ATOM llega en hora peninsular (``+02:00``)."""
    peninsular = _fila("placsp", horas=0.4, cursor="2026-09-03T13:00:00.000+02:00")

    resultado = comprobar_frescura_fuentes(_RepoFalso(_con(peninsular)), ahora=AHORA)

    assert resultado["fuentes"]["placsp"]["antiguedad_dato_hours"] == 1.0


def test_el_cursor_de_ted_es_una_fecha_sin_hora() -> None:
    """Se mide desde la medianoche UTC de esa fecha: 4,5 días son 108 h < 168 h.

    Unos días sin DOUE —un puente, festivos europeos— no son una fuente parada.
    """
    fin_de_semana = _fila("ted", horas=1, cursor="2026-08-30")

    resultado = comprobar_frescura_fuentes(_RepoFalso(_con(fin_de_semana)), ahora=AHORA)

    assert resultado["fuentes"]["ted"]["estado"] == "fresca"
    assert resultado["fuentes"]["ted"]["antiguedad_dato_hours"] == 108.0


def test_sin_umbral_de_dato_el_cursor_no_se_mira() -> None:
    """PSCP recupera un backlog en orden ascendente: su cursor va atrasado a propósito."""
    recuperando = _fila("pscp", horas=1, cursor=_cursor_hace(90 * 24))

    resultado = comprobar_frescura_fuentes(_RepoFalso(_con(recuperando)), ahora=AHORA)

    assert resultado["sin_datos_nuevos"] == []
    assert resultado["fuentes"]["pscp"]["estado"] == "fresca"
    assert "antiguedad_dato_hours" not in resultado["fuentes"]["pscp"]


def test_un_run_atrasado_tapa_la_lectura_del_dato() -> None:
    """Si el conector ni siquiera termina, eso es lo primero que hay que ver."""
    muerta = _fila("placsp", horas=40, cursor=_cursor_hace(16 * 24))

    resultado = comprobar_frescura_fuentes(_RepoFalso(_con(muerta)), ahora=AHORA)

    assert resultado["atrasadas"] == ["placsp"]
    assert resultado["sin_datos_nuevos"] == []


def test_runs_exitosos_sin_cursor_jamas_no_son_una_fuente_fresca() -> None:
    """Una fuente que termina bien y nunca ha visto un aviso no produce nada.

    El caso de ``euskadi_rss`` hasta el 2026-12-01: cada pasada terminaba en
    ``success`` con ``fetched=0`` porque el conector no sabía leer los enlaces
    de su feed, no dejaba cursor y figuraba «fresca». Vale también sin
    ``max_antiguedad_dato_hours``: el cursor de un RSS avanza con cada aviso
    leído, pase o no el filtro tecnológico, así que una fuente de descubrimiento
    que solo descarta sigue fresca.
    """
    nunca = _fila("euskadi_rss", horas=1, cursor=None)

    resultado = comprobar_frescura_fuentes(_RepoFalso(_con(nunca)), ahora=AHORA)

    assert resultado["sin_datos_nuevos"] == ["euskadi_rss"]
    entrada = resultado["fuentes"]["euskadi_rss"]
    assert entrada["estado"] == "sin_datos_nuevos"
    assert entrada["antiguedad_dato_hours"] is None


def test_una_fuente_de_descubrimiento_con_cursor_viejo_sigue_fresca() -> None:
    """Galicia no declara umbral de dato: su cursor no se envejece, solo se exige que exista."""
    sin_novedades = _fila("galicia_rss", horas=1, cursor=_cursor_hace(30 * 24))

    resultado = comprobar_frescura_fuentes(_RepoFalso(_con(sin_novedades)), ahora=AHORA)

    assert resultado["sin_datos_nuevos"] == []
    assert resultado["fuentes"]["galicia_rss"]["estado"] == "fresca"


def test_un_cursor_ilegible_cuenta_como_parado() -> None:
    """Mismo criterio que ``last_success_at``: no poder leerlo no es un verde."""
    ilegible = _fila("placsp", horas=0.4, cursor="ayer por la tarde")

    resultado = comprobar_frescura_fuentes(_RepoFalso(_con(ilegible)), ahora=AHORA)

    assert resultado["sin_datos_nuevos"] == ["placsp"]
    assert resultado["fuentes"]["placsp"]["antiguedad_dato_hours"] is None


def test_la_foto_del_ultimo_run_sirve_si_falta_el_cursor_vivo() -> None:
    """``cursor_value`` es lo que dejó el run al terminar; ``last_seen_updated``,
    el cursor de ``ingestion_cursors``. Sin el segundo, el primero basta."""
    solo_foto = _fila("placsp", horas=0.4)
    solo_foto["cursor_value"] = _cursor_hace(72)

    resultado = comprobar_frescura_fuentes(_RepoFalso(_con(solo_foto)), ahora=AHORA)

    assert resultado["sin_datos_nuevos"] == ["placsp"]


def test_una_fuente_pasada_de_su_umbral_sale_atrasada() -> None:
    filas = _todas_frescas()
    filas[0] = _fila("placsp", horas=40)  # umbral 36

    resultado = comprobar_frescura_fuentes(_RepoFalso(filas), ahora=AHORA)

    assert resultado["atrasadas"] == ["placsp"]
    assert resultado["fuentes"]["placsp"]["lag_hours"] == 40.0


def test_cada_fuente_se_mide_contra_su_propio_umbral() -> None:
    """40 h atrasan a PLACSP y no a Galicia: el punto del inventario."""
    filas = [
        _fila("placsp", horas=40),
        _fila("galicia_rss", horas=40, cursor=_cursor_hace(40)),
        *[
            _fila(s.source_id, horas=1, cursor=_cursor_hace(1))
            for s in REGISTERED_SOURCES
            if s.source_id not in ("placsp", "galicia_rss")
        ],
    ]

    resultado = comprobar_frescura_fuentes(_RepoFalso(filas), ahora=AHORA)

    assert resultado["atrasadas"] == ["placsp"]
    assert resultado["fuentes"]["galicia_rss"]["estado"] == "fresca"


def test_apagada_no_es_lo_mismo_que_muerta() -> None:
    """``disabled`` lo escribe el propio conector cuando le falta su variable.

    Es lo que S2.5 añade a PSCP y TACRC, y es la distinción que el
    ``continue-on-error: true`` del workflow borraba.
    """
    filas = _todas_frescas()
    filas = [f for f in filas if f["source"] != "pscp"]
    filas.append(_fila("pscp", horas=None, status="disabled"))

    resultado = comprobar_frescura_fuentes(_RepoFalso(filas), ahora=AHORA)

    assert resultado["apagadas"] == ["pscp"]
    assert resultado["atrasadas"] == []
    assert resultado["fuentes"]["pscp"]["estado"] == "apagada"


def test_una_fuente_apagada_que_vuelve_a_correr_vuelve_a_medirse() -> None:
    filas = _todas_frescas()
    filas = [f for f in filas if f["source"] != "pscp"]
    filas.append(_fila("pscp", horas=100, status="success"))  # umbral 72

    resultado = comprobar_frescura_fuentes(
        _RepoFalso(filas), ahora=AHORA, visto_desde=_Memoria(hace_horas=0)
    )

    assert resultado["apagadas"] == []
    assert resultado["atrasadas"] == ["pscp"]


def test_una_fuente_obligatoria_sin_registro_alerta() -> None:
    filas = [f for f in _todas_frescas() if f["source"] != "placsp"]

    resultado = comprobar_frescura_fuentes(_RepoFalso(filas), ahora=AHORA)

    assert resultado["sin_registro"] == ["placsp"]
    assert resultado["fuentes"]["placsp"]["estado"] == "sin_registro"


def test_una_fuente_opcional_sin_registro_no_alerta() -> None:
    """Repetir cada seis horas que algo nunca se configuró es el ruido que
    acaba con el check desactivado."""
    filas = [f for f in _todas_frescas() if f["source"] != "tacrc"]

    resultado = comprobar_frescura_fuentes(_RepoFalso(filas), ahora=AHORA)

    assert resultado["sin_registro"] == []
    assert resultado["fuentes"]["tacrc"]["estado"] == "sin_registro"


def test_una_fila_sin_ningun_run_exitoso_cuenta_como_atrasada() -> None:
    """Hay registro (la fuente corrió) pero nunca terminó bien."""
    filas = [f for f in _todas_frescas() if f["source"] != "ted"]
    filas.append(_fila("ted", horas=None, status="failed"))

    resultado = comprobar_frescura_fuentes(_RepoFalso(filas), ahora=AHORA)

    assert resultado["atrasadas"] == ["ted"]
    assert resultado["fuentes"]["ted"]["lag_hours"] is None


def test_una_fecha_ilegible_no_se_cuenta_como_fresca() -> None:
    filas = [f for f in _todas_frescas() if f["source"] != "ted"]
    filas.append({"source": "ted", "status": "success", "last_success_at": "ayer"})

    resultado = comprobar_frescura_fuentes(_RepoFalso(filas), ahora=AHORA)

    assert resultado["atrasadas"] == ["ted"]


def test_las_fuentes_bulk_efimeras_se_ignoran() -> None:
    """``bulk_YYYYMM`` es una fuente por mes reprocesado: no tiene SLA."""
    filas = [*_todas_frescas(), _fila("bulk_202401", horas=9000)]

    resultado = comprobar_frescura_fuentes(_RepoFalso(filas), ahora=AHORA)

    assert resultado["atrasadas"] == []
    assert "bulk_202401" not in resultado["fuentes"]


class _Memoria:
    """``visto_desde`` sin BD: toda clave se vio por primera vez hace ``hace_horas``."""

    def __init__(self, *, hace_horas: float) -> None:
        self.desde = AHORA - timedelta(hours=hace_horas)
        self.claves: list[str] = []

    def __call__(self, name: str, **_: object) -> str:
        self.claves.append(name)
        return self.desde.isoformat()


def _tacrc_atrasada(memoria: _Memoria, *, horas: float = 25 * 24) -> dict[str, Any]:
    return comprobar_frescura_fuentes(
        _RepoFalso(_con(_fila("tacrc", horas=horas, status="failed"))),
        ahora=AHORA,
        visto_desde=memoria,
    )


def test_una_opcional_recien_vista_atrasada_avisa() -> None:
    resultado = _tacrc_atrasada(_Memoria(hace_horas=0))

    assert resultado["atrasadas"] == ["tacrc"]
    assert resultado["atrasadas_ya_avisadas"] == []


def test_una_opcional_avisa_hasta_cumplir_la_ventana_y_luego_calla() -> None:
    """TACRC, en ``failed`` desde el 2026-11-06: salía en cada pasada."""
    en_el_borde = _tacrc_atrasada(_Memoria(hace_horas=24))
    pasada = _tacrc_atrasada(_Memoria(hace_horas=24.1))

    assert en_el_borde["atrasadas"] == ["tacrc"]
    assert pasada["atrasadas"] == []
    assert pasada["atrasadas_ya_avisadas"] == ["tacrc"]
    assert pasada["fuentes"]["tacrc"]["estado"] == "atrasada"


def test_la_ventana_se_cuenta_desde_que_se_ve_el_fallo_no_desde_el_ultimo_exito() -> None:
    """Una opcional que vuelve de estar apagada y falla lleva meses sin éxito."""
    resultado = _tacrc_atrasada(_Memoria(hace_horas=0), horas=120 * 24)

    assert resultado["atrasadas"] == ["tacrc"]


def test_la_memoria_se_guarda_por_fuente_y_ultimo_exito() -> None:
    """Si la fuente se recupera y vuelve a caer, la clave cambia y avisa de nuevo."""
    memoria = _Memoria(hace_horas=0)

    _tacrc_atrasada(memoria, horas=25 * 24)

    ultimo_exito = (AHORA - timedelta(hours=25 * 24)).isoformat()
    assert memoria.claves == [f"healthcheck:fuente_atrasada:tacrc:{ultimo_exito}"]


def test_una_obligatoria_atrasada_avisa_mientras_dure() -> None:
    memoria = _Memoria(hace_horas=30 * 24)

    resultado = comprobar_frescura_fuentes(
        _RepoFalso(_con(_fila("placsp", horas=25 * 24))), ahora=AHORA, visto_desde=memoria
    )

    assert resultado["atrasadas"] == ["placsp"]
    assert memoria.claves == []


def test_una_opcional_que_nunca_tuvo_exito_sigue_avisando() -> None:
    """Sin fecha de éxito no hay con qué fechar el fallo: no se da por avisada."""
    memoria = _Memoria(hace_horas=30 * 24)

    resultado = comprobar_frescura_fuentes(
        _RepoFalso(_con(_fila("tacrc", horas=None, status="failed"))),
        ahora=AHORA,
        visto_desde=memoria,
    )

    assert resultado["atrasadas"] == ["tacrc"]
    assert memoria.claves == []


def _lote(source: str, *, horas: float, status: str = "running") -> dict[str, Any]:
    return {
        "source": source,
        "status": status,
        "last_started_at": (AHORA - timedelta(hours=horas)).isoformat(),
    }


def _con_lotes(*lotes: dict[str, Any], memoria: _Memoria) -> dict[str, Any]:
    return comprobar_frescura_fuentes(
        _RepoFalso([*_todas_frescas(), *lotes]), ahora=AHORA, visto_desde=memoria
    )


def test_un_lote_que_acaba_de_morir_avisa() -> None:
    resultado = _con_lotes(_lote("bulk_202610", horas=13), memoria=_Memoria(hace_horas=0))

    assert resultado["lotes_interrumpidos"] == ["bulk_202610"]
    assert resultado["lotes_interrumpidos_ya_avisados"] == []


def test_un_lote_colgado_ya_visto_hace_mas_de_un_dia_no_avisa() -> None:
    """``bulk_202611``, en ``running`` desde el 2026-11-10."""
    resultado = _con_lotes(_lote("bulk_202611", horas=21 * 24), memoria=_Memoria(hace_horas=25))

    assert resultado["lotes_interrumpidos"] == []
    assert resultado["lotes_interrumpidos_ya_avisados"] == ["bulk_202611"]


def test_un_lote_cuenta_como_interrumpido_a_partir_de_las_12_horas() -> None:
    memoria = _Memoria(hace_horas=0)

    en_el_borde = _con_lotes(_lote("bulk_202610", horas=12), memoria=memoria)
    pasado = _con_lotes(_lote("bulk_202610", horas=12.1), memoria=memoria)

    assert en_el_borde["lotes_interrumpidos"] == []
    assert pasado["lotes_interrumpidos"] == ["bulk_202610"]


def test_un_lote_terminado_no_es_un_lote_interrumpido() -> None:
    resultado = _con_lotes(
        _lote("bulk_202609", horas=30, status="success"), memoria=_Memoria(hace_horas=0)
    )

    assert resultado["lotes_interrumpidos"] == []


def test_solo_cuentan_como_lote_los_nombres_de_lote() -> None:
    """Una fuente viva colgada la delata su retraso; un nombre cualquiera no es un mes."""
    memoria = _Memoria(hace_horas=0)
    filas = [
        *_con({**_lote("ted", horas=13), "last_success_at": _cursor_hace(1)}),
        _lote("conector_sin_registrar", horas=13),
        _lote("placsp_watched_company_awards_bulk_202610", horas=13),
    ]

    resultado = comprobar_frescura_fuentes(_RepoFalso(filas), ahora=AHORA, visto_desde=memoria)

    assert resultado["lotes_interrumpidos"] == ["placsp_watched_company_awards_bulk_202610"]


# ---------------------------------------------------------------------------
# Integración con el informe del healthcheck
# ---------------------------------------------------------------------------


def test_el_informe_avisa_de_un_lote_interrumpido() -> None:
    from scheduler.healthcheck import _incorporar_frescura_fuentes

    checks: list[dict[str, object]] = []
    warnings: list[str] = []
    info: dict[str, object] = {}

    with patch(
        "scheduler.healthcheck.comprobar_frescura_fuentes",
        return_value={
            "atrasadas": [],
            "atrasadas_ya_avisadas": ["tacrc"],
            "apagadas": [],
            "sin_registro": [],
            "lotes_interrumpidos": ["bulk_202610"],
            "lotes_interrumpidos_ya_avisados": ["bulk_202611"],
            "fuentes": {},
        },
    ):
        _incorporar_frescura_fuentes(checks, warnings, info)

    assert warnings == ["lote_interrumpido:bulk_202610"]
    assert {"name": "lotes_terminados", "ok": False} in checks
    assert {"name": "fuentes_frescas", "ok": True} in checks


def test_el_informe_incluye_la_frescura_y_avisa() -> None:
    from scheduler.healthcheck import _incorporar_frescura_fuentes

    checks: list[dict[str, object]] = []
    warnings: list[str] = []
    info: dict[str, object] = {}

    with (
        patch(
            "scheduler.healthcheck.comprobar_frescura_fuentes",
            return_value={
                "atrasadas": ["placsp"],
                "apagadas": ["pscp"],
                "sin_registro": ["ted"],
                "fuentes": {},
            },
        ),
        patch("scheduler.healthcheck.notify") as notificar,
    ):
        _incorporar_frescura_fuentes(checks, warnings, info)

    assert "fuente_atrasada:placsp" in warnings
    assert "fuente_sin_registro:ted" in warnings
    assert {"name": "fuentes_frescas", "ok": False} in checks
    assert info["fuentes_frescura"]["apagadas"] == ["pscp"]  # type: ignore[index]
    notificar.assert_called_once()


def test_el_informe_avisa_de_una_fuente_sin_datos_nuevos() -> None:
    from observability import AlertLevel
    from scheduler.healthcheck import _incorporar_frescura_fuentes

    checks: list[dict[str, object]] = []
    warnings: list[str] = []
    info: dict[str, object] = {}

    with (
        patch(
            "scheduler.healthcheck.comprobar_frescura_fuentes",
            return_value={
                "atrasadas": [],
                "apagadas": [],
                "sin_registro": [],
                "sin_datos_nuevos": ["placsp"],
                "fuentes": {},
            },
        ),
        patch("scheduler.healthcheck.notify") as notificar,
    ):
        _incorporar_frescura_fuentes(checks, warnings, info)

    assert warnings == ["fuente_sin_datos_nuevos:placsp"]
    assert {"name": "fuentes_frescas", "ok": False} in checks
    notificar.assert_called_once()
    assert "placsp" in notificar.call_args.kwargs["body"]
    assert notificar.call_args.kwargs["sin_datos_nuevos"] == ["placsp"]
    # PLACSP es el corpus: parada no se avisa como un complemento.
    assert notificar.call_args.args[0] is AlertLevel.CRITICAL


def test_no_poder_medir_la_frescura_no_tumba_el_informe() -> None:
    """Mismo criterio que el resto de checks secundarios del healthcheck."""
    from scheduler.healthcheck import _incorporar_frescura_fuentes

    checks: list[dict[str, object]] = []
    warnings: list[str] = []
    info: dict[str, object] = {}

    with patch(
        "scheduler.healthcheck.comprobar_frescura_fuentes",
        side_effect=RuntimeError("sin BD"),
    ):
        _incorporar_frescura_fuentes(checks, warnings, info)

    assert warnings == ["fuentes_frescura_no_medida"]
    assert checks == [{"name": "fuentes_frescas", "ok": True}]
    assert "fuentes_frescura_error" in info
