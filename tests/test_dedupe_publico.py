"""La superficie pública no puede servir dos veces el mismo contrato.

Lo que el job de dedupe no confirma —una fuente que reemite el mismo contrato con
otro ``id_externo``— lo colapsa la vista ``licitaciones_canonicas``. Aquí, sin
Postgres: que las seis superficies indexables lean de ella, y que la clave y el orden
de canónica sean los mismos en el SQL y en su gemelo Python. Qué marca el detector con
ellos, en ``test_unit_dedupe_detectores.py``.
"""

from __future__ import annotations

import re
from typing import Any
from unittest.mock import patch

import pytest

from db.repositories import dedupe as dedupe_repo
from db.repositories import publico as publico_mod
from db.repositories.publico import PublicoRepository
from db.sql_fragments import (
    cpv4_sql,
    fila_canonica_sql,
    organo_normalizado_sql,
    periodo_canonico,
    periodo_publicacion_sql,
    plegar_organo,
    rango_de_fuente_sql,
    titulo_normalizado_sql,
)
from services.dedupe import (
    _clave_de_fila,
    _pick_canonical,
    _rango_canonico,
    _relanza_una_cerrada,
    _tapa_a_una_licitacion,
    normalize_titulo,
    republicacion_key,
)

# ── El SQL de las superficies ───────────────────────────────────────────────


def _capture(metodo: str, **kwargs: Any) -> tuple[str, list[Any]]:
    """El ``(sql, params)`` que emite un método del repositorio."""
    with (
        patch("db.repositories.publico.connect_read") as conectar,
        patch("db.repositories.publico.rows_to_dicts", return_value=[]),
    ):
        ejecutar = conectar.return_value.__enter__.return_value.execute
        ejecutar.return_value.fetchone.return_value = (0,)
        getattr(PublicoRepository(), metodo)(**kwargs)
    sql, *params = ejecutar.call_args.args
    return sql, list(params[0]) if params else []


def _normalizar(sql: str) -> str:
    return re.sub(r"\s+", " ", sql).strip()


@pytest.mark.parametrize(
    ("metodo", "kwargs"),
    [
        ("listar", {}),
        ("listar", {"ccaa_slug": "cataluna", "cpv_prefijo": "72"}),
        ("contar", {}),
        ("contar", {"ccaa_slug": "cataluna"}),
        ("ultima_incorporacion", {}),
        ("hubs_ccaa", {}),
        ("en_plazo_por_ccaa", {}),
        ("hubs_cpv", {}),
        ("pagina_de_sitemap", {"desplazamiento": 0, "tamano": 100}),
    ],
)
def test_las_seis_superficies_leen_de_la_vista_canonica(
    metodo: str, kwargs: dict[str, Any]
) -> None:
    """Ninguna resuelve la canónica por su cuenta: vería otro conjunto que las demás, y en
    vivo el anti-join o la agrupación tardaban de 9 a 200 s."""
    sql, params = _capture(metodo, **kwargs)

    assert publico_mod.VISTA_CANONICAS in sql
    assert "NOT EXISTS" not in sql
    assert "DISTINCT ON" not in sql
    assert sql.count("%s") == len(params)


def test_la_ficha_no_aplica_el_filtro_de_canonica() -> None:
    """Asimetría deliberada: con el filtro, la gemela no canónica pasaría a 404 en URLs
    que el índice ya conoce."""
    sql, _ = _capture("ficha", id_externo="ted:123-2026")

    assert "NOT EXISTS" not in sql
    assert _normalizar(publico_mod._BASE_WHERE) in _normalizar(sql)


def test_el_filtro_de_canonica_es_conjuntivo_y_no_lleva_ningun_porcentaje() -> None:
    """Dentro de un ``OR`` Postgres no hace anti-join y quedaría en O(n²): la guarda de
    «fila sin órgano» viaja en la clave, como ``NULL``. Y un ``%`` suelto rompe psycopg."""
    assert publico_mod._CANONICA_SQL.startswith("NOT EXISTS (")
    assert publico_mod._WHERE_INDEXABLE.endswith(" AND " + publico_mod._CANONICA_SQL)
    assert "nullif(" in organo_normalizado_sql("l")
    assert "%" not in publico_mod._CANONICA_SQL


