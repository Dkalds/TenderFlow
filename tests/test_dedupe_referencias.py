"""Dedupe por referencia explícita: TED frente a la plataforma del comprador.

Empareja por lo que el propio aviso TED publica del expediente original: el ``idEvl``
del deeplink de PLACSP, BT-22 (número de expediente) y BT-04 (ficha catalana). Los
casos salen de datos reales. Los que emparejan se prueban con el repositorio en memoria
y contra Postgres, donde el prefiltro SQL tiene que dejarlos pasar.
"""

from __future__ import annotations

from typing import Any

import pytest

import services.dedupe as sd
from db.database import connect, connect_read
from db.repositories import dedupe as dedupe_repo
from db.sql_fragments import exclude_duplicados_sql
from scraper.connectors.base import _referencias_de
from services.dedupe import (
    ReferenciaCruzada,
    _organo_emparejable,
    detect_duplicados_por_referencia,
    id_evl_de_url,
)
from tests.dedupe_comun import RepoEnMemoria, marcar, marcas, sembrar

_DEEPLINK = "https://contrataciondelestado.es/wps/poc?uri=deeplink:detalle_licitacion&idEvl="
_EVL = "CEGLc1/kxg/E6P/uLemXRw=="
_URL_EVL = f"{_DEEPLINK}CEGLc1%2Fkxg%2FE6P%2FuLemXRw%3D%3D"
_FICHA_PSCP = "df345a38-27da-4e29-b988-94b237a04de5"
_URL_FICHA = f"https://contractaciopublica.cat/ca/detall-publicacio/{_FICHA_PSCP}/300876733"


def _fila(id_externo: str, fuente: str, **campos: Any) -> dict[str, Any]:
    return {
        "id_externo": id_externo,
        "fuente": fuente,
        "organo_contratacion": "Jefatura de Asuntos Económicos del Mando de Apoyo Logístico",
        "titulo": "Suministro de licencias de software de gestión documental",
        "cpv": "48000000",
        "url": None,
        "estado": "PUB",
        "fecha_publicacion": "2026-09-08",
        "fecha_extraccion": "2026-09-24T10:00:00+00:00",
        "fecha_limite": None,
        **campos,
    }


def _placsp(id_externo: str, **campos: Any) -> dict[str, Any]:
    return _fila(id_externo, "placsp", **campos)


def _agregada(expediente: str, **campos: Any) -> dict[str, Any]:
    return _fila(f"placsp_agregadas:{expediente}", "placsp_agregadas", **campos)


def _ted(id_externo: str = "ted:533989-2026", **campos: Any) -> dict[str, Any]:
    return _fila(id_externo, "ted", **{"fecha_publicacion": "2026-09-12", **campos})


# ── Leer las referencias ────────────────────────────────────────────────────


@pytest.mark.parametrize(
    ("url", "id_evl"),
    [
        (_URL_EVL, _EVL),
        # PLACSP escribe ``%2F`` y el aviso TED que lo copia a veces ``%2f``.
        (f"{_DEEPLINK}CEGLc1%2fkxg%2fE6P%2fuLemXRw%3d%3d", _EVL),
        (f"{_DEEPLINK}{_EVL}", _EVL),
        # ``+`` es un carácter del base64, no un espacio.
        (f"{_DEEPLINK}wRGD%2BGZ", "wRGD+GZ"),
        (f"{_DEEPLINK}wRGD+GZ", "wRGD+GZ"),
        # El nombre del parámetro no distingue mayúsculas; el fragmento no cuenta.
        ("https://x.es/poc?IDEVL=abc%3D#frag", "abc="),
        ("https://ted.europa.eu/es/notice/371218-2026/pdf", None),
        ("https://contractaciopublica.cat/ca/perfils/detall/12628397", None),
        (_DEEPLINK, None),
        (None, None),
    ],
)
def test_id_evl_de_url(url: str | None, id_evl: str | None) -> None:
    assert id_evl_de_url(url) == id_evl


def test_uuid_ficha_de_url() -> None:
    assert sd.uuid_ficha_de_url(_URL_FICHA) == _FICHA_PSCP
    assert sd.uuid_ficha_de_url("https://contractaciopublica.cat/ca/perfils/detall/1") is None
    assert sd.uuid_ficha_de_url(None) is None


def test_el_comprador_repetido_de_euskadi_se_colapsa() -> None:
    """Los avisos que vienen de la plataforma vasca traen «X - X»."""
    assert _organo_emparejable("Bomberos Forales de Álava - Bomberos Forales de Álava") == (
        _organo_emparejable("Bomberos Forales de Álava")
    )
    # Un guion que separa dos cosas distintas no se toca.
    assert _organo_emparejable("ADIF - Presidencia") != _organo_emparejable("ADIF")
    assert _organo_emparejable(None) is None


@pytest.mark.parametrize(
    ("valor", "esperado"),
    [(1234.567, 1234.57), (1, 1.0), (0, None), (-5.0, None), ("1000", None), (None, None)],
)
def test_el_valor_estimado_que_desempata_es_positivo_y_va_en_centimos(
    valor: object, esperado: float | None
) -> None:
    assert sd._valor_estimado({"valor_estimado": valor}) == esperado


def test_un_conector_sin_referencias_o_que_falla_al_darlas_no_rompe_nada() -> None:
    class _SinMetodo:
        source_id = "fake"

    class _QueFalla(_SinMetodo):
        def referencias_cruzadas(self) -> dict[str, ReferenciaCruzada]:
            raise RuntimeError("roto")

    assert _referencias_de(_SinMetodo()) == {}
    assert _referencias_de(_QueFalla()) == {}


# ── Qué pareja se elige ─────────────────────────────────────────────────────

