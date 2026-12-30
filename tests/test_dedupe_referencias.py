"""Dedupe por referencia explícita: TED frente a la plataforma del comprador.

El mismo contrato llegaba dos veces —de PLACSP (o PSCP) y de TED— y ninguno de
los dos detectores anteriores podía verlo: el expediente natural de una fila TED
es su ``publication-number``, y su título llevaba el prefijo «España \u2013 {CPV} \u2013 ».
``detect_duplicados_por_referencia`` empareja por lo que el propio aviso TED
publica del expediente original: el ``idEvl`` del deeplink de PLACSP y BT-22.

Los casos de abajo salen de datos reales medidos el 2026-09-24 (ver el bloque
de comentario de ``services/dedupe.py``): el ADIF que solo coincide en título,
los «01/2026» que comparten decenas de órganos, el «X - X» de Euskadi.

Todos corren sin Postgres: el repositorio se dobla, como en los tests del
detector de reemisiones (``tests/test_dedupe_publico.py``). El recorrido real
contra la base está en ``test_integration_*`` al final.
"""

from __future__ import annotations

import re
from typing import Any
from unittest.mock import MagicMock, patch

import pytest

import services.dedupe as sd
from db.repositories import publico as publico_mod
from db.sql_fragments import exclude_duplicados_presentacion_sql
from services.dedupe import (
    ReferenciaCruzada,
    _elegir_canonica_por_referencia,
    _es_placsp,
    _organo_emparejable,
    id_evl_de_url,
)

_DEEPLINK = "https://contrataciondelestado.es/wps/poc?uri=deeplink:detalle_licitacion&idEvl="


def _placsp(id_externo: str, **campos: Any) -> dict[str, Any]:
    base: dict[str, Any] = {
        "id_externo": id_externo,
        "fuente": "placsp",
        "organo_contratacion": "Jefatura de Asuntos Económicos del Mando de Apoyo Logístico",
        "titulo": "Suministro de licencias de software de gestión documental",
        "cpv": "48000000",
        "url": f"{_DEEPLINK}CEGLc1%2Fkxg%2FE6P%2FuLemXRw%3D%3D",
        "fecha_publicacion": "2026-09-08",
        "primera_extraccion": "2026-09-08T10:00:00+00:00",
        "fecha_extraccion": "2026-09-24T10:00:00+00:00",
    }
    base.update(campos)
    return base


def _ted(id_externo: str = "ted:533989-2026", **campos: Any) -> dict[str, Any]:
    base: dict[str, Any] = {
        "id_externo": id_externo,
        "fuente": "ted",
        "organo_contratacion": "Jefatura de Asuntos Económicos del Mando de Apoyo Logístico",
        "titulo": "Suministro de licencias de software de gestión documental",
        "cpv": "48000000",
        "fecha_publicacion": "2026-09-12",
        "primera_extraccion": "2026-09-12T10:00:00+00:00",
        "fecha_extraccion": "2026-09-24T10:00:00+00:00",
    }
    base.update(campos)
    return base


_Indice = dict[str, list[dict[str, Any]]]


def _indices(candidatas: list[dict[str, Any]]) -> tuple[_Indice, _Indice, _Indice]:
    """Los tres índices que construye el detector, a partir de las candidatas."""
    por_evl: _Indice = {}
    por_ficha: _Indice = {}
    por_expediente: _Indice = {}
    for c in candidatas:
        if (evl := id_evl_de_url(c.get("url"))) is not None:
            por_evl.setdefault(evl, []).append(c)
        if (ficha := sd.uuid_ficha_de_url(c.get("url"))) is not None:
            por_ficha.setdefault(ficha, []).append(c)
        for clave in sd._claves_de_candidata(c):
            por_expediente.setdefault(clave, []).append(c)
    return por_evl, por_ficha, por_expediente


def _elegir(
    fila: dict[str, Any], ref: ReferenciaCruzada, candidatas: list[dict[str, Any]]
) -> tuple[str, str] | None:
    por_evl, por_ficha, por_expediente = _indices(candidatas)
    elegida = _elegir_canonica_por_referencia(
        fila,
        ref,
        por_id_evl=por_evl,
        por_procedimiento=por_ficha,
        por_expediente=por_expediente,
    )
    return None if elegida is None else (elegida[0]["id_externo"], elegida[1])


# ---------------------------------------------------------------------------
# idEvl
# ---------------------------------------------------------------------------


def test_id_evl_se_decodifica_en_cualquier_capitalizacion_del_escape() -> None:
    """PLACSP escribe ``%2F`` y el aviso TED que lo copia a veces ``%2f``."""
    esperado = "CEGLc1/kxg/E6P/uLemXRw=="

    assert id_evl_de_url(f"{_DEEPLINK}CEGLc1%2Fkxg%2FE6P%2FuLemXRw%3D%3D") == esperado
    assert id_evl_de_url(f"{_DEEPLINK}CEGLc1%2fkxg%2fE6P%2fuLemXRw%3d%3d") == esperado
    assert id_evl_de_url(f"{_DEEPLINK}CEGLc1/kxg/E6P/uLemXRw==") == esperado


def test_id_evl_conserva_el_mas_del_base64() -> None:
    """``+`` es un carácter del base64, no un espacio: ``unquote`` y no ``unquote_plus``."""
    assert id_evl_de_url(f"{_DEEPLINK}wRGD%2BGZ") == "wRGD+GZ"
    assert id_evl_de_url(f"{_DEEPLINK}wRGD+GZ") == "wRGD+GZ"


def test_id_evl_ignora_urls_sin_deeplink() -> None:
    assert id_evl_de_url("https://ted.europa.eu/es/notice/371218-2026/pdf") is None
    assert id_evl_de_url("https://contractaciopublica.cat/ca/perfils/detall/12628397") is None
    assert id_evl_de_url(f"{_DEEPLINK}") is None
    assert id_evl_de_url(None) is None
    # El nombre del parámetro no distingue mayúsculas; el fragmento no cuenta.
    assert id_evl_de_url("https://x.es/poc?IDEVL=abc%3D#frag") == "abc="