@pytest.mark.parametrize("alias", ["l", "l2"])
def test_la_clave_de_la_proyeccion_usa_organo_cpv_periodo_y_titulo(alias: str) -> None:
    """Sin el periodo, la edición de 2019 de una convocatoria anual tapaba la viva."""
    clausula = fila_canonica_sql(alias="l", gemelo="l2", filtro_gemelo="true")

    for fragmento in (
        organo_normalizado_sql(alias),
        cpv4_sql(alias),
        periodo_publicacion_sql(alias),
        titulo_normalizado_sql(alias),
    ):
        assert fragmento in clausula


def test_el_rango_de_python_espeja_el_de_sql() -> None:
    """Si ordenaran distinto, el detector y la proyección elegirían canónicas distintas."""
    clausula = fila_canonica_sql(alias="l", gemelo="l2", filtro_gemelo="true")

    assert rango_de_fuente_sql("l") in clausula
    assert "coalesce(l.fecha_publicacion, '9999')" in clausula
    assert "coalesce(l.primera_extraccion, l.fecha_extraccion, '9999')" in clausula
    # Sin un orden total, la canónica la decide el plan de ejecución y la URL se mueve.
    assert "l2.id_externo) < (" in clausula
    assert clausula.rstrip().endswith("l.id_externo))")

    fila = {"id_externo": "ted:1", "fuente": "ted", "fecha_publicacion": None}
    fila |= {"primera_extraccion": None, "fecha_extraccion": None}
    assert _rango_canonico(fila) == (2, "9999", "9999", "ted:1")
    # Sin `primera_extraccion`, el desempate cae en `fecha_extraccion`.
    assert _rango_canonico({**fila, "fecha_extraccion": "2026-04-01"})[2] == "2026-04-01"


@pytest.mark.parametrize(
    ("fuente", "rango"),
    [
        ("placsp", 0),
        ("bulk_202606", 0),
        ("pscp", 1),
        ("galicia_rss", 1),
        ("placsp_watched_company_awards", 1),
        # `bulk` sin guion bajo no es la etiqueta del carril bulk: el SQL compara
        # el prefijo exacto, no un LIKE cuyo `_` sería comodín.
        ("bulkx", 1),
        (None, 1),
        ("ted", 2),
    ],
)
def test_el_rango_de_fuente_pone_placsp_primero_y_ted_al_final(
    fuente: str | None, rango: int
) -> None:
    """El upsert reescribe ``fuente`` con el carril que refrescó la fila, así que el bulk
    es PLACSP; y TED solo republica lo que el comprador ya publicó en su plataforma."""
    fila = {"id_externo": "X", "fuente": fuente, "fecha_publicacion": None}

    assert _rango_canonico(fila)[0] == rango


def _fila(id_externo: str, **campos: Any) -> dict[str, Any]:
    return {
        "id_externo": id_externo,
        "fuente": id_externo.partition(":")[0],
        "fecha_publicacion": "2026-05-01",
        "fecha_extraccion": "2026-05-01T00:00:00+00:00",
        **campos,
    }


@pytest.mark.parametrize(
    ("canonica", "duplicada"),
    [
        pytest.param(
            _fila("pscp:A", fecha_publicacion="2026-12-31"),
            _fila("ted:0001", fecha_publicacion="2020-01-01"),
            id="ted-pierde-aunque-sea-mas-antigua",
        ),
        pytest.param(
            _fila("ZZZ-9999", fuente="placsp", fecha_publicacion="2026-12-31"),
            _fila("pscp:AAA-0001", fecha_publicacion="2020-01-01"),
            id="placsp-gana-a-las-demas",
        ),
        # Preferir la más antigua mantiene quieta la URL ante corrigendos.
        pytest.param(
            _fila("ted:0009", fecha_publicacion="2026-01-10"),
            _fila("ted:0001", fecha_publicacion="2026-03-02"),
            id="entre-iguales-la-publicacion-mas-antigua",
        ),
        # `fecha_extraccion` la reescribe el upsert en cada pasada; la primera, no.
        pytest.param(
            _fila(
                "pscp:A",
                fecha_publicacion=None,
                primera_extraccion="2024-01-05T00:00:00+00:00",
                fecha_extraccion="2026-09-01T00:00:00+00:00",
            ),
            _fila(
                "pscp:B",
                fecha_publicacion=None,
                primera_extraccion="2026-08-30T00:00:00+00:00",
                fecha_extraccion="2026-08-30T00:00:00+00:00",
            ),
            id="sin-fecha-la-vista-antes",
        ),
        pytest.param(_fila("ted:0001"), _fila("ted:0002"), id="el-id-desempata"),
    ],
)
def test_la_canonica_no_depende_del_orden_de_los_argumentos(
    canonica: dict[str, Any], duplicada: dict[str, Any]
) -> None:
    assert _pick_canonical(canonica, duplicada) == (canonica, duplicada)
    assert _pick_canonical(duplicada, canonica) == (canonica, duplicada)