_LA_PAZ_TED = "Servicio Madrileño de Salud - Hospital Universitario La Paz"
_LA_PAZ = _agregada(
    "A13013768:P.A. 23/2026",
    organo_contratacion="Hospital Universitario La Paz",
    titulo="Servicios de análisis, operación, soporte y mantenimiento de sistemas de información",
)
_DIPUTACIO = _agregada(
    "11202843:2026/0027291",
    organo_contratacion="Diputació de Barcelona",
    titulo="Servei d'administració dels sistemes de base de la Diputació de la Barcelona",
    valor_estimado=2046661.24,
)
_TED_DIPUTACIO = _ted(
    "ted:768929-2026",
    organo_contratacion="DIPUTACIÓN DE BARCELONA",
    titulo="Servicio de administración de los sistemas de base de la Diputació de Barcelona",
    valor_estimado=2046661.24,
)
_TENERIFE = _placsp(
    "01/2026",
    organo_contratacion="Consejo de Administración de Spet, Turismo de Tenerife, S.A.",
    titulo="Servicio de promoción turística en ferias internacionales",
    valor_estimado=300000.0,
)
_SENADO = _ted(
    organo_contratacion="Mesa del Senado", titulo="Suministro de licencias de ciberseguridad"
)
# Galicia numera la agregada ``PcPG/…`` y solo deja en su título el número que va al DOUE.
_AMTEGA = _agregada(
    "215:PcPG/2026/829809",
    organo_contratacion="Axencia para a Modernización Tecnolóxica de Galicia",
    titulo="AMT-2027-0020: Servizo de soporte da plataforma",
    valor_estimado=911569.19,
)
_TED_AMTEGA = _ted(
    "ted:855485-2026",
    organo_contratacion="Agencia para la Modernización Tecnológica de Galicia",
    titulo="Servicio de soporte de la plataforma",
    valor_estimado=911569.20,
)
_MISMO_TITULO = _agregada("16317:40/27", valor_estimado=965700.0)
_TED_MISMO_TITULO = _ted(valor_estimado=965700.0)
# Navarra no pone número en el aviso, y resume el título en su plataforma.
_NAVARRA = _agregada(
    "S3100003G:1000_ELECC/01/2027",
    titulo="Captura de los datos de las mesas electorales y difusión de resultados",
    valor_estimado=965700.0,
    fecha_limite="2027-01-29T11:00:00+00:00",
)
_TED_NAVARRA = _ted(
    "ted:882804-2026",
    titulo="Captura de los datos de las mesas y difusión de resultados provisionales y definitivos",
    valor_estimado=965700.0,
    fecha_limite="2027-01-29",
)
_OTRO = "Contrato que en la otra plataforma se titula distinto"
_SIN_BT22 = ReferenciaCruzada(procedimiento="0b7d3a52-6c1f-4d0e-9a55-1f2e3d4c5b6a")