# ---------------------------------------------------------------------------
# Elección de la canónica
# ---------------------------------------------------------------------------


def test_el_id_evl_basta_aunque_el_organo_no_coincida() -> None:
    """``idEvl`` identifica el expediente de PLACSP sin ambigüedad."""
    fila = _ted(organo_contratacion="Ministerio de Defensa", titulo="Otro título")
    ref = ReferenciaCruzada(id_evl="CEGLc1/kxg/E6P/uLemXRw==")

    assert _elegir(fila, ref, [_placsp("2025/ETSAE0906/00006072E")]) == (
        "2025/ETSAE0906/00006072E",
        "idEvl:CEGLc1/kxg/E6P/uLemXRw==",
    )


def test_bt22_con_el_mismo_organo_empareja() -> None:
    """Dentro de un órgano el número de expediente no se repite."""
    ref = ReferenciaCruzada(expediente="2025/ETSAE0906/00006072E")
    canonica = _placsp("2025/ETSAE0906/00006072E", url=None)

    assert _elegir(_ted(titulo="Título que TED reescribió"), ref, [canonica]) == (
        "2025/ETSAE0906/00006072E",
        "expediente:2025/ETSAE0906/00006072E",
    )


def test_bt22_con_el_mismo_titulo_empareja_aunque_el_organo_se_escriba_distinto() -> None:
    """El único par verdadero con órgano distinto de la muestra real."""
    ref = ReferenciaCruzada(expediente="3.26/27506.0027")
    adif = _placsp(
        "3.26/27506.0027",
        organo_contratacion="ADIF - Presidencia",
        titulo="Servicio de mantenimiento de los sistemas de información de circulación",
        url=None,
    )
    fila = _ted(
        organo_contratacion="Administrador de Infraestructuras Ferroviarias",
        titulo="Servicio de mantenimiento de los sistemas de información de circulación",
    )

    assert _elegir(fila, ref, [adif]) is not None


def test_bt22_escrito_con_otros_espacios_y_el_organo_con_su_dependencia_empareja() -> None:
    """Hospital La Paz (2026-11-05): TED publica ``P.A.23/2026`` bajo «Servicio
    Madrileño de Salud - Hospital Universitario La Paz»; la Comunidad de Madrid,
    ``P.A. 23/2026`` bajo «Hospital Universitario La Paz», con otro título."""
    ref = ReferenciaCruzada(expediente="P.A.23/2026")
    agregada = _placsp(
        "placsp_agregadas:A13013768:P.A. 23/2026",
        fuente="placsp_agregadas",
        url=None,
        organo_contratacion="Hospital Universitario La Paz",
        titulo="Servicios de análisis, operación, soporte y mantenimiento de sistemas de información",
    )
    ted = _ted(
        organo_contratacion="Servicio Madrileño de Salud - Hospital Universitario La Paz",
        titulo="SERVICIOS DE ANALISIS PARA EL HOSPITAL UNIVERSITARIO LA PAZ",
    )

    assert _elegir(ted, ref, [agregada]) == (
        "placsp_agregadas:A13013768:P.A. 23/2026",
        "expediente:P.A.23/2026",
    )


def test_el_tramo_del_organo_no_empareja_otro_expediente() -> None:
    ref = ReferenciaCruzada(expediente="P.A.24/2026")
    agregada = _placsp(
        "placsp_agregadas:A13013768:P.A. 23/2026",
        url=None,
        organo_contratacion="Hospital Universitario La Paz",
    )
    ted = _ted(organo_contratacion="Servicio Madrileño de Salud - Hospital Universitario La Paz")

    assert _elegir(ted, ref, [agregada]) is None


def test_bt22_casa_con_la_agregada_sin_su_codigo_de_entidad() -> None:
    """Madrid publica ``8379_0005-…`` en la sindicación 1044 y el DOUE ``0005-…`` (2026-11-06)."""
    ref = ReferenciaCruzada(expediente="0005-CP01-2026-000095")
    agregada = _placsp(
        "placsp_agregadas:S7138185I:8379_0005-CP01-2026-000095",
        fuente="placsp_agregadas",
        url=None,
        organo_contratacion="el Director General de Telecomunicaciones y Digitalización",
    )
    ted = _ted(organo_contratacion="Dirección General de Telecomunicaciones y Digitalización")

    assert _elegir(ted, ref, [agregada]) == (
        agregada["id_externo"],
        "expediente:0005-CP01-2026-000095",
    )


def test_el_codigo_de_entidad_solo_se_quita_en_las_agregadas() -> None:
    """En el feed principal ``26_07`` es el expediente entero, no ``26_`` + ``07``."""
    placsp = _placsp("placsp:1234:26_07", url=None)

    assert _elegir(_ted(), ReferenciaCruzada(expediente="07"), [placsp]) is None


_FICHA_PSCP = "df345a38-27da-4e29-b988-94b237a04de5"
_URL_FICHA = f"https://contractaciopublica.cat/ca/detall-publicacio/{_FICHA_PSCP}/300876733"


def test_bt04_casa_con_la_ficha_catalana_sin_bt22_ni_organo() -> None:
    """559302-2026 no trae BT-22 ni deeplink; su BT-04 es la ficha de la fila PSCP (2026-11-07)."""
    pscp = _placsp(
        f"pscp:{_FICHA_PSCP}:CO.04.2025",
        fuente="pscp",
        url=_URL_FICHA,
        organo_contratacion="Otro nombre del órgano",
        titulo="Otro título",
    )

    assert _elegir(_ted(), ReferenciaCruzada(procedimiento=_FICHA_PSCP), [pscp]) == (
        pscp["id_externo"],
        f"procedimiento:{_FICHA_PSCP}",
    )


def test_bt04_que_no_es_ficha_catalana_no_empareja() -> None:
    """Un BT-04 de otro remitente es un UUID cualquiera: sin ficha que lo lleve, nada."""
    placsp = _placsp("EXP-1", url=None)

    assert _elegir(_ted(), ReferenciaCruzada(procedimiento=_FICHA_PSCP), [placsp]) is None