# ── El índice de candidatas del detector ────────────────────────────────────


def test_el_indice_del_detector_se_filtra_como_la_superficie_publica() -> None:
    """Si no, el job puede proponer como canónica una fila que no se publica, y al
    confirmarla el contrato desaparece entero. Y de cualquier fuente, como la vista."""
    with patch("db.repositories.dedupe.connect_read") as conectar:
        assert list(dedupe_repo.iter_filas_publicables_de_organos([])) == []
        conectar.assert_not_called()

        assert list(dedupe_repo.iter_filas_publicables_de_organos(["organ a"])) == []
        ejecutar = conectar.return_value.__enter__.return_value.execute

    sql = _normalizar(ejecutar.call_args.args[0])
    assert _normalizar(publico_mod._publicable_sql("l")) in sql
    assert "fuente = %s" not in sql
    # Sin ella en el SELECT, la clave y el rango caen en silencio a `fecha_extraccion`.
    assert "l.primera_extraccion" in sql


# ── La clave de reemisión en Python ─────────────────────────────────────────

_CLAVE = ("Òrgan A", "Servei de manteniment", "72000000")


@pytest.mark.parametrize(
    ("una", "otra"),
    [
        pytest.param(
            _CLAVE, ("ÒRGAN A", "  servei de manteniment  ", "72004000"), id="caja-bordes-y-cpv4"
        ),
        # Un CPV ausente no impide reconocer la reemisión.
        pytest.param((*_CLAVE[:2], None), (*_CLAVE[:2], "no-es-un-cpv"), id="sin-cpv"),
    ],
)
def test_la_clave_de_reemision_junta_el_mismo_contrato(una: Any, otra: Any) -> None:
    clave = republicacion_key(*una)
    assert clave is not None
    assert clave == republicacion_key(*otra)


def test_la_clave_es_estable_entre_procesos() -> None:
    """Un valor literal: con ``hash()`` el sitemap cambiaría de URL en cada regeneración."""
    assert republicacion_key(*_CLAVE) == "organ a|7200||servei de manteniment"


@pytest.mark.parametrize(
    "otra",
    [
        ("Òrgan B", "Servei de manteniment", "72000000"),
        ("Òrgan A", "Servei de manteniment", "48000000"),
        ("Òrgan A", "Servei de neteja", "72000000"),
    ],
)
def test_la_clave_de_reemision_separa_lo_que_no_es_el_mismo_contrato(otra: Any) -> None:
    assert republicacion_key(*_CLAVE) != republicacion_key(*otra)


def test_la_clave_separa_las_ediciones_anuales_de_la_misma_convocatoria() -> None:
    assert republicacion_key(*_CLAVE, periodo="2019-03") != republicacion_key(
        *_CLAVE, periodo="2026-03"
    )


@pytest.mark.parametrize(
    ("organo", "titulo"),
    [
        (None, "Servei de manteniment"),
        ("   ", "Servei de manteniment"),
        ("Òrgan A", None),
        ("Òrgan A", "   "),
    ],
)
def test_sin_organo_o_sin_titulo_no_hay_clave(organo: str | None, titulo: str | None) -> None:
    """Como el ``NULL`` del SQL: ante la duda la fila se publica."""
    assert republicacion_key(organo, titulo, "72000000") is None


def test_normalize_titulo_devuelve_none_para_lo_vacio() -> None:
    assert normalize_titulo(None) is None
    assert normalize_titulo("   ") is None
    assert normalize_titulo("  Servei  ") == "servei"