_EMPAREJAN = [
    # Identifica el expediente sin ambigüedad: ni el órgano ni el título hacen falta.
    pytest.param(
        _ted(organo_contratacion="Ministerio de Defensa", titulo="Otro título"),
        ReferenciaCruzada(id_evl=_EVL, expediente="OTRO"),
        [_placsp("EXP-EVL", url=_URL_EVL)],
        f"idEvl:{_EVL}",
        id="id-evl",
    ),
    pytest.param(
        _ted(),
        ReferenciaCruzada(id_evl=_EVL),
        [_placsp("EXP-MIN", url=f"{_DEEPLINK}CEGLc1%2fkxg%2fE6P%2fuLemXRw%3d%3d")],
        f"idEvl:{_EVL}",
        id="id-evl-con-el-escape-en-minusculas",
    ),
    pytest.param(
        _ted(titulo="Título que TED reescribió"),
        ReferenciaCruzada(expediente="2025/ETSAE0906/00006072E"),
        [_placsp("2025/ETSAE0906/00006072E")],
        "expediente:2025/ETSAE0906/00006072E",
        id="bt22-y-el-mismo-organo",
    ),
    pytest.param(
        _ted(organo_contratacion="Administrador de Infraestructuras Ferroviarias"),
        ReferenciaCruzada(expediente="3.26/27506.0027"),
        [_placsp("3.26/27506.0027", organo_contratacion="ADIF - Presidencia")],
        "expediente:3.26/27506.0027",
        id="bt22-y-el-mismo-titulo",
    ),
    pytest.param(
        _ted(organo_contratacion=_LA_PAZ_TED, titulo="SERVICIOS DE ANALISIS PARA EL HOSPITAL"),
        ReferenciaCruzada(expediente="P.A.23/2026"),
        [_LA_PAZ],
        "expediente:P.A.23/2026",
        id="bt22-con-otros-espacios-y-el-organo-con-su-dependencia",
    ),
    # Madrid publica ``8379_0005-…`` en la sindicación 1044 y el DOUE ``0005-…``.
    pytest.param(
        _ted(
            organo_contratacion="Dirección General de Telecomunicaciones y Digitalización",
        ),
        ReferenciaCruzada(expediente="0005-CP01-2026-000095"),
        [
            _agregada(
                "S7138185I:8379_0005-CP01-2026-000095",
                organo_contratacion="el Director General de Telecomunicaciones y Digitalización",
            )
        ],
        "expediente:0005-CP01-2026-000095",
        id="bt22-sin-el-codigo-de-entidad-de-la-agregada",
    ),
    # TED publica en castellano lo que la plataforma publica en catalán.
    pytest.param(
        _TED_DIPUTACIO,
        ReferenciaCruzada(expediente="2026/0027291"),
        [_DIPUTACIO],
        "expediente:2026/0027291",
        id="bt22-en-otro-idioma-por-el-valor-estimado",
    ),
    pytest.param(
        _ted(),
        ReferenciaCruzada(procedimiento=_FICHA_PSCP),
        [
            _fila(
                f"pscp:{_FICHA_PSCP}:CO.04.2025",
                "pscp",
                url=_URL_FICHA,
                organo_contratacion="Otro nombre del órgano",
                titulo="Subministrament de llicències de programari",
            )
        ],
        f"procedimiento:{_FICHA_PSCP}",
        id="bt04-con-la-ficha-catalana",
    ),
    # La primera candidata es la canónica: PLACSP, también por el bulk, y luego la antigua.
    pytest.param(
        _ted(),
        ReferenciaCruzada(expediente="EXP-7"),
        [
            _fila("EXP-7", "bulk_202609", fecha_publicacion="2026-09-01"),
            _fila("pscp:EXP-7", "pscp", fecha_publicacion="2020-01-01"),
        ],
        "expediente:EXP-7",
        id="placsp-gana-a-pscp",
    ),
    pytest.param(
        _ted(),
        ReferenciaCruzada(expediente="EXP-9"),
        [
            _fila("galicia_rss:EXP-9", "galicia_rss", fecha_publicacion="2026-01-01"),
            _fila("pscp:EXP-9", "pscp", fecha_publicacion="2026-02-01"),
        ],
        "expediente:EXP-9",
        id="entre-iguales-la-mas-antigua",
    ),
    # El comprador numera distinto en cada sitio: mismo valor y un número dentro del otro.
    pytest.param(
        _TED_AMTEGA,
        ReferenciaCruzada(expediente="AMT-2027-0020"),
        [_AMTEGA],
        "valor_estimado:911569",
        id="valor-y-bt22-en-el-titulo-de-la-gemela-a-un-centimo",
    ),
    pytest.param(
        {**_SENADO, "valor_estimado": 300000.0},
        ReferenciaCruzada(expediente="PA SUM 47/2025 (A/SUM-045308/2025)"),
        [
            _agregada("A13048312:A/SUM-045308/2025", titulo=_OTRO, valor_estimado=300000.0),
            # El valor redondo lo lleva también un contrato que no tiene nada que ver.
            _TENERIFE,
        ],
        "valor_estimado:300000",
        id="valor-y-el-expediente-dentro-del-bt22",
    ),
    pytest.param(
        {**_SENADO, "valor_estimado": 300000.0},
        ReferenciaCruzada(expediente="CONTR 2026 28355"),
        [_agregada("ADA:CONTR 2026 0000028355", titulo=_OTRO, valor_estimado=300000.0)],
        "valor_estimado:300000",
        id="valor-y-bt22-sin-los-ceros",
    ),
    pytest.param(
        _ted(titulo="Suministro de licencias (CONTR 2026 0000248938)", valor_estimado=300000.0),
        ReferenciaCruzada(expediente="0000042/2026"),
        [_agregada("SAS:CONTR 2026 0000248938", titulo=_OTRO, valor_estimado=300000.0)],
        "valor_estimado:300000",
        id="valor-y-el-expediente-en-el-titulo-del-aviso",
    ),
    pytest.param(
        _TED_MISMO_TITULO,
        _SIN_BT22,
        [_MISMO_TITULO],
        "valor_estimado:965700",
        id="valor-y-el-mismo-titulo-sin-bt22",
    ),
    # Una adjudicación llega con su expediente ya resuelto.
    pytest.param(
        {**_TED_MISMO_TITULO, "estado": "RES"},
        _SIN_BT22,
        [{**_MISMO_TITULO, "estado": "RES"}],
        "valor_estimado:965700",
        id="valor-y-el-mismo-titulo-las-dos-cerradas",
    ),
    pytest.param(
        _TED_NAVARRA,
        _SIN_BT22,
        [_NAVARRA],
        "valor_estimado:965700",
        id="valor-organo-y-plazo-si-el-aviso-no-trae-numero",
    ),
    # 576929-2026: la agregada de Navarra no trae plazo, y escribe el órgano con sus siglas.
    pytest.param(
        {**_TED_MISMO_TITULO, "fecha_limite": "2026-10-05"},
        ReferenciaCruzada(expediente="NSV-44"),
        [{**_MISMO_TITULO, "organo_contratacion": "Navarra de Suelo y Vivienda (NASUVINSA)"}],
        "valor_estimado:965700",
        id="valor-y-titulo-si-la-gemela-no-trae-plazo",
    ),
    # TED no cierra sus convocatorias: la gemela adjudicada conserva el plazo del aviso.
    pytest.param(
        {**_TED_AMTEGA, "fecha_limite": "2026-10-20"},
        ReferenciaCruzada(expediente="AMT-2027-0020"),
        [{**_AMTEGA, "estado": "RES", "fecha_limite": "2026-10-20T14:00:00+00:00"}],
        "valor_estimado:911569",
        id="valor-y-numero-con-la-gemela-ya-cerrada",
    ),
]