def test_uuid_ficha_de_url() -> None:
    assert sd.uuid_ficha_de_url(_URL_FICHA) == _FICHA_PSCP
    assert sd.uuid_ficha_de_url("https://contractaciopublica.cat/ca/perfils/detall/1") is None
    assert sd.uuid_ficha_de_url(None) is None


def test_el_detector_pide_las_candidatas_por_bt04() -> None:
    fila = _ted()
    _, _, candidatas = _correr(
        [fila], [], {fila["id_externo"]: ReferenciaCruzada(procedimiento=_FICHA_PSCP)}
    )

    assert candidatas.call_args.args[3] == [_FICHA_PSCP]


def test_el_detector_busca_las_candidatas_por_el_expediente_comparable() -> None:
    fila = _ted()
    _, _, candidatas = _correr(
        [fila], [], {fila["id_externo"]: ReferenciaCruzada(expediente="p.a. 23/2026")}
    )

    assert candidatas.call_args.args[1] == ["P.A.23/2026"]


def test_bt22_generico_de_otro_organo_no_empareja() -> None:
    """«01/2026» lo comparten decenas de órganos: BT-22 solo, sin más, es basura."""
    ref = ReferenciaCruzada(expediente="01/2026")
    tenerife = _placsp(
        "01/2026",
        organo_contratacion="Consejo de Administración de Spet, Turismo de Tenerife, S.A.",
        titulo="Servicio de promoción turística en ferias internacionales",
        url=None,
    )
    fila = _ted(
        organo_contratacion="Mesa del Senado",
        titulo="Suministro de licencias de ciberseguridad",
    )

    assert _elegir(fila, ref, [tenerife]) is None


def _diputacio() -> dict[str, Any]:
    """La agregada de ``ted:768929-2026`` (2026-11-09): en catalán y con su valor estimado."""
    return _placsp(
        "placsp_agregadas:11202843:2026/0027291",
        fuente="placsp_agregadas",
        url=None,
        organo_contratacion="Diputació de Barcelona",
        titulo="Servei d'administració dels sistemes de base de la Diputació de la Barcelona",
        valor_estimado=2046661.24,
    )


def _ted_diputacio(valor_estimado: float | None = 2046661.24) -> dict[str, Any]:
    return _ted(
        "ted:768929-2026",
        organo_contratacion="DIPUTACIÓN DE BARCELONA",
        titulo="Servicio de administración de los sistemas de base de la Diputació de Barcelona",
        valor_estimado=valor_estimado,
    )


def test_bt22_en_otro_idioma_empareja_por_el_valor_estimado() -> None:
    """TED publica en castellano lo que la plataforma catalana publica en catalán."""
    ref = ReferenciaCruzada(expediente="2026/0027291")

    assert _elegir(_ted_diputacio(), ref, [_diputacio()]) == (
        "placsp_agregadas:11202843:2026/0027291",
        "expediente:2026/0027291",
    )


@pytest.mark.parametrize("valor_ted", [2046661.25, None, 0.0])
def test_bt22_en_otro_idioma_sin_el_mismo_valor_no_empareja(valor_ted: float | None) -> None:
    """Un céntimo de diferencia, o un aviso sin valor estimado, no confirman nada."""
    ref = ReferenciaCruzada(expediente="2026/0027291")

    assert _elegir(_ted_diputacio(valor_estimado=valor_ted), ref, [_diputacio()]) is None


def test_con_varias_candidatas_el_valor_estimado_no_elige() -> None:
    """«01/2026» lo comparten decenas de órganos: un importe redondo repetido no basta."""
    ref = ReferenciaCruzada(expediente="01/2026")
    tenerife = _placsp(
        "01/2026",
        organo_contratacion="Consejo de Administración de Spet, Turismo de Tenerife, S.A.",
        titulo="Servicio de promoción turística en ferias internacionales",
        url=None,
        valor_estimado=300000.0,
    )
    otro = _placsp(
        "placsp:2:01/2026",
        organo_contratacion="Ayuntamiento de Castrillón",
        titulo="Suministro de mobiliario urbano",
        url=None,
        valor_estimado=120000.0,
    )
    fila = _ted(
        organo_contratacion="Mesa del Senado",
        titulo="Suministro de licencias de ciberseguridad",
        valor_estimado=300000.0,
    )

    assert _elegir(fila, ref, [tenerife, otro]) is None


def test_un_id_evl_distinto_no_se_rescata_por_bt22_de_otro_organo() -> None:
    """Cada discrepancia de ``idEvl`` medida era un falso positivo de BT-22."""
    ref = ReferenciaCruzada(expediente="01/2026", id_evl="OTRO/idEvl==")
    tenerife = _placsp(
        "01/2026",
        organo_contratacion="Consejo de Administración de Spet, Turismo de Tenerife, S.A.",
        titulo="Servicio de promoción turística en ferias internacionales",
    )

    assert _elegir(_ted(organo_contratacion="Mesa del Senado"), ref, [tenerife]) is None


def test_ted_nunca_es_la_canonica() -> None:
    """Aunque otra fila TED comparta referencia, no representa al contrato.

    El caso real: el aviso de licitación y el de adjudicación de TED copian el
    mismo deeplink de PLACSP. La consulta ya excluye TED, pero la regla es de
    dominio y se comprueba también aquí.
    """
    ref = ReferenciaCruzada(id_evl="CEGLc1/kxg/E6P/uLemXRw==")
    otra_ted = _ted("ted:111-2026", url=f"{_DEEPLINK}CEGLc1%2Fkxg%2FE6P%2FuLemXRw%3D%3D")

    assert _elegir(_ted("ted:222-2026"), ref, [otra_ted]) is None
    # Y la propia fila tampoco puede ser su canónica.
    propia = _ted("ted:222-2026", url=f"{_DEEPLINK}CEGLc1%2Fkxg%2FE6P%2FuLemXRw%3D%3D")
    propia["fuente"] = "placsp"
    assert _elegir(_ted("ted:222-2026"), ref, [propia]) is None