def test_la_clave_de_una_fila_junta_el_corrigendo_y_fija_el_mes_en_la_primera_extraccion() -> None:
    base = dict(zip(("organo_contratacion", "titulo", "cpv"), _CLAVE, strict=True))
    anuncio = _clave_de_fila(
        {**base, "fecha_publicacion": "2026-03-02", "fecha_extraccion": "2026-03-02T00:00:00"}
    )
    corrigendo = _clave_de_fila(
        {**base, "fecha_publicacion": "2026-03-19", "fecha_extraccion": "2026-03-19T00:00:00"}
    )
    assert anuncio is not None
    assert anuncio == corrigendo

    # El upsert reescribe `fecha_extraccion`: no puede mover la clave al cruzar de mes.
    sin_publicacion = {
        **base,
        "fecha_publicacion": None,
        "primera_extraccion": "2024-01-05T00:00:00+00:00",
        "fecha_extraccion": "2026-09-01T00:00:00+00:00",
    }
    assert "|2024-01|" in str(_clave_de_fila(sin_publicacion))


def test_el_periodo_de_python_espeja_el_coalesce_del_sql() -> None:
    """`coalesce` salta los NULL, no los vacíos: la cadena vacía gana igual."""
    extraccion = "2026-04-01T00:00:00+00:00"
    assert periodo_canonico("2026-03-19", extraccion) == "2026-03"
    assert periodo_canonico(None, extraccion) == "2026-04"
    assert periodo_canonico("", extraccion) == ""
    assert periodo_canonico(None, None) == ""
    assert (
        periodo_canonico(None, extraccion, primera_extraccion="2024-01-05T00:00:00+00:00")
        == "2024-01"
    )


def test_el_organo_se_pliega_como_en_sql_y_no_mas() -> None:
    """Quitar formas societarias, como `normalize_organo`, propondría a revisión pares
    que la proyección no colapsa."""
    assert plegar_organo("  Òrgan de Contractació  ") == "organ de contractacio"
    assert plegar_organo("ACME S.A.") != plegar_organo("ACME")
    assert plegar_organo(None) is None
    assert plegar_organo("   ") is None


# ── Qué marcas esconderían una licitación viva ──────────────────────────────


@pytest.mark.parametrize(
    ("canonica", "duplicada", "tapa"),
    [
        ({"estado": "PRE"}, {"estado": "PUB"}, True),
        ({"estado": "PRE"}, {"estado": None}, True),  # sin estado cuenta como licitación
        ({"estado": "PRE"}, {"estado": "CPM"}, False),
        ({"estado": "PUB"}, {"estado": "PRE"}, False),
        # La consulta anulada sigue siendo una consulta, como en `anuncio_previo_sql`.
        ({"fuente": "placsp_consultas", "estado": "ANUL"}, {"estado": "PUB"}, True),
        ({"estado": "PUB"}, {"fuente": "placsp_consultas", "estado": "ANUL"}, False),
    ],
)
def test_que_marca_tapa_a_una_licitacion(
    canonica: dict[str, Any], duplicada: dict[str, Any], tapa: bool
) -> None:
    assert _tapa_a_una_licitacion(canonica, duplicada) is tapa


_CERRADA = {"estado": "RES", "fuente": "placsp", "fecha_publicacion": "2026-11-10"}
_VIVA = {"estado": "PUB", "fuente": "placsp", "fecha_publicacion": "2026-11-26"}
_PSCP_CERRADA = {**_CERRADA, "estado": "ANUL", "fuente": "pscp", "id_externo": "pscp:u1:X1"}
_PSCP_VIVA = {**_VIVA, "fuente": "pscp", "id_externo": "pscp:u2:X1.1"}
_AGREGADA_CERRADA = {**_CERRADA, "fuente": "placsp_agregadas"}
_AGREGADA_VIVA = {**_VIVA, "fuente": "placsp_agregadas"}