_NO_EMPAREJAN = [
    pytest.param(
        _ted(organo_contratacion=_LA_PAZ_TED),
        ReferenciaCruzada(expediente="P.A.24/2026"),
        [_LA_PAZ],
        id="el-tramo-del-organo-con-otro-expediente",
    ),
    # En el feed principal ``26_07`` es el expediente entero, no ``26_`` + ``07``.
    pytest.param(
        _ted(),
        ReferenciaCruzada(expediente="07"),
        [_placsp("placsp:1234:26_07")],
        id="codigo-de-entidad-fuera-de-las-agregadas",
    ),
    pytest.param(
        _ted(),
        ReferenciaCruzada(procedimiento=_FICHA_PSCP),
        [_placsp("EXP-1")],
        id="bt04-que-ninguna-ficha-lleva",
    ),
    # «01/2026» lo comparten decenas de órganos.
    pytest.param(_SENADO, ReferenciaCruzada(expediente="01/2026"), [_TENERIFE], id="bt22-generico"),
    *(
        pytest.param(
            {**_TED_DIPUTACIO, "valor_estimado": valor},
            ReferenciaCruzada(expediente="2026/0027291"),
            [_DIPUTACIO],
            id=f"en-otro-idioma-con-valor-{valor}",
        )
        for valor in (2046661.25, None, 0.0)
    ),
    # Un importe redondo repetido no basta para elegir entre varias.
    pytest.param(
        {**_SENADO, "valor_estimado": 300000.0},
        ReferenciaCruzada(expediente="01/2026"),
        [
            _TENERIFE,
            _placsp(
                "placsp:2:01/2026",
                organo_contratacion="Ayuntamiento de Castrillón",
                titulo="Suministro de mobiliario urbano",
                valor_estimado=120000.0,
            ),
        ],
        id="el-valor-no-elige-entre-varias",
    ),
    pytest.param(
        _SENADO,
        ReferenciaCruzada(expediente="01/2026", id_evl="OTRO/idEvl=="),
        [{**_TENERIFE, "url": _URL_EVL}],
        id="un-id-evl-distinto-no-se-rescata-por-bt22",
    ),
    # El aviso de licitación y el de adjudicación de TED copian el mismo deeplink.
    pytest.param(
        _ted("ted:222-2026"),
        ReferenciaCruzada(id_evl=_EVL),
        [_ted("ted:111-2026", url=_URL_EVL), _placsp("ted:222-2026", url=_URL_EVL)],
        id="ni-otra-ted-ni-la-propia-fila",
    ),
    # 808129-2026: el mismo órgano licitó dos contratos por el mismo importe.
    pytest.param(
        {**_TED_AMTEGA, "organo_contratacion": _AMTEGA["organo_contratacion"]},
        ReferenciaCruzada(expediente="AMT-2027-0004"),
        [_AMTEGA],
        id="mismo-organo-y-valor-con-otro-numero",
    ),
    pytest.param(
        {**_SENADO, "valor_estimado": 300000.0},
        ReferenciaCruzada(expediente="01/2026"),
        [_agregada("SPET:SER/01/2026", titulo=_OTRO, valor_estimado=300000.0)],
        id="valor-y-un-bt22-generico-dentro-del-expediente",
    ),
    pytest.param(
        {**_TED_AMTEGA, "fecha_limite": "2026-10-20"},
        ReferenciaCruzada(expediente="SER/12/2026 BIS"),
        [
            _agregada(
                "SPET:SER/12/2026",
                estado="ANUL",
                valor_estimado=911569.2,
                fecha_limite="2026-09-20",
            )
        ],
        id="valor-y-numero-de-la-anulada-que-relanza",
    ),
    # Dos expedientes con ese mismo número, de otros órganos, ya decían que no identifica.
    pytest.param(
        {**_SENADO, "valor_estimado": 300000.0},
        ReferenciaCruzada(expediente="EXP 12/2026"),
        [
            _agregada(f"{organo}:{numero}", titulo=_OTRO, valor_estimado=300000.0)
            for organo, numero in (
                ("A", "EXP 12/2026"),
                ("B", "EXP 12/2026"),
                ("C", "EXP-012/2026"),
            )
        ],
        id="valor-y-numero-que-llevan-varios-organos",
    ),
    pytest.param(
        {**_TED_MISMO_TITULO, "fecha_limite": "2026-10-20"},
        ReferenciaCruzada(expediente="2026/44"),
        [{**_MISMO_TITULO, "organo_contratacion": "Otro órgano", "fecha_limite": "2026-10-21"}],
        id="valor-y-titulo-de-otro-organo-con-otro-plazo",
    ),
    pytest.param(
        {**_TED_MISMO_TITULO, "titulo": "Servicio de soporte de la red corporativa"},
        ReferenciaCruzada(expediente="ACUERDO MARCO"),
        [{**_MISMO_TITULO, "titulo": "Acuerdo marco de suministro de equipos"}],
        id="valor-y-un-numero-que-son-solo-palabras",
    ),
    *(
        pytest.param(_TED_MISMO_TITULO, referencia, candidatas, id=f"valor-y-titulo-{caso}")
        for caso, referencia, candidatas in (
            ("de-otro-valor", _SIN_BT22, [{**_MISMO_TITULO, "valor_estimado": 965702.0}]),
            (
                "de-la-renovacion-anual",
                _SIN_BT22,
                [{**_MISMO_TITULO, "fecha_publicacion": "2025-09-08"}],
            ),
            ("de-una-gemela-sin-fecha", _SIN_BT22, [{**_MISMO_TITULO, "fecha_publicacion": None}]),
            ("de-la-cerrada-que-relanza", _SIN_BT22, [{**_MISMO_TITULO, "estado": "ANUL"}]),
            (
                "de-dos-a-la-vez",
                _SIN_BT22,
                [_MISMO_TITULO, {**_MISMO_TITULO, "id_externo": "pscp:2"}],
            ),
            (
                "de-otro-id-evl",
                ReferenciaCruzada(id_evl="OTRO/idEvl=="),
                [_placsp("EXP-1", url=_URL_EVL, valor_estimado=965700.0)],
            ),
        )
    ),
    *(
        pytest.param(_TED_NAVARRA, referencia, [candidata], id=f"valor-organo-y-plazo-{caso}")
        for caso, referencia, candidata in (
            # 906137-2026: dos contratos del mismo órgano, importe y plazo, con otro número.
            ("de-otro-numero", ReferenciaCruzada(expediente="1000_ELECC/02/2027"), _NAVARRA),
            # Releído de la URL, sin BT-22: no se sabe si el aviso traía número.
            ("de-numero-desconocido", ReferenciaCruzada(id_evl=_EVL), _NAVARRA),
            ("con-otro-plazo", _SIN_BT22, {**_NAVARRA, "fecha_limite": "2027-01-30"}),
            ("de-otro-organo", _SIN_BT22, {**_NAVARRA, "organo_contratacion": "Otro órgano"}),
        )
    ),
]