def test_placsp_gana_a_pscp_y_el_bulk_cuenta_como_placsp() -> None:
    """PLACSP entra con dos etiquetas; ``_rango_canonico`` solo reconocía una."""
    ref = ReferenciaCruzada(expediente="EXP-7")
    pscp = _placsp("pscp:EXP-7", fuente="pscp", url=None, fecha_publicacion="2020-01-01")
    bulk = _placsp("EXP-7", fuente="bulk_202609", url=None, fecha_publicacion="2026-09-01")

    assert _elegir(_ted(), ref, [pscp, bulk]) == ("EXP-7", "expediente:EXP-7")
    assert _elegir(_ted(), ref, [bulk, pscp]) == ("EXP-7", "expediente:EXP-7")
    assert _es_placsp("placsp") and _es_placsp("bulk_202609")
    assert not _es_placsp("pscp") and not _es_placsp("ted") and not _es_placsp(None)


def test_la_eleccion_no_depende_del_orden_de_las_candidatas() -> None:
    ref = ReferenciaCruzada(expediente="EXP-9")
    a = _placsp("pscp:EXP-9", fuente="pscp", url=None, fecha_publicacion="2026-02-01")
    b = _placsp("galicia_rss:EXP-9", fuente="galicia_rss", url=None, fecha_publicacion="2026-01-01")

    assert _elegir(_ted(), ref, [a, b]) == _elegir(_ted(), ref, [b, a])
    assert _elegir(_ted(), ref, [a, b]) == ("galicia_rss:EXP-9", "expediente:EXP-9")


def test_el_comprador_repetido_de_euskadi_se_colapsa() -> None:
    """Los avisos que vienen de la plataforma vasca traen «X - X»."""
    assert _organo_emparejable("Bomberos Forales de Álava - Bomberos Forales de Álava") == (
        _organo_emparejable("Bomberos Forales de Álava")
    )
    # Un guion que separa dos cosas distintas no se toca.
    assert _organo_emparejable("ADIF - Presidencia") != _organo_emparejable("ADIF")
    assert _organo_emparejable(None) is None


# ---------------------------------------------------------------------------
# El detector con el repositorio doblado
# ---------------------------------------------------------------------------


def _correr(
    filas_ted: list[dict[str, Any]],
    candidatas: list[dict[str, Any]],
    referencias: dict[str, ReferenciaCruzada],
) -> tuple[sd.DedupeResult, list[Any], MagicMock]:
    marcas: list[Any] = []
    with (
        patch.object(sd.dedupe_repo, "filas_por_id", return_value=filas_ted) as filas_por_id,
        patch.object(
            sd.dedupe_repo, "iter_candidatas_por_referencia", return_value=iter(candidatas)
        ) as candidatas_mock,
        patch.object(sd.dedupe_repo, "marcar_duplicados_por_referencia", side_effect=marcas.extend),
        patch.object(sd.dedupe_repo, "republicaciones_de_anuladas", return_value={}),
    ):
        resultado = sd.detect_duplicados_por_referencia(fuente="ted", referencias=referencias)
    filas_por_id.assert_called_once()
    return resultado, marcas, candidatas_mock


def test_el_detector_marca_confirmed_la_fila_ted_contra_la_de_placsp() -> None:
    """``confirmed``: la retira también de la cuota de mercado, que la contaba doble."""
    fila = _ted()
    ref = ReferenciaCruzada(
        expediente="2025/ETSAE0906/00006072E", id_evl="CEGLc1/kxg/E6P/uLemXRw=="
    )

    resultado, marcas, _ = _correr(
        [fila], [_placsp("2025/ETSAE0906/00006072E")], {fila["id_externo"]: ref}
    )

    assert marcas == [
        (
            "ted:533989-2026",
            "2025/ETSAE0906/00006072E",
            "idEvl:CEGLc1/kxg/E6P/uLemXRw==",
            1.0,
            "confirmed",
        )
    ]
    assert (resultado.evaluadas, resultado.confirmados, resultado.pendientes) == (1, 1, 0)


def test_la_fila_ted_resuelta_no_se_marca_detras_de_un_placsp_en_pre() -> None:
    """El caso de producción: PLACSP se quedó en ``PRE`` y TED ya publicó la resolución."""
    fila = _ted(estado="RES")
    ref = ReferenciaCruzada(expediente="2025/ETSAE0906/00006072E")

    resultado, marcas, _ = _correr(
        [fila], [_placsp("2025/ETSAE0906/00006072E", estado="PRE")], {fila["id_externo"]: ref}
    )

    assert marcas == []
    assert resultado.evaluadas == 1


def test_el_detector_pide_solo_las_referencias_de_la_pasada() -> None:
    """El índice se acota a lo que puede emparejar, como en los otros dos detectores."""
    refs = {
        "ted:1": ReferenciaCruzada(expediente="EXP-B", id_evl="evl/2=="),
        "ted:2": ReferenciaCruzada(expediente="EXP-A"),
    }

    _, _, candidatas_mock = _correr([], [], refs)

    candidatas_mock.assert_called_once_with("ted", ["EXP-A", "EXP-B"], ["evl/2=="], [])


def test_sin_referencias_el_detector_no_toca_la_base() -> None:
    with (
        patch.object(sd.dedupe_repo, "filas_por_id") as filas_por_id,
        patch.object(sd.dedupe_repo, "iter_candidatas_por_referencia") as candidatas,
        patch.object(sd.dedupe_repo, "marcar_duplicados_por_referencia") as marcar,
    ):
        resultado = sd.detect_duplicados_por_referencia(
            fuente="ted", referencias={"ted:1": ReferenciaCruzada()}
        )

    assert resultado.evaluadas == 0
    filas_por_id.assert_not_called()
    candidatas.assert_not_called()
    marcar.assert_not_called()