@pytest.mark.parametrize(
    ("canonica", "duplicada", "relanza"),
    [
        (_CERRADA, _VIVA, True),
        ({**_CERRADA, "estado": "ANUL"}, _VIVA, True),
        # La canónica sigue abierta: es una reemisión, no un relanzamiento.
        ({**_CERRADA, "estado": "PUB"}, _VIVA, False),
        # La duplicada también está cerrada.
        (_CERRADA, {**_VIVA, "estado": "ADJ"}, False),
        # PLACSP entra como `placsp` y como `bulk_*`: es la misma fuente.
        ({**_CERRADA, "fuente": "bulk_202611"}, {**_VIVA, "fuente": "bulk_202612"}, True),
        (_CERRADA, {**_VIVA, "fuente": "bulk_202612"}, True),
        # En PLACSP, la regla de la vista de canónicas (`cerrada_relanzada_sql`): las
        # fechas no cuentan y vale cualquier estado que no cierre ni anuncie.
        (_CERRADA, {**_VIVA, "fecha_publicacion": "2026-11-10"}, True),
        ({**_CERRADA, "fecha_publicacion": None}, _VIVA, True),
        (_CERRADA, {**_VIVA, "estado": "EV"}, True),
        (_CERRADA, {**_VIVA, "estado": None}, True),
        (_CERRADA, {**_VIVA, "estado": "PRE"}, False),
        # En PSCP, abierta, otro código y un día posterior (v208).
        (_PSCP_CERRADA, _PSCP_VIVA, True),
        (_PSCP_CERRADA, {**_PSCP_VIVA, "estado": "EV"}, True),
        (_PSCP_CERRADA, {**_PSCP_VIVA, "estado": "PRE"}, False),
        # Mismo código: otra ficha de fase del mismo expediente, no un relanzamiento.
        (_PSCP_CERRADA, {**_PSCP_VIVA, "id_externo": "pscp:u2:X1"}, False),
        (_PSCP_CERRADA, {**_PSCP_VIVA, "id_externo": "pscp:u2"}, False),
        # Publicada el mismo día, también con la hora completa.
        (_PSCP_CERRADA, {**_PSCP_VIVA, "fecha_publicacion": "2026-11-10"}, False),
        (_PSCP_CERRADA, {**_PSCP_VIVA, "fecha_publicacion": "2026-11-10T10:11:12+01:00"}, False),
        # Sin fecha en la canónica, nula o vacía, no hay orden que comparar.
        ({**_PSCP_CERRADA, "fecha_publicacion": None}, _PSCP_VIVA, False),
        ({**_PSCP_CERRADA, "fecha_publicacion": ""}, _PSCP_VIVA, False),
        # En el resto de fuentes, en PUB y un día posterior.
        (_AGREGADA_CERRADA, _AGREGADA_VIVA, True),
        (_AGREGADA_CERRADA, {**_AGREGADA_VIVA, "estado": "EV"}, False),
        # Copia de otra fuente: su fecha es la suya y su estado puede ir atrasado.
        (_CERRADA, {**_VIVA, "fuente": "regional_rss_andalucia"}, False),
        # TED deja el estado en PUB aunque el contrato esté adjudicado.
        (_CERRADA, {**_VIVA, "fuente": "ted"}, False),
        ({**_CERRADA, "fuente": "ted"}, {**_VIVA, "fuente": "ted"}, False),
    ],
)
def test_que_marca_esconde_un_relanzamiento_tras_la_cerrada(
    canonica: dict[str, Any], duplicada: dict[str, Any], relanza: bool
) -> None:
    assert _relanza_una_cerrada(canonica, duplicada, [canonica, duplicada]) is relanza


@pytest.mark.parametrize(
    ("fuente", "relanza"),
    # Otra fuente con el mismo código no cuenta: la regla es dentro de PSCP.
    [("pscp", False), ("placsp_agregadas", True)],
)
def test_la_ficha_de_fase_atrasada_de_otro_expediente_no_relanza(
    fuente: str, relanza: bool
) -> None:
    """La ficha en PUB de un expediente ya adjudicado es una fase atrasada."""
    adjudicada = {**_PSCP_VIVA, "id_externo": "pscp:u3:X1.1", "estado": "ADJ", "fuente": fuente}
    grupo = [_PSCP_CERRADA, _PSCP_VIVA, adjudicada]
    assert _relanza_una_cerrada(_PSCP_CERRADA, _PSCP_VIVA, grupo) is relanza