@pytest.fixture()
def repo(monkeypatch: pytest.MonkeyPatch) -> RepoEnMemoria:
    return RepoEnMemoria(monkeypatch)


def _detectar(ted: dict[str, Any], ref: ReferenciaCruzada) -> None:
    detect_duplicados_por_referencia(fuente="ted", referencias={ted["id_externo"]: ref})


@pytest.mark.parametrize(("ted", "ref", "candidatas", "clave"), _EMPAREJAN)
def test_la_referencia_empareja_sin_importar_el_orden_de_las_candidatas(
    repo: RepoEnMemoria,
    ted: dict[str, Any],
    ref: ReferenciaCruzada,
    candidatas: list[dict[str, Any]],
    clave: str,
) -> None:
    repo.por_id = {ted["id_externo"]: ted}
    repo.candidatas = candidatas
    _detectar(ted, ref)
    repo.candidatas = candidatas[::-1]
    _detectar(ted, ref)

    marca = (ted["id_externo"], candidatas[0]["id_externo"], clave, 1.0, "confirmed")
    assert repo.marcas == [marca, marca]


@pytest.mark.parametrize(("ted", "ref", "candidatas"), _NO_EMPAREJAN)
def test_la_referencia_no_empareja(
    repo: RepoEnMemoria,
    ted: dict[str, Any],
    ref: ReferenciaCruzada,
    candidatas: list[dict[str, Any]],
) -> None:
    repo.por_id = {ted["id_externo"]: ted}
    repo.candidatas = candidatas

    _detectar(ted, ref)

    assert repo.marcas == []


# ── El aviso que la ficha del comprador declara como suyo ───────────────────


@pytest.mark.parametrize("ficha_visible", [True, False], ids=["se-publica", "no-se-publica"])
@pytest.mark.parametrize(
    ("en_comun", "es_el_suyo"),
    [
        pytest.param({"organo_contratacion": "DIPUTACIÓ DE BARCELONA"}, True, id="organo"),
        pytest.param({"titulo": _DIPUTACIO["titulo"].upper()}, True, id="titulo"),
        pytest.param({"valor_estimado": 2046661.24}, True, id="valor"),
        pytest.param({"valor_estimado": 2046661.25}, False, id="otro-valor"),
        pytest.param({"valor_estimado": None}, False, id="nada"),
    ],
)
def test_la_ficha_empareja_su_aviso_solo_si_comparten_organo_titulo_o_valor(
    repo: RepoEnMemoria, en_comun: dict[str, Any], es_el_suyo: bool, ficha_visible: bool
) -> None:
    ficha = {**_DIPUTACIO, "id_externo": "pscp:2026/0027291", "fuente": "pscp"}
    aviso = _ted(
        "ted:768929-2026",
        **{
            "organo_contratacion": "Servicio Madrileño de Salud",
            "titulo": "Mantenimiento del equipamiento electromédico",
            **en_comun,
        },
    )
    repo.por_id = {f["id_externo"]: f for f in (ficha, aviso)}
    repo.visibles = {ficha["id_externo"]} if ficha_visible else set()

    resultado = sd.marcar_republicaciones_ted(ficha["id_externo"], ["768929-2026"])

    suyos = [aviso["id_externo"]] if es_el_suyo else []
    assert resultado == sd.RepublicacionesTed(
        marcadas=suyos if ficha_visible else [],
        sin_canonica_visible=[] if ficha_visible else suyos,
    )
    assert [marca[0] for marca in repo.marcas] == resultado.marcadas