def test_una_fila_ted_sin_gemela_se_evalua_y_no_se_marca() -> None:
    fila = _ted()

    resultado, marcas, _ = _correr(
        [fila], [], {fila["id_externo"]: ReferenciaCruzada(expediente="SIN-GEMELA")}
    )

    assert marcas == []
    assert (resultado.evaluadas, resultado.confirmados) == (1, 0)


# ---------------------------------------------------------------------------
# El SQL del repositorio, capturado en la frontera
# ---------------------------------------------------------------------------


def _normalizar(sql: str) -> str:
    return re.sub(r"\s+", " ", sql).strip()


def _capturar_candidatas(expedientes: list[str], id_evls: list[str]) -> tuple[str, list[Any]]:
    from db.repositories import dedupe as dedupe_repo

    capturado: dict[str, Any] = {}

    def _execute(sql: str, params: Any = None) -> MagicMock:
        capturado["sql"] = sql
        capturado["params"] = list(params) if params is not None else []
        cursor = MagicMock()
        cursor.description = [("id_externo",)]
        cursor.fetchall.return_value = []
        return cursor

    ctx = MagicMock()
    ctx.__enter__.return_value.execute.side_effect = _execute
    with patch("db.repositories.dedupe.connect_read", return_value=ctx):
        assert list(dedupe_repo.iter_candidatas_por_referencia("ted", expedientes, id_evls)) == []
    return capturado["sql"], capturado["params"]


@pytest.mark.parametrize(
    ("expedientes", "id_evls"),
    [(["EXP-1"], ["evl=="]), (["EXP-1"], []), ([], ["evl=="])],
)
def test_las_candidatas_siguen_visibles_y_los_placeholders_cuadran(
    expedientes: list[str], id_evls: list[str]
) -> None:
    """La canónica tiene que quedarse publicada y sin marca de duplicado.

    Si no, esconder la fila TED podía llevarse el contrato entero —la gemela no
    se publica— o cerrar un ciclo de dos filas escondiéndose mutuamente.
    """
    sql, params = _capturar_candidatas(expedientes, id_evls)
    normalizado = _normalizar(sql)

    assert _normalizar(publico_mod._publicable_sql("l")) in normalizado
    assert exclude_duplicados_presentacion_sql("l.id_externo") in normalizado
    assert "l.fuente <> %s" in normalizado
    assert params[0] == "ted"
    assert sql.count("%s") == len(params)
    # Un `%` literal sin duplicar rompería psycopg: los escapes van con chr(37).
    assert "%" not in sql.replace("%s", "")


def test_sin_nada_que_buscar_las_candidatas_no_tocan_la_base() -> None:
    from db.repositories import dedupe as dedupe_repo

    with patch("db.repositories.dedupe.connect_read") as conectar:
        assert list(dedupe_repo.iter_candidatas_por_referencia("ted", [], [])) == []

    conectar.assert_not_called()


# ---------------------------------------------------------------------------
# Enganche en el runner de conectores
# ---------------------------------------------------------------------------


def _post_ingestion(**kwargs: Any) -> MagicMock:
    from scraper.connectors.base import _post_ingestion as post

    with (
        patch("services.entity_resolution.resolve_all_unlinked"),
        patch("services.dedupe.detect_duplicates"),
        patch("services.dedupe.detect_duplicados_por_referencia") as por_referencia,
        patch("services.contract_events.derive_new_events"),
        patch("db.cache_signal.signal_cache_invalidation"),
    ):
        post("ted", **kwargs)
    return por_referencia


def test_el_runner_pasa_las_referencias_al_detector() -> None:
    refs = {"ted:1": ReferenciaCruzada(expediente="EXP-1")}

    por_referencia = _post_ingestion(referencias=refs)

    por_referencia.assert_called_once_with(fuente="ted", referencias=refs)


def test_sin_referencias_el_runner_no_llama_al_detector() -> None:
    assert _post_ingestion().call_count == 0
    assert _post_ingestion(referencias={}).call_count == 0


def test_un_conector_sin_referencias_o_que_falla_al_darlas_no_rompe_nada() -> None:
    from scraper.connectors.base import _referencias_de

    class _SinMetodo:
        source_id = "fake"

    class _QueFalla:
        source_id = "fake"

        def referencias_cruzadas(self) -> dict[str, ReferenciaCruzada]:
            raise RuntimeError("roto")

    assert _referencias_de(_SinMetodo()) == {}
    assert _referencias_de(_QueFalla()) == {}


# ---------------------------------------------------------------------------
# Recorrido real contra Postgres
# ---------------------------------------------------------------------------


@pytest.fixture()
def db(tmp_db):
    db_mod, _ = tmp_db
    return db_mod


def _insertar(c: Any, fila: dict[str, Any], *, importe: float | None = 120000.0) -> None:
    c.execute(
        "INSERT INTO licitaciones (id_externo, titulo, organo_contratacion, cpv, importe, url, "
        " fecha_publicacion, fuente, fecha_extraccion, valor_estimado) "
        "VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s)",
        (
            fila["id_externo"],
            fila["titulo"],
            fila["organo_contratacion"],
            fila["cpv"],
            importe,
            fila.get("url"),
            fila["fecha_publicacion"],
            fila["fuente"],
            fila["fecha_extraccion"],
            fila.get("valor_estimado"),
        ),
    )


def _marca(c: Any, licitacion_id: str) -> tuple[Any, ...] | None:
    fila = c.execute(
        "SELECT canonical_id, status FROM licitaciones_duplicados WHERE licitacion_id = %s",
        (licitacion_id,),
    ).fetchone()
    return tuple(fila) if fila else None