@pytest.mark.parametrize(
    ("organo_ted", "titulo_ted", "organo", "titulo", "es_el_suyo"),
    [
        pytest.param(
            "Instituto Municipal Barcelona Innovación y Tecnología",
            "26000089",
            "Institut Municipal Barcelona Innovació i Tecnologia",
            "Subscripció de llicències de programari",
            True,
            id="organo-traducido",
        ),
        pytest.param(
            "AYUNTAMIENTO DEL PRAT DE LLOBREGAT",
            "Servicio integral",
            "Ajuntament del Prat de Llobregat",
            "Gestió de les comunicacions",
            True,
            id="ayuntamiento",
        ),
        pytest.param(
            "DIPUTACIÓN DE BARCELONA",
            "Servicio de monitorización, gestión y administración de la plataforma de copias",
            "Organisme Autònom de Gestió Tributària",
            "Monitorització, gestió i administració de la plataforma de còpies de seguretat",
            True,
            id="titulo-traducido",
        ),
        pytest.param(
            "Ayuntamiento de Manresa",
            "Servicio de mantenimiento de ascensores",
            "Ajuntament de Girona",
            "Servei de manteniment",
            False,
            id="otro-municipio",
        ),
        pytest.param(
            "Universidad de Girona", "Obras", "Universitat de Barcelona", "Obres", False, id="otra"
        ),
        pytest.param("", "", "Ajuntament de Girona", "Obres", False, id="sin-datos"),
        *(
            pytest.param(ted, "Obras", ficha, "Obres", True, id=f"mismo-organo: {ficha}")
            for ted, ficha in (
                ("Ayuntamiento de Vic", "Ajuntament de Vic"),
                ("Instituto Catalán de la Salud", "Institut Català de la Salut"),
                ("Consejo Comarcal del Bages", "Consell Comarcal del Bages"),
                ("Universidad Autónoma de Barcelona", "Universitat Autònoma de Barcelona"),
                ("Generalidad de Cataluña", "Generalitat de Catalunya"),
                ("Diputación de Girona - Consorcio de las Vías Verdes", "Consorci Vies Verdes"),
                ("Consorcio Sanitario de Terrassa, S.A.", "Consorci Sanitari de Terrassa"),
            )
        ),
        *(
            pytest.param(ted, "Obras", ficha, "Obres", False, id=f"{ted} / {ficha}")
            for ted, ficha in (
                ("Ayuntamiento de Girona", "Ajuntament de Vic"),
                ("Ayuntamiento de Barcelona", "Ajuntament de Pau"),
                ("Instituto Catalán de Oncología", "Institut Català de la Salut"),
                ("Consorcio Sanitario de Terrassa", "Consorci Sanitari Integral"),
                ("Universidad de Barcelona", "Universitat Autònoma de Barcelona"),
                ("Ayuntamiento de Sant Joan Despí", "Ajuntament de Sant Joan de Vilatorrada"),
                ("Consejo Comarcal del Bages", "Consell Comarcal del Maresme"),
                ("Universidad de Girona", "Ajuntament de Girona"),
                ("Ayuntamiento de Montblanc", "Ajuntament de Montgat"),
                ("Ayuntamiento de Ripollet", "Ajuntament de Ripoll"),
                (
                    "Ayuntamiento de Girona - Servicios Jurídicos",
                    "Ajuntament de Vic - Serveis Jurídics",
                ),
            )
        ),
        pytest.param(
            "Ayuntamiento de Girona",
            "Servicio de mantenimiento de los edificios municipales de Girona",
            "Ajuntament de Vic",
            "Servei de manteniment dels edificis municipals de Vic",
            False,
            id="mismo-objeto-de-otro-municipio",
        ),
    ],
)
def test_la_ficha_en_catalan_reconoce_su_aviso_en_castellano(
    repo: RepoEnMemoria,
    organo_ted: str,
    titulo_ted: str,
    organo: str,
    titulo: str,
    es_el_suyo: bool,
) -> None:
    ficha = {
        **_DIPUTACIO,
        "id_externo": "pscp:2026/0027291",
        "fuente": "pscp",
        "organo_contratacion": organo,
        "titulo": titulo,
        "valor_estimado": None,
    }
    aviso = _ted("ted:768929-2026", organo_contratacion=organo_ted, titulo=titulo_ted)
    repo.por_id = {f["id_externo"]: f for f in (ficha, aviso)}
    repo.visibles = {ficha["id_externo"]}

    resultado = sd.marcar_republicaciones_ted(ficha["id_externo"], ["768929-2026"])

    assert resultado.marcadas == ([aviso["id_externo"]] if es_el_suyo else [])


# ── Contra Postgres ─────────────────────────────────────────────────────────


@pytest.mark.parametrize(("ted", "ref", "candidatas", "clave"), _EMPAREJAN)
def test_integration_el_prefiltro_sql_trae_la_pareja_y_ted_sale_de_la_metrica(
    db: Any,
    ted: dict[str, Any],
    ref: ReferenciaCruzada,
    candidatas: list[dict[str, Any]],
    clave: str,
) -> None:
    sembrar(ted, *candidatas)

    _detectar(ted, ref)
    _detectar(ted, ref)  # Idempotente.

    assert marcas() == {ted["id_externo"]: (candidatas[0]["id_externo"], "confirmed", clave)}
    with connect_read() as c:
        sql = f"SELECT id_externo FROM licitaciones l WHERE {exclude_duplicados_sql()}"  # noqa: S608
        visibles = {r[0] for r in c.execute(sql).fetchall()}
    assert visibles == {f["id_externo"] for f in candidatas}


def test_integration_las_candidatas_no_son_de_la_propia_fuente(db: Any) -> None:
    sembrar(_ted(url=_URL_EVL), _placsp("EXP-1", url=_URL_EVL))

    filas = dedupe_repo.iter_candidatas_por_referencia("ted", [], [_EVL])
    assert [f["id_externo"] for f in filas] == ["EXP-1"]