def test_integration_ted_queda_fuera_de_la_metrica_y_la_canonica_es_placsp(db) -> None:
    from db.database import connect, connect_read
    from services.dedupe import detect_duplicados_por_referencia, exclude_duplicados_sql

    placsp = _placsp("2025/ETSAE0906/00006072E")
    ted = _ted(url=placsp["url"])
    with connect() as c:
        _insertar(c, placsp)
        _insertar(c, ted)

    resultado = detect_duplicados_por_referencia(
        fuente="ted",
        referencias={ted["id_externo"]: ReferenciaCruzada(id_evl="CEGLc1/kxg/E6P/uLemXRw==")},
    )

    assert resultado.confirmados == 1
    with connect_read() as c:
        assert _marca(c, ted["id_externo"]) == ("2025/ETSAE0906/00006072E", "confirmed")
        sql = f"SELECT id_externo FROM licitaciones l WHERE {exclude_duplicados_sql()}"  # noqa: S608
        assert {r[0] for r in c.execute(sql).fetchall()} == {"2025/ETSAE0906/00006072E"}

    # Idempotente: reejecutar no reescribe ni duplica nada.
    detect_duplicados_por_referencia(
        fuente="ted",
        referencias={ted["id_externo"]: ReferenciaCruzada(id_evl="CEGLc1/kxg/E6P/uLemXRw==")},
    )
    with connect_read() as c:
        assert c.execute("SELECT COUNT(*) FROM licitaciones_duplicados").fetchone()[0] == 1


def test_integration_el_escape_en_minusculas_tambien_empareja(db) -> None:
    """El prefiltro SQL deshace ``%2f``/``%3d`` igual que ``unquote`` en Python."""
    from db.database import connect, connect_read
    from services.dedupe import detect_duplicados_por_referencia

    placsp = _placsp("EXP-MIN", url=f"{_DEEPLINK}CEGLc1%2fkxg%2fE6P%2fuLemXRw%3d%3d")
    ted = _ted()
    with connect() as c:
        _insertar(c, placsp)
        _insertar(c, ted)

    detect_duplicados_por_referencia(
        fuente="ted",
        referencias={ted["id_externo"]: ReferenciaCruzada(id_evl="CEGLc1/kxg/E6P/uLemXRw==")},
    )

    with connect_read() as c:
        assert _marca(c, ted["id_externo"]) == ("EXP-MIN", "confirmed")


def test_integration_el_expediente_con_otros_espacios_empareja_con_la_agregada(db) -> None:
    """El prefiltro SQL compara el expediente como ``expediente_comparable``."""
    from db.database import connect, connect_read
    from services.dedupe import detect_duplicados_por_referencia

    agregada = _placsp(
        "placsp_agregadas:A13013768:P.A. 23/2026",
        fuente="placsp_agregadas",
        url=None,
        organo_contratacion="Hospital Universitario La Paz",
    )
    ted = _ted(organo_contratacion="Servicio Madrileño de Salud - Hospital Universitario La Paz")
    with connect() as c:
        _insertar(c, agregada)
        _insertar(c, ted)

    detect_duplicados_por_referencia(
        fuente="ted", referencias={ted["id_externo"]: ReferenciaCruzada(expediente="P.A.23/2026")}
    )

    with connect_read() as c:
        assert _marca(c, ted["id_externo"]) == (
            "placsp_agregadas:A13013768:P.A. 23/2026",
            "confirmed",
        )


def test_integration_el_prefiltro_trae_la_agregada_sin_su_codigo_de_entidad(db) -> None:
    """El SQL tiene que dejar pasar ``8379_0005-…`` para un BT-22 ``0005-…``."""
    from db.database import connect, connect_read
    from services.dedupe import detect_duplicados_por_referencia

    agregada = _placsp(
        "placsp_agregadas:S7138185I:8379_0005-CP01-2026-000095",
        fuente="placsp_agregadas",
        url=None,
        organo_contratacion="el Director General de Telecomunicaciones y Digitalización",
    )
    ted = _ted(organo_contratacion="Dirección General de Telecomunicaciones y Digitalización")
    with connect() as c:
        _insertar(c, agregada)
        _insertar(c, ted)

    detect_duplicados_por_referencia(
        fuente="ted",
        referencias={ted["id_externo"]: ReferenciaCruzada(expediente="0005-CP01-2026-000095")},
    )

    with connect_read() as c:
        assert _marca(c, ted["id_externo"]) == (agregada["id_externo"], "confirmed")


def test_integration_el_valor_estimado_empareja_la_agregada_en_otro_idioma(db) -> None:
    """Las candidatas traen ``valor_estimado``: sin él el SQL dejaría la regla muda."""
    from db.database import connect, connect_read
    from services.dedupe import detect_duplicados_por_referencia

    agregada, ted = _diputacio(), _ted_diputacio()
    with connect() as c:
        _insertar(c, agregada)
        _insertar(c, ted)

    detect_duplicados_por_referencia(
        fuente="ted", referencias={ted["id_externo"]: ReferenciaCruzada(expediente="2026/0027291")}
    )

    with connect_read() as c:
        assert _marca(c, ted["id_externo"]) == (agregada["id_externo"], "confirmed")


def test_integration_el_prefiltro_trae_la_ficha_catalana_por_bt04(db) -> None:
    """El SQL tiene que dejar pasar la fila cuya URL lleva la ficha que cita BT-04."""
    from db.database import connect, connect_read
    from services.dedupe import detect_duplicados_por_referencia

    pscp = _placsp(f"pscp:{_FICHA_PSCP}:CO.04.2025", fuente="pscp", url=_URL_FICHA)
    ted = _ted()
    with connect() as c:
        _insertar(c, pscp)
        _insertar(c, ted)

    detect_duplicados_por_referencia(
        fuente="ted",
        referencias={ted["id_externo"]: ReferenciaCruzada(procedimiento=_FICHA_PSCP)},
    )

    with connect_read() as c:
        assert _marca(c, ted["id_externo"]) == (pscp["id_externo"], "confirmed")


def test_integration_no_se_esconde_ted_tras_una_gemela_que_no_se_publica(db) -> None:
    """Sin importe ni descripción la gemela no supera el umbral de sustancia."""
    from db.database import connect, connect_read
    from services.dedupe import detect_duplicados_por_referencia

    placsp = _placsp("EXP-POBRE")
    ted = _ted()
    with connect() as c:
        _insertar(c, placsp, importe=None)
        _insertar(c, ted)

    detect_duplicados_por_referencia(
        fuente="ted", referencias={ted["id_externo"]: ReferenciaCruzada(expediente="EXP-POBRE")}
    )

    with connect_read() as c:
        assert _marca(c, ted["id_externo"]) is None


def test_integration_una_gemela_ya_escondida_no_puede_ser_canonica(db) -> None:
    """Si la gemela ya está marcada, las dos quedarían escondidas: ciclo."""
    from db.database import connect, connect_read
    from services.dedupe import detect_duplicados_por_referencia

    placsp = _placsp("EXP-CICLO")
    ted = _ted()
    with connect() as c:
        _insertar(c, placsp)
        _insertar(c, ted)
        c.execute(
            "INSERT INTO licitaciones_duplicados (licitacion_id, canonical_id, clave_match, "
            " confianza, status) VALUES (%s, %s, 'republicacion', 0.8, 'pending')",
            ("EXP-CICLO", ted["id_externo"]),
        )

    detect_duplicados_por_referencia(
        fuente="ted", referencias={ted["id_externo"]: ReferenciaCruzada(expediente="EXP-CICLO")}
    )

    with connect_read() as c:
        assert _marca(c, ted["id_externo"]) is None


def test_integration_promueve_la_marca_pendiente_y_respeta_la_rechazada(db) -> None:
    from db.database import connect, connect_read
    from db.repositories.dedupe import resolver_pendiente
    from services.dedupe import detect_duplicados_por_referencia

    placsp = _placsp("EXP-P")
    ted_pendiente = _ted("ted:1-2026")
    ted_rechazada = _ted("ted:2-2026")
    otra_ted = _ted("ted:0-2026", fecha_publicacion="2026-09-01")
    with connect() as c:
        for fila in (placsp, ted_pendiente, ted_rechazada, otra_ted):
            _insertar(c, fila)
        for dup in ("ted:1-2026", "ted:2-2026"):
            c.execute(
                "INSERT INTO licitaciones_duplicados (licitacion_id, canonical_id, clave_match, "
                " confianza, status) VALUES (%s, 'ted:0-2026', 'republicacion', 0.8, 'pending')",
                (dup,),
            )
    assert resolver_pendiente("ted:2-2026", accept=False, resolved_by="revisor")

    ref = ReferenciaCruzada(expediente="EXP-P")
    detect_duplicados_por_referencia(
        fuente="ted", referencias={"ted:1-2026": ref, "ted:2-2026": ref}
    )

    with connect_read() as c:
        assert _marca(c, "ted:1-2026") == ("EXP-P", "confirmed")
        assert _marca(c, "ted:2-2026") == ("ted:0-2026", "rejected")


def test_integration_el_marcado_no_reescribe_lo_confirmado_ni_lo_resuelto(db) -> None:
    """La primera evidencia fuerte sigue mandando, la decidiera quien la decidiera."""
    from db.database import connect, connect_read
    from db.repositories.dedupe import marcar_duplicados_por_referencia

    cuando = "2026-12-01T00:00:00+00:00"
    marcas = [
        # (licitación, status, resolved_at, resolved_by)
        ("ted:1-2026", "confirmed", cuando, "revisor"),
        ("ted:2-2026", "confirmed", None, None),
        ("ted:3-2026", "confirmed", cuando, "auto:regla"),
        ("ted:4-2026", "pending", cuando, "revisor"),
    ]
    with connect() as c:
        for fila in (_placsp("EXP-1"), _placsp("EXP-OTRA"), *(_ted(m[0]) for m in marcas)):
            _insertar(c, fila)
        for dup, status, resuelta, por in marcas:
            c.execute(
                "INSERT INTO licitaciones_duplicados (licitacion_id, canonical_id, clave_match, "
                " confianza, status, resolved_at, resolved_by) "
                "VALUES (%s, 'EXP-OTRA', 'x', 0.8, %s, %s, %s)",
                (dup, status, resuelta, por),
            )

    marcar_duplicados_por_referencia([(m[0], "EXP-1", "k", 1.0, "confirmed") for m in marcas])

    with connect_read() as c:
        filas = c.execute(
            "SELECT licitacion_id, canonical_id, status, resolved_at, resolved_by "
            "FROM licitaciones_duplicados ORDER BY licitacion_id"
        ).fetchall()
    assert [tuple(f) for f in filas] == [(m[0], "EXP-OTRA", *m[1:]) for m in marcas]


def test_integration_se_retiran_solo_las_marcas_automaticas_que_tapan_una_licitacion(db) -> None:
    from db.database import connect, connect_read
    from db.repositories.dedupe import (
        marcas_que_tapan_una_licitacion,
        retirar_marcas_que_tapan_una_licitacion,
    )

    filas = [
        _placsp("EXP-PRE"),  # anuncio previo: canónica de las tres primeras marcas
        _placsp("EXP-PUB", fuente="pscp"),
        _placsp("placsp_consultas:L01:1/2026", fuente="placsp_consultas"),
        _ted("ted:1-2026"),  # licitación tras el previo, automática: se retira
        _ted("ted:2-2026"),  # licitación tras el previo, decidida por un humano: se queda
        _ted("ted:3-2026"),  # tras una licitación: no tapa nada
        _ted("ted:4-2026"),  # anuncio tras el previo: no tapa nada
        _ted("ted:5-2026"),  # licitación tras una consulta anulada: se retira
    ]
    with connect() as c:
        for fila in filas:
            _insertar(c, fila)
        c.execute("UPDATE licitaciones SET estado = 'PUB'")
        c.execute(
            "UPDATE licitaciones SET estado = 'PRE' WHERE id_externo IN ('EXP-PRE', 'ted:4-2026')"
        )
        c.execute("UPDATE licitaciones SET estado = 'ANUL' WHERE fuente = 'placsp_consultas'")
        for dup, canonica, resuelta in (
            # Escrita cuando ted:1 era también un anuncio (el caso que deja el detector).
            ("ted:1-2026", "EXP-PRE", None),
            ("ted:2-2026", "EXP-PRE", "2026-11-01T00:00:00+00:00"),
            ("ted:3-2026", "EXP-PUB", None),
            ("ted:4-2026", "EXP-PRE", None),
            ("ted:5-2026", "placsp_consultas:L01:1/2026", None),
        ):
            c.execute(
                "INSERT INTO licitaciones_duplicados (licitacion_id, canonical_id, clave_match, "
                " confianza, status, resolved_at) VALUES (%s, %s, 'x', 1.0, 'confirmed', %s)",
                (dup, canonica, resuelta),
            )

    encontradas = [m["licitacion_id"] for m in marcas_que_tapan_una_licitacion()]

    assert encontradas == ["ted:1-2026", "ted:5-2026"]
    assert retirar_marcas_que_tapan_una_licitacion() == 2
    with connect_read() as c:
        assert _marca(c, "ted:1-2026") is None
        assert _marca(c, "ted:5-2026") is None
        assert _marca(c, "ted:2-2026") == ("EXP-PRE", "confirmed")
        assert _marca(c, "ted:3-2026") == ("EXP-PUB", "confirmed")
        assert _marca(c, "ted:4-2026") == ("EXP-PRE", "confirmed")
    assert marcas_que_tapan_una_licitacion() == []