def test_sin_nada_que_buscar_las_candidatas_no_tocan_la_base(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(dedupe_repo, "connect_read", lambda: pytest.fail("abrió una conexión"))
    assert list(dedupe_repo.iter_candidatas_por_referencia("ted", [], [])) == []


def test_integration_no_se_esconde_ted_tras_una_gemela_que_no_se_publica(db: Any) -> None:
    """Sin importe ni descripción la gemela no supera el umbral de sustancia."""
    ted = _ted()
    sembrar(ted, _placsp("EXP-POBRE", importe=None))

    _detectar(ted, ReferenciaCruzada(expediente="EXP-POBRE"))

    assert marcas() == {}


def test_integration_una_gemela_ya_escondida_no_puede_ser_canonica(db: Any) -> None:
    """Las dos quedarían escondidas, cada una detrás de la otra."""
    ted = _ted()
    sembrar(ted, _placsp("EXP-CICLO"))
    marcar("EXP-CICLO", ted["id_externo"], "pending")

    _detectar(ted, ReferenciaCruzada(expediente="EXP-CICLO"))

    assert marcas().keys() == {"EXP-CICLO"}


def test_integration_promueve_la_marca_pendiente_y_respeta_la_resuelta(db: Any) -> None:
    avisos = {f"ted:{n}-2026": ReferenciaCruzada(expediente="EXP-P") for n in range(1, 7)}
    sembrar(_placsp("EXP-P"), _ted("ted:0-2026"), *map(_ted, avisos))
    marcar("ted:1-2026", "ted:0-2026", "pending")
    marcar("ted:2-2026", "ted:0-2026", "pending")
    assert dedupe_repo.resolver_pendiente("ted:2-2026", accept=False, resolved_by="revisor")
    marcar("ted:3-2026", "ted:0-2026", "confirmed")
    marcar("ted:4-2026", "ted:0-2026", "pending", resolved_at="2026-11-01T00:00:00+00:00")
    # Confirmada manda la primera evidencia, la decidiera una persona o una regla.
    for lic, quien in (("ted:5-2026", "revisor"), ("ted:6-2026", "auto:regla")):
        marcar(lic, "ted:0-2026", "pending")
        assert dedupe_repo.resolver_pendiente(lic, accept=True, resolved_by=quien)

    detect_duplicados_por_referencia(fuente="ted", referencias=avisos)

    assert {lic: marca[:2] for lic, marca in marcas().items()} == {
        "ted:1-2026": ("EXP-P", "confirmed"),
        "ted:2-2026": ("ted:0-2026", "rejected"),
        "ted:3-2026": ("ted:0-2026", "confirmed"),
        "ted:4-2026": ("ted:0-2026", "pending"),
        "ted:5-2026": ("ted:0-2026", "confirmed"),
        "ted:6-2026": ("ted:0-2026", "confirmed"),
    }


def test_integration_la_pareja_por_valor_cede_ante_la_referencia_que_llega_despues(
    db: Any,
) -> None:
    referencia = ReferenciaCruzada(expediente="2026/002")
    avisos = [
        {**_TED_MISMO_TITULO, "id_externo": f"ted:{n}-2026", "fecha_limite": "2099-01-01"}
        for n in range(1, 4)
    ]
    vecina = {**_MISMO_TITULO, "id_externo": "placsp_agregadas:X:2026/001"}
    sembrar(vecina, *avisos)
    marcar("ted:3-2026", vecina["id_externo"], "pending")
    assert dedupe_repo.resolver_pendiente("ted:3-2026", accept=False, resolved_by="auto:regla")
    por_valor = (vecina["id_externo"], "confirmed", "valor_estimado:965700")

    for ted in avisos:
        _detectar(ted, referencia)

    # El rechazo de ese par no lo levanta el valor.
    assert marcas() == {
        "ted:1-2026": por_valor,
        "ted:2-2026": por_valor,
        "ted:3-2026": (vecina["id_externo"], "rejected", "x"),
    }
    with connect() as c:  # La 2 la revisa una persona.
        c.execute(
            "UPDATE licitaciones_duplicados SET resolved_at = %s, resolved_by = %s "
            "WHERE licitacion_id = %s",
            ("2026-12-31T00:00:00+00:00", "revisor", "ted:2-2026"),
        )
    # Cada pasada relee las que todavía pueden cambiar.
    assert set(dedupe_repo.ted_vigentes_sin_pareja()) == {"ted:1-2026", "ted:3-2026"}

    sembrar({**_MISMO_TITULO, "id_externo": "placsp_agregadas:X:2026/002"})
    for ted in avisos:
        _detectar(ted, referencia)

    buena = ("placsp_agregadas:X:2026/002", "confirmed", "expediente:2026/002")
    assert marcas() == {"ted:1-2026": buena, "ted:2-2026": por_valor, "ted:3-2026": buena}


def test_integration_la_pareja_por_valor_se_retira_cuando_deja_de_serlo(db: Any) -> None:
    ted = {**_TED_MISMO_TITULO, "url": _URL_EVL, "fecha_limite": "2099-01-01"}
    completa = ReferenciaCruzada(expediente="2026/002", id_evl=_EVL)
    primera = {**_MISMO_TITULO, "id_externo": "placsp_agregadas:X:2026/001"}
    sembrar(primera, ted)
    _detectar(ted, completa)
    assert marcas()[ted["id_externo"]][0] == primera["id_externo"]

    with connect() as c:  # Se anula, y el aviso sigue abierto.
        c.execute(
            "UPDATE licitaciones SET estado = 'ANUL' WHERE id_externo = %s",
            (primera["id_externo"],),
        )
    # Con solo el idEvl de la URL no se sabe si hay pareja por el número: no se toca.
    sd.reemparejar_ted_por_id_evl()
    assert marcas()[ted["id_externo"]][0] == primera["id_externo"]
    _detectar(ted, completa)
    assert marcas() == {}

    # El relanzamiento la sustituye aunque la marca anterior siguiera puesta.
    marcar(ted["id_externo"], primera["id_externo"])
    with connect() as c:
        c.execute("UPDATE licitaciones_duplicados SET clave_match = 'valor_estimado:965700'")
    sembrar({**_MISMO_TITULO, "id_externo": "placsp_agregadas:X:2026/003"})
    _detectar(ted, completa)
    assert marcas()[ted["id_externo"]][0] == "placsp_agregadas:X:2026/003"


def test_integration_releer_un_aviso_vencido_no_retira_su_pareja(db: Any) -> None:
    ted = {**_TED_MISMO_TITULO, "fecha_limite": "2099-01-01"}
    sembrar(_MISMO_TITULO, ted)
    _detectar(ted, _SIN_BT22)
    antes = marcas()
    assert antes
    with connect() as c:  # Pasan los meses: TED deja la convocatoria en PUB para siempre.
        c.execute("UPDATE licitaciones SET fecha_limite = '2026-10-20' WHERE fuente = 'ted'")
        c.execute("UPDATE licitaciones SET estado = 'RES' WHERE fuente <> 'ted'")

    _detectar(ted, _SIN_BT22)

    assert marcas() == antes


def test_integration_con_solo_el_id_evl_de_la_url_no_se_elige_por_valor(db: Any) -> None:
    """Con su número son dos candidatas; sin él, la pasada por la URL elegiría una."""
    ted = {**_TED_MISMO_TITULO, "url": _URL_EVL, "fecha_limite": "2099-01-01"}
    con_su_numero = _agregada("X:9", titulo=f"AMT-2027-0020 {_OTRO}", valor_estimado=965700.0)
    sembrar(_MISMO_TITULO, con_su_numero, ted)

    _detectar(ted, ReferenciaCruzada(expediente="AMT-2027-0020", id_evl=_EVL))
    sd.reemparejar_ted_por_id_evl()

    assert marcas() == {}


def test_un_numero_con_letras_y_cifras_en_el_mismo_tramo_cuenta() -> None:
    assert sd._cita("Contrato SUM26/A045 de red", "SUM26/A045")


def test_integration_lo_que_decidio_una_persona_no_se_retira(db: Any) -> None:
    ted = {**_TED_MISMO_TITULO, "fecha_limite": "2099-01-01"}
    sembrar(_MISMO_TITULO, ted)
    marcar(ted["id_externo"], _MISMO_TITULO["id_externo"], resolved_at="2026-12-31T00:00:00+00:00")
    with connect() as c:
        c.execute("UPDATE licitaciones_duplicados SET clave_match = 'valor_estimado:965700'")
        c.execute(
            "UPDATE licitaciones SET estado = 'ANUL' WHERE id_externo = %s",
            (_MISMO_TITULO["id_externo"],),
        )
    antes = marcas()

    _detectar(ted, ReferenciaCruzada(expediente="2026/002"))

    assert marcas() == antes


def test_integration_una_confirmada_sin_clave_sigue_decidida(db: Any) -> None:
    ted = {**_TED_MISMO_TITULO, "fecha_limite": "2099-01-01"}
    sembrar(_MISMO_TITULO, ted)
    marcar(ted["id_externo"], _MISMO_TITULO["id_externo"])
    with connect() as c:
        c.execute("UPDATE licitaciones_duplicados SET clave_match = NULL")

    assert dedupe_repo.ted_vigentes_sin_pareja() == []


def test_integration_se_retiran_solo_las_marcas_automaticas_que_tapan_una_licitacion(
    db: Any,
) -> None:
    consulta = "placsp_consultas:L01:1/2026"
    sembrar(
        _placsp("EXP-PRE", estado="PRE"),
        _fila("EXP-PUB", "pscp"),
        _fila(consulta, "placsp_consultas", estado="ANUL"),
        *(_ted(f"ted:{n}-2026", estado="PRE" if n == 4 else "PUB") for n in range(1, 6)),
    )
    marcar("ted:1-2026", "EXP-PRE")  # licitación tras el previo: se retira
    marcar("ted:2-2026", "EXP-PRE", resolved_at="2026-11-01T00:00:00+00:00")  # la decidió alguien
    marcar("ted:3-2026", "EXP-PUB")  # tras una licitación: no tapa nada
    marcar("ted:4-2026", "EXP-PRE")  # anuncio tras el previo: no tapa nada
    marcar("ted:5-2026", consulta)  # licitación tras una consulta anulada: se retira

    encontradas = [m["licitacion_id"] for m in dedupe_repo.marcas_que_tapan_una_licitacion()]

    assert encontradas == ["ted:1-2026", "ted:5-2026"]
    assert dedupe_repo.retirar_marcas_que_tapan_una_licitacion() == 2
    assert marcas().keys() == {"ted:2-2026", "ted:3-2026", "ted:4-2026"}
    assert dedupe_repo.marcas_que_tapan_una_licitacion() == []


def test_integration_de_cada_par_reciproco_queda_la_marca_que_sigue_el_orden_de_canonica(
    db: Any,
) -> None:
    """Dos marcas inversas escondían las dos filas."""
    # Mismo rango de fuente: gana la publicación más antigua, la de «-A».
    for par in ("auto", "mixto", "humano", "rechazo", "suelta"):
        sembrar(
            _fila(f"{par}-A", "placsp_agregadas", fecha_publicacion="2026-11-01"),
            _fila(f"{par}-B", "pscp", fecha_publicacion="2026-11-02"),
        )
    decidida = "2026-12-01T00:00:00+00:00"
    # Las dos automáticas: queda la que esconde a B.
    marcar("auto-A", "auto-B")
    marcar("auto-B", "auto-A")
    # Las métricas solo excluyen confirmed: queda esa, aunque esconda a A.
    marcar("mixto-A", "mixto-B")
    marcar("mixto-B", "mixto-A", "pending")
    # Un humano escondió a A, contra el orden: manda su decisión.
    marcar("humano-A", "humano-B", resolved_at=decidida)
    marcar("humano-B", "humano-A", "pending")
    # La inversa está rechazada: no esconde nada, el par no es recíproco.
    marcar("rechazo-A", "rechazo-B", "pending")
    marcar("rechazo-B", "rechazo-A", "rejected", resolved_at=decidida)
    marcar("suelta-A", "suelta-B")

    assert dedupe_repo.retirar_marcas_reciprocas() == 3
    assert dedupe_repo.retirar_marcas_reciprocas() == 0
    assert {lic: marca[:2] for lic, marca in marcas().items()} == {
        "auto-B": ("auto-A", "confirmed"),
        "mixto-A": ("mixto-B", "confirmed"),
        "humano-A": ("humano-B", "confirmed"),
        "rechazo-A": ("rechazo-B", "pending"),
        "rechazo-B": ("rechazo-A", "rejected"),
        "suelta-A": ("suelta-B", "confirmed"),
    }


def test_integration_se_deshacen_solo_los_rechazos_de_quien_se_indica(db: Any) -> None:
    sembrar(_placsp("EXP-1"), _ted("ted:1-2026"), _ted("ted:2-2026"))
    for duplicada, quien in (("ted:1-2026", "script"), ("ted:2-2026", "revisor")):
        marcar(duplicada, "EXP-1", "rejected")
        with connect() as c:
            c.execute(
                "UPDATE licitaciones_duplicados SET resolved_by = %s WHERE licitacion_id = %s",
                (quien, duplicada),
            )

    assert dedupe_repo.marcas_rechazadas_por("script") == ["ted:1-2026"]
    assert dedupe_repo.borrar_marcas_rechazadas_por("script") == 1
    assert marcas().keys() == {"ted:2-2026"}