def test_integration_de_cada_par_reciproco_queda_la_marca_que_sigue_el_orden_de_canonica(
    db,
) -> None:
    """Dos marcas inversas escondían las dos filas (716 pares el 2026-12-26)."""
    from db.database import connect, connect_read
    from db.repositories.dedupe import retirar_marcas_reciprocas

    # Mismo rango de fuente: gana la publicación más antigua, la de «-A».
    filas = [
        _placsp(f"{prefijo}-{lado}", fuente=fuente, fecha_publicacion=fecha)
        for prefijo in ("auto", "mixto", "humano", "rechazo", "suelta")
        for lado, fuente, fecha in (
            ("A", "placsp_agregadas", "2026-11-01"),
            ("B", "pscp", "2026-11-02"),
        )
    ]
    with connect() as c:
        for fila in filas:
            _insertar(c, fila)
        for dup, canonica, status, resuelta in (
            # Las dos automáticas: queda la que esconde a B.
            ("auto-A", "auto-B", "confirmed", None),
            ("auto-B", "auto-A", "confirmed", None),
            # Las métricas solo excluyen confirmed: queda esa, aunque esconda a A.
            ("mixto-A", "mixto-B", "confirmed", None),
            ("mixto-B", "mixto-A", "pending", None),
            # Un humano escondió a A, contra el orden: manda su decisión.
            ("humano-A", "humano-B", "confirmed", "2026-12-01T00:00:00+00:00"),
            ("humano-B", "humano-A", "pending", None),
            # La inversa está rechazada: no esconde nada, el par no es recíproco.
            ("rechazo-A", "rechazo-B", "pending", None),
            ("rechazo-B", "rechazo-A", "rejected", "2026-12-01T00:00:00+00:00"),
            ("suelta-A", "suelta-B", "confirmed", None),
        ):
            c.execute(
                "INSERT INTO licitaciones_duplicados (licitacion_id, canonical_id, clave_match, "
                " confianza, status, resolved_at) VALUES (%s, %s, 'x', 1.0, %s, %s)",
                (dup, canonica, status, resuelta),
            )

    assert retirar_marcas_reciprocas() == 3
    assert retirar_marcas_reciprocas() == 0
    with connect_read() as c:
        assert _marca(c, "auto-A") is None
        assert _marca(c, "auto-B") == ("auto-A", "confirmed")
        assert _marca(c, "mixto-A") == ("mixto-B", "confirmed")
        assert _marca(c, "mixto-B") is None
        assert _marca(c, "humano-A") == ("humano-B", "confirmed")
        assert _marca(c, "humano-B") is None
        assert _marca(c, "rechazo-A") == ("rechazo-B", "pending")
        assert _marca(c, "rechazo-B") == ("rechazo-A", "rejected")
        assert _marca(c, "suelta-A") == ("suelta-B", "confirmed")


def test_integration_se_deshacen_solo_los_rechazos_de_quien_se_indica(db) -> None:
    from db.database import connect, connect_read
    from db.repositories.dedupe import borrar_marcas_rechazadas_por, marcas_rechazadas_por

    with connect() as c:
        for fila in (_placsp("EXP-1"), _ted("ted:1-2026"), _ted("ted:2-2026")):
            _insertar(c, fila)
        for dup, quien in (("ted:1-2026", "script"), ("ted:2-2026", "revisor")):
            c.execute(
                "INSERT INTO licitaciones_duplicados (licitacion_id, canonical_id, clave_match, "
                " confianza, status, resolved_by) VALUES (%s, 'EXP-1', 'x', 1.0, 'rejected', %s)",
                (dup, quien),
            )

    assert marcas_rechazadas_por("script") == ["ted:1-2026"]
    assert borrar_marcas_rechazadas_por("script") == 1
    with connect_read() as c:
        assert _marca(c, "ted:1-2026") is None
        assert _marca(c, "ted:2-2026") == ("EXP-1", "rejected")


@pytest.mark.parametrize(
    ("valor", "esperado"),
    [(1234.567, 1234.57), (1, 1.0), (0, None), (-5.0, None), ("1000", None), (None, None)],
)
def test_el_valor_estimado_que_desempata_es_positivo_y_va_en_centimos(
    valor: object, esperado: float | None
) -> None:
    """Dos gemelas casan por valor si coinciden al céntimo; un cero no es un valor."""
    assert sd._valor_estimado({"valor_estimado": valor}) == esperado


def test_el_informe_de_una_pasada_lleva_sus_cuatro_cifras() -> None:
    """Es lo que escribe el log de cada detector y lee quien mira la pasada."""
    resultado = sd.DedupeResult(fuente="ted", evaluadas=5, confirmados=2, pendientes=1)

    assert resultado.as_dict() == {
        "fuente": "ted",
        "evaluadas": 5,
        "confirmados": 2,
        "pendientes": 1,
    }
