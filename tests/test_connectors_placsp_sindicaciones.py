"""Conectores de las sindicaciones 1143 (contratos menores) y 1044 (agregadas) de PLACSP.

- Contratos menores (apagado por defecto): pasan la misma puerta tecnológica que
  PLACSP, pero **nunca entran como licitación abierta** —cerrados, sin plazo,
  fuera de Radar, listado y superficie pública—; sí con sus adjudicaciones. La
  clave lleva el órgano, porque el número de expediente se repite entre órganos.
- Agregadas (encendido): entran como oportunidades del universo tecnológico, con
  su namespace, y el dedupe las marca cuando el contrato ya entra por otra fuente.

El encendido, la URL y el ``--check`` comunes se prueban aquí también para la
1403 (``tests/test_connectors_placsp_consultas.py``). Las fixtures son recortes
reales de los feeds (``tests/fixtures/placsp_sindicaciones/README.md``).
"""

from __future__ import annotations

import zipfile
from datetime import date
from pathlib import Path
from typing import Any
from unittest.mock import MagicMock

import pytest
from lxml import etree

from config import settings
from db.repositories.aggregates import AggregateRepository
from db.repositories.licitaciones import LicitacionRepository
from db.repositories.publico import PublicoRepository
from db.sql_fragments import UNIVERSOS_TECNOLOGICOS
from db.upsert import Licitacion
from scraper import bulk_downloader
from scraper.atom_live import _is_allowed_url, _parse_feed_links
from scraper.connectors import (
    FUERA_DE_ALCANCE,
    REGISTERED_SOURCES_BY_ID,
    sindicacion_placsp,
)
from scraper.connectors import placsp_agregadas as agregadas
from scraper.connectors import placsp_consultas as consultas
from scraper.connectors import placsp_menores as menores
from scraper.connectors.base import run_connector
from scraper.puerta_tecnologica import MOTIVO_CPV_TI, SenalTecnologica
from services.dedupe import natural_expediente
from tests.conectores_comun import SINDICACIONES, entradas_atom, servir_feed

_FEED_MENORES = "contratos_menores_1143.atom"
_FEED_AGREGADAS = "agregadas_1044.atom"
_ATOM_NS = "{http://www.w3.org/2005/Atom}"
_NS = {
    "cac": "urn:dgpe:names:draft:codice:schema:xsd:CommonAggregateComponents-2",
    "cbc": "urn:dgpe:names:draft:codice:schema:xsd:CommonBasicComponents-2",
    "cacext": "urn:dgpe:names:draft:codice-place-ext:schema:xsd:CommonAggregateComponents-2",
    "cbcext": "urn:dgpe:names:draft:codice-place-ext:schema:xsd:CommonBasicComponents-2",
}
_IDS_ORGANO = (
    "./cacext:ContractFolderStatus/cacext:LocatedContractingParty/cac:Party/cac:PartyIdentification"
)


def _menores() -> menores.PlacspContratosMenoresConnector:
    return menores.PlacspContratosMenoresConnector(menores.URL_SINDICACION_1143)


def _agregadas() -> agregadas.PlacspAgregadasConnector:
    return agregadas.PlacspAgregadasConnector(agregadas.URL_SINDICACION_1044)


def _parsear(conector: Any, fichero: str) -> tuple[Any, list[Any]]:
    return conector, [conector.parse(raw) for raw in entradas_atom(fichero)]


# ── Contratos menores ────────────────────────────────────────────────────────

# Entradas de contratos_menores_1143.atom, por posición: 0 desarrollo evolutivo
# (keyword), 1 suscripción Gartner (CPV 72), 2 mantenimiento de Madrid (CPV 72,
# adjudicataria con NIF enmascarado), 3 ortoprótesis (sin señal) y 4-5 dos órganos
# distintos con el mismo ContractFolderID «1/2026» (sin señal).
_ID_PROMETEO = "placsp_menores:11778670221627:2026/SP03032007/00000540E"


def test_un_contrato_menor_entra_cerrado_sin_plazo_y_fuera_del_universo_de_licitaciones():
    _, parseados = _parsear(_menores(), _FEED_MENORES)
    lic = parseados[0].licitacion

    assert lic.id_externo == _ID_PROMETEO
    assert lic.fuente == "placsp_menores"
    assert lic.analysis_universe == menores.ANALYSIS_UNIVERSE
    assert menores.ANALYSIS_UNIVERSE not in UNIVERSOS_TECNOLOGICOS
    assert lic.estado == "RES"
    assert lic.fecha_limite is None
    # La etiqueta normalizada es la columna que mete una fila en el listado, la
    # superficie pública y los KPIs: va vacía. La evidencia queda en keywords.
    assert lic.tecnologia is None
    assert "desarrollo evolutivo" in (lic.raw_keywords or "")
    assert lic.inclusion_reason == "contrato_menor_keyword"
    assert lic.filter_version
    assert [(a.licitacion_id, a.nif, a.nombre) for a in parseados[0].adjudicaciones] == [
        (_ID_PROMETEO, "B74197708", "PROMETEO INNOVATIONS S.L.")
    ]


def test_contratos_menores_pasan_la_misma_puerta_tecnologica_que_placsp():
    conector, parseados = _parsear(_menores(), _FEED_MENORES)

    assert parseados[3] is None  # suministro de ortoprótesis
    lic = parseados[1].licitacion
    assert lic.cpv == "72000000"
    assert lic.inclusion_reason == "contrato_menor_cpv_ti"
    assert lic.raw_keywords is None
    # La ortoprótesis y los dos «1/2026» (obras de un parque) no tienen señal.
    assert conector.contadores_de_descarte()["placsp_menores_sin_senal_tecnologica"] == 3


def test_un_adjudicatario_con_nif_enmascarado_no_se_guarda():
    """``***3418**`` no identifica a nadie: el maestro fundiría empresas sin relación."""
    conector, parseados = _parsear(_menores(), _FEED_MENORES)

    assert parseados[2].licitacion.id_externo.endswith(":300/2026/03143")
    assert parseados[2].adjudicaciones == []
    assert conector.contadores_de_descarte()["placsp_menores_nif_enmascarado"] == 1


@pytest.mark.parametrize(
    ("estado", "guardado", "por_defecto"), [(None, "RES", 1), ("PUB", "RES", 1), ("ADJ", "ADJ", 0)]
)
def test_un_contrato_menor_con_plazo_vivo_se_guarda_cerrado_y_sin_plazo(
    estado, guardado, por_defecto
):
    """Lo que lo mantiene fuera del Radar no puede depender de que el feed lo diga.

    El feed real los trae todos cerrados y sin plazo; el caso que el conector debe
    resistir se fabrica sobre una entrada real.
    """
    raw = entradas_atom(_FEED_MENORES)[0]
    entry, _ = raw.payload
    [carpeta] = entry.xpath("./cacext:ContractFolderStatus", namespaces=_NS)
    codigo = carpeta.find("cbcext:ContractFolderStatusCode", _NS)
    if estado is None:
        carpeta.remove(codigo)
        # El parser cae al «Estado: …» del resumen cuando falta el código.
        resumen = entry.find(f"{_ATOM_NS}summary")
        resumen.text = resumen.text.split("; Estado:")[0]
    else:
        codigo.text = estado
    periodo = etree.SubElement(
        carpeta.find("cac:TenderingProcess", _NS),
        etree.QName(_NS["cac"], "TenderSubmissionDeadlinePeriod"),
    )
    etree.SubElement(periodo, etree.QName(_NS["cbc"], "EndDate")).text = "2099-11-15"
    etree.SubElement(periodo, etree.QName(_NS["cbc"], "EndTime")).text = "12:00:00"

    conector = _menores()
    lic = conector.parse(raw).licitacion

    assert (lic.estado, lic.fecha_limite) == (guardado, None)
    contadores = conector.contadores_de_descarte()
    assert contadores["placsp_menores_estado_cerrado_por_defecto"] == por_defecto


def test_una_entrada_sin_identificador_de_organo_se_descarta_y_se_cuenta():
    raw = entradas_atom(_FEED_MENORES)[0]
    entry, _ = raw.payload
    for nodo in entry.xpath(_IDS_ORGANO, namespaces=_NS):
        nodo.getparent().remove(nodo)

    conector = _menores()
    assert conector.parse(raw) is None
    assert conector.contadores_de_descarte()["placsp_menores_sin_identificador_de_organo"] == 1


@pytest.mark.parametrize(
    ("id_externo", "expediente"),
    [
        # Con el órgano, el dedupe no casa un menor o una consulta con la
        # licitación de otro órgano de igual número.
        (_ID_PROMETEO, "11778670221627:2026/SP03032007/00000540E"),
        ("placsp_consultas:21261630169923:1/2026", "21261630169923:1/2026"),
        # Sin él, casa la agregada con la misma fila de otra fuente.
        ("placsp_agregadas:935078:EXP-2026-77", "EXP-2026-77"),
        ("placsp_agregadas:EXP-2026-77", "EXP-2026-77"),
    ],
)
def test_el_expediente_natural_de_cada_sindicacion(id_externo, expediente):
    assert natural_expediente(id_externo) == expediente


# ── Agregadas ────────────────────────────────────────────────────────────────

# Entradas de agregadas_1044.atom, por posición: 0 equipos informáticos de los
# Mercados de Abastecimientos de Barcelona (adjudicada, pliegos en
# contractaciopublica.cat), 1 desarrollo del Ajuntament de Blanes (abierta,
# pliegos en contractaciopublica.cat), 2 consultoría ENS de Bilbao (pliegos en
# contratacion.euskadi.eus), 3 mantenimiento de aplicaciones (3 lotes) y 4
# renovación de parques infantiles (sin señal).
_ID_BLANES = "placsp_agregadas:935078:2026/15089Q"
_URL_PLIEGOS_BLANES = [
    "https://contractaciopublica.cat/portal-api/descarrega-document/"
    "302714374/40DCD47D23683DB60DC13F15ABFA3B76",
    "https://contractaciopublica.cat/portal-api/descarrega-document/"
    "302716409/A83F34003DF26B0BF9387936F0C09BE3",
]


def test_una_licitacion_agregada_entra_como_oportunidad_con_su_namespace():
    _, parseadas = _parsear(_agregadas(), _FEED_AGREGADAS)
    lic = parseadas[1].licitacion

    # Acotada por el órgano de agregadas (`ID_OC_PLAT`), como la del feed principal.
    assert lic.id_externo == _ID_BLANES
    assert lic.organo_ref_fuente == "935078"
    assert lic.fuente == "placsp_agregadas"
    assert lic.analysis_universe == "technology_observed"
    assert lic.estado == "PUB"
    assert lic.fecha_limite is not None and lic.fecha_limite.startswith("2026-11-09")
    assert lic.tecnologia == "DESARROLLO"


def test_de_una_agregada_se_guardan_los_pliegos_de_las_plataformas_autonomicas():
    """En el feed real **ninguna** referencia apunta a PLACSP."""
    conector, parseadas = _parsear(_agregadas(), _FEED_AGREGADAS)
    blanes, bilbao = parseadas[1], parseadas[2]

    assert [d.uri for d in blanes.documentos] == _URL_PLIEGOS_BLANES
    assert len(bilbao.documentos) == 2
    assert all(d.uri.startswith("https://www.contratacion.euskadi.eus/") for d in bilbao.documentos)
    assert conector.contadores_de_descarte()["placsp_agregadas_documentos_de_otro_host"] == 0


def test_de_una_agregada_no_se_guardan_los_pliegos_de_un_host_fuera_de_la_allowlist(monkeypatch):
    """El descargador los rechazaría en cada pasada."""
    monkeypatch.setattr(settings, "DOCUMENT_ALLOWED_HOSTS", "contractaciopublica.cat")
    conector, parseadas = _parsear(_agregadas(), _FEED_AGREGADAS)

    assert parseadas[2].documentos == []
    assert conector.contadores_de_descarte()["placsp_agregadas_documentos_de_otro_host"] == 2


def test_las_agregadas_pasan_el_filtro_de_tecnologia_de_placsp():
    conector, parseadas = _parsear(_agregadas(), _FEED_AGREGADAS)

    assert parseadas[4] is None  # parques infantiles
    assert all(p is not None for p in parseadas[:4])
    assert parseadas[0].licitacion.id_externo == "placsp_agregadas:16191149:AM2024.01ACM_BAM1L2"
    contadores = conector.contadores_de_descarte()
    assert contadores["placsp_agregadas_fuera_de_universo"] == 1
    # Todas traen `ID_OC_PLAT`: ningún descarte ni respaldo por el órgano.
    assert contadores["placsp_agregadas_sin_identificador_de_organo"] == 0
    assert contadores["placsp_agregadas_organo_por_respaldo_dir3"] == 0

    con_lotes = parseadas[3]
    assert [lote.licitacion_id for lote in con_lotes.lotes] == [con_lotes.licitacion.id_externo] * 3


# ── Encendido, URL y --check de las tres sindicaciones ───────────────────────


@pytest.mark.parametrize(
    ("variable", "por_defecto"),
    [
        ("PLACSP_MENORES_ATOM_URL", ""),
        # `config/` no importa `scraper/`: el literal se copia y aquí se ata.
        ("PLACSP_CONSULTAS_ATOM_URL", consultas.URL_SINDICACION_1403),
        ("PLACSP_AGREGADAS_ATOM_URL", agregadas.URL_SINDICACION_1044),
    ],
)
def test_solo_menores_esta_apagada_por_defecto(variable, por_defecto):
    assert type(settings).model_fields[variable].default == por_defecto


@pytest.mark.parametrize(
    ("modulo", "variable", "valor"),
    [
        (menores, "PLACSP_MENORES_ATOM_URL", ""),
        (consultas, "PLACSP_CONSULTAS_ATOM_URL", ""),
        (agregadas, "PLACSP_AGREGADAS_ATOM_URL", ""),
        # El workflow rellena la variable vacía con la URL: `off` es como se apaga allí.
        (agregadas, "PLACSP_AGREGADAS_ATOM_URL", "off"),
        (consultas, "PLACSP_CONSULTAS_ATOM_URL", "off"),
    ],
)
def test_apagada_la_fuente_se_declara_disabled_y_no_descarga(modulo, variable, valor, monkeypatch):
    llamadas = servir_feed(monkeypatch, _FEED_AGREGADAS)
    apagar = MagicMock()
    monkeypatch.setattr("scraper.connectors.base.record_source_disabled", apagar)
    monkeypatch.setattr(settings, variable, valor)

    assert modulo.ejecutar() is None

    apagar.assert_called_once()
    assert apagar.call_args.args == (modulo.SOURCE_ID,)
    assert variable in apagar.call_args.kwargs["motivo"]
    assert llamadas == []


@pytest.mark.parametrize("modulo", [menores, consultas, agregadas])
def test_estan_registradas_como_opcionales(modulo):
    fuente = REGISTERED_SOURCES_BY_ID[modulo.SOURCE_ID]

    assert fuente.estado == "opcional"
    assert fuente.modulo == modulo.__name__
    # El alcance se publica en `/cobertura`: encendida, no puede decir que no ingiere.
    assert ("apagad" in fuente.alcance.lower()) == (modulo is menores)


def test_los_contratos_menores_siguen_declarados_fuera_de_alcance():
    """D16 no se revoca escribiendo el conector: lo revisa el dueño al activarlo."""
    [excluidos] = [a for a in FUERA_DE_ALCANCE if "menores" in a.ambito.lower()]
    assert "placsp_menores" in excluidos.motivo


@pytest.mark.parametrize(
    ("url", "ruta", "fichero"),
    [
        (
            menores.URL_SINDICACION_1143,
            "sindicacion_1143/contratosMenoresPerfilesContratantes",
            _FEED_MENORES,
        ),
        (
            agregadas.URL_SINDICACION_1044,
            "sindicacion_1044/PlataformasAgregadasSinMenores",
            _FEED_AGREGADAS,
        ),
        (
            consultas.URL_SINDICACION_1403,
            "sindicacion_1403/CPM_SectorPublico",
            "consultas_1403.atom",
        ),
    ],
)
def test_la_url_documentada_y_la_siguiente_pagina_pasan_la_guarda_de_hosts(url, ruta, fichero):
    assert url == f"https://contrataciondelsectorpublico.gob.es/sindicacion/{ruta}.atom"
    assert _is_allowed_url(url)

    # El feed pagina con ``rel="next"`` hacia el host histórico.
    siguiente = _parse_feed_links(etree.fromstring((SINDICACIONES / fichero).read_bytes()))
    assert siguiente is not None
    assert siguiente.startswith(f"https://contrataciondelestado.es/sindicacion/{ruta}_")
    assert _is_allowed_url(siguiente)


@pytest.mark.parametrize(
    "url",
    ["https://evil.example/sindicacion.atom", "ftp://contrataciondelsectorpublico.gob.es/x.atom"],
)
def test_una_url_fuera_de_placsp_se_rechaza(url):
    with pytest.raises(ValueError, match="PLACSP"):
        agregadas.PlacspAgregadasConnector(url)


def test_el_fetch_lee_la_url_configurada_desde_el_cursor(monkeypatch):
    """Con el etag guardado, un 304 termina la pasada sin descargar la primera página."""
    llamadas = servir_feed(monkeypatch, _FEED_MENORES)
    conector = _menores()
    cursor = {
        "last_seen_updated": "2026-10-10T00:00:00+02:00",
        "etag": '"e0"',
        "last_modified": "Mon, 10 Nov 2026 08:00:00 GMT",
    }

    assert len(list(conector.fetch(cursor))) == 6

    assert llamadas == [
        {
            **cursor,
            "start_url": menores.URL_SINDICACION_1143,
            "presupuesto_s": sindicacion_placsp.PRESUPUESTO_ATOM_S,
        }
    ]
    assert conector.new_cursor() == {
        "last_seen_updated": "2026-10-24T02:06:27.847+02:00",
        "etag": '"e1"',
        "last_modified": None,
    }


@pytest.mark.parametrize(
    ("modulo", "url", "fichero", "admitidas"),
    [
        (agregadas, agregadas.URL_SINDICACION_1044, _FEED_AGREGADAS, 4),
        (consultas, consultas.URL_SINDICACION_1403, "consultas_1403.atom", 3),
    ],
)
def test_check_valida_la_primera_pagina_sin_escribir(
    modulo, url, fichero, admitidas, monkeypatch, tmp_path
):
    contenido = (SINDICACIONES / fichero).read_bytes()
    registro = MagicMock()
    descarga = MagicMock(return_value=MagicMock(content=contenido))
    monkeypatch.setattr(sindicacion_placsp, "log", registro)
    monkeypatch.setattr("scraper.atom_live.fetch_atom_page", descarga)
    monkeypatch.setattr(
        "scraper.connectors.base.run_connector",
        lambda *a, **k: pytest.fail("--check no puede ingerir"),
    )
    volcado = tmp_path / "muestra.atom"

    assert modulo.main(["--check", "--dump", str(volcado)]) == 0

    descarga.assert_called_once()
    assert descarga.call_args.args == (url,)
    [informe] = [c.kwargs for c in registro.info.call_args_list if c.args == ("sindicacion_check",)]
    assert (informe["entradas"], informe["admitidas"]) == (5, admitidas)
    assert volcado.read_bytes() == contenido


def test_check_cuenta_la_entry_que_falla_y_sigue(monkeypatch):
    """Sin base de datos falla la de otro sector, y la URL se valida igual."""
    contenido = (SINDICACIONES / "consultas_1403.atom").read_bytes()
    registro = MagicMock()
    monkeypatch.setattr(sindicacion_placsp, "log", registro)
    monkeypatch.setattr(
        "scraper.atom_live.fetch_atom_page", MagicMock(return_value=MagicMock(content=contenido))
    )
    parse = MagicMock(side_effect=[RuntimeError("sin DATABASE_URL"), None, None, None, MagicMock()])
    monkeypatch.setattr(consultas.PlacspConsultasConnector, "parse", parse)

    assert consultas.main(["--check"]) == 0
    [informe] = [c.kwargs for c in registro.info.call_args_list if c.args == ("sindicacion_check",)]
    assert (informe["entradas"], informe["admitidas"], informe["errores"]) == (5, 1, 1)


# ── Recorrido real contra Postgres ───────────────────────────────────────────


def test_integration_los_menores_no_aparecen_como_licitaciones_y_si_como_adjudicaciones(
    db, monkeypatch
):
    servir_feed(monkeypatch, _FEED_MENORES)
    resultado = run_connector(_menores())

    assert (resultado.parsed, resultado.descartadas, resultado.errores) == (3, 3, 0)
    with db.connect_read() as c:
        filas = c.execute(
            "SELECT id_externo, estado, fecha_limite, tecnologia FROM licitaciones "
            "WHERE fuente = 'placsp_menores' ORDER BY id_externo"
        ).fetchall()
        adjudicaciones = c.execute(
            "SELECT licitacion_id, nif, empresa_id IS NOT NULL FROM adjudicaciones "
            "ORDER BY licitacion_id"
        ).fetchall()
    assert [f[0] for f in filas] == [
        "placsp_menores:11232140166974:2026M0000149",
        _ID_PROMETEO,
        "placsp_menores:31606280204388:300/2026/03143",
    ]
    assert all(f[1] in ("RES", "ADJ") and f[2] is None and f[3] is None for f in filas)
    # Entran enlazadas a su empresa; la de NIF enmascarado (la tercera) no se guarda.
    assert [tuple(a) for a in adjudicaciones] == [
        ("placsp_menores:11232140166974:2026M0000149", "B84184217", True),
        (_ID_PROMETEO, "B74197708", True),
    ]

    ids = {f[0] for f in filas}
    radar = AggregateRepository().scoring_candidates(hoy_iso=date.today().isoformat())
    assert not ids & {str(r["id_externo"]) for r in radar}
    listado, _ = LicitacionRepository().list_paginated(limit=100)
    assert not ids & {str(r["id_externo"]) for r in listado}
    assert [PublicoRepository().ficha(id_externo) for id_externo in ids] == [None] * 3


def test_integration_dos_menores_con_el_mismo_expediente_de_distinto_organo_conviven(
    db, monkeypatch
):
    """327 de 9.563 ContractFolderID los usan varios órganos: ``ON CONFLICT(id_externo)`` no los funde."""
    # Ninguno de los dos «1/2026» pasa la puerta: se abre, que lo probado es la clave.
    monkeypatch.setattr(
        "scraper.puerta_tecnologica.senal_tecnologica",
        lambda *a, **k: SenalTecnologica(motivo=MOTIVO_CPV_TI),
    )
    servir_feed(monkeypatch, _FEED_MENORES)
    for _ in range(2):
        run_connector(_menores())

    with db.connect_read() as c:
        filas = c.execute(
            "SELECT l.id_externo, a.nif FROM licitaciones l "
            "JOIN adjudicaciones a ON a.licitacion_id = l.id_externo "
            "WHERE l.id_externo LIKE %s ORDER BY 1",
            ("%:1/2026",),
        ).fetchall()
        total = c.execute("SELECT count(*) FROM licitaciones").fetchone()
    # Cada adjudicación cuelga de su órgano, y la segunda pasada no duplica nada.
    assert [tuple(f) for f in filas] == [
        ("placsp_menores:31741470217907:1/2026", "F33462326"),
        ("placsp_menores:31741750217935:1/2026", "B95970810"),
    ]
    assert total[0] == 6


def test_integration_una_agregada_que_ya_entra_por_pscp_queda_marcada_como_duplicada(
    db, monkeypatch
):
    # La de Blanes es la abierta con pareja; la del mantenimiento de aplicaciones
    # (3 lotes), abierta también, no la tiene.
    blanes = _parsear(_agregadas(), _FEED_AGREGADAS)[1][1].licitacion
    db.upsert_licitaciones_with_history(
        [
            Licitacion(
                id_externo="pscp:2026/15089Q",
                titulo=blanes.titulo,
                organo_contratacion=blanes.organo_contratacion,
                cpv=blanes.cpv,
                estado="PUB",
                fuente="pscp",
                tecnologia="DESARROLLO",
                # Sin importe ni descripción larga no se publicaría, y no puede tapar a la otra.
                importe=blanes.importe,
                # La canónica entre dos fuentes no PLACSP es la publicada antes.
                fecha_publicacion="2020-01-01",
            )
        ],
        source="pscp",
    )
    servir_feed(monkeypatch, _FEED_AGREGADAS)

    resultado = run_connector(_agregadas())

    assert (resultado.parsed, resultado.descartadas) == (4, 1)
    with db.connect_read() as c:
        marca = c.execute(
            "SELECT canonical_id, status FROM licitaciones_duplicados WHERE licitacion_id = %s",
            (_ID_BLANES,),
        ).fetchone()
        documentos = c.execute(
            "SELECT uri FROM documentos WHERE licitacion_id = %s ORDER BY uri", (_ID_BLANES,)
        ).fetchall()
    assert marca is not None
    assert tuple(marca) == ("pscp:2026/15089Q", "confirmed")
    assert [d[0] for d in documentos] == _URL_PLIEGOS_BLANES
    # La que no tiene pareja es una oportunidad del Radar; la duplicada, no. El
    # plazo de las dos es de noviembre de 2026: se mira el día de la muestra.
    radar = {
        str(r["id_externo"]) for r in AggregateRepository().scoring_candidates(hoy_iso="2026-10-24")
    }
    assert "placsp_agregadas:207:09-7-9.02-0016/2026" in radar
    assert _ID_BLANES not in radar


# ── Histórico de agregadas desde los ZIP mensuales ───────────────────────────


@pytest.fixture()
def zip_1044(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> MagicMock:
    """``download_month`` sirve un ZIP con la fixture de la 1044."""
    destino = tmp_path / "placsp_agregadas_202610.zip"
    with zipfile.ZipFile(destino, "w") as zf:
        zf.writestr("agregadas.atom", (SINDICACIONES / _FEED_AGREGADAS).read_bytes())
    descarga = MagicMock(return_value=destino)
    monkeypatch.setattr("scraper.bulk_downloader.download_month", descarga)
    return descarga


def test_el_historico_lee_el_zip_de_la_1044_y_no_toca_el_cursor(zip_1044, monkeypatch):
    monkeypatch.setattr("db.repositories.dedupe.filas_por_id", lambda ids: [])
    conector = agregadas.PlacspAgregadasHistorico(2026, 10)

    parseadas = [conector.parse(raw) for raw in conector.fetch(None)]

    zip_1044.assert_called_once_with(
        2026, 10, url_template=agregadas.URL_ZIP_1044, prefijo="placsp_agregadas"
    )
    # Lo mismo que el feed: cuatro admitidas y los parques infantiles fuera.
    assert [p and p.licitacion.fuente for p in parseadas] == ["placsp_agregadas"] * 4 + [None]
    assert conector.new_cursor() is None


def test_el_historico_no_pisa_lo_que_ya_existe(zip_1044, monkeypatch):
    """El ZIP no trae ``<updated>``: su versión puede ser más vieja que la del feed."""
    monkeypatch.setattr(
        "db.repositories.dedupe.filas_por_id", lambda ids: [{"id_externo": i} for i in ids]
    )
    conector = agregadas.PlacspAgregadasHistorico(2026, 10)

    assert [conector.parse(raw) for raw in conector.fetch(None)] == [None] * 5
    assert conector.contadores_de_descarte()["placsp_agregadas_ya_existian"] == 4


def test_el_historico_recorre_los_meses_del_mas_nuevo_al_mas_viejo(monkeypatch):
    vistos: list[tuple[int, int]] = []
    monkeypatch.setattr(
        "scraper.connectors.base.run_connector",
        lambda conector: vistos.append((conector.year, conector.month)),
    )

    agregadas.ejecutar_historico("2026-08", "2026-10")

    assert vistos == [(2026, 10), (2026, 9), (2026, 8)]


def test_download_month_descarga_la_plantilla_que_se_le_da(tmp_path, monkeypatch):
    pedidas: list[tuple[str, str]] = []
    monkeypatch.setattr(settings, "DOWNLOADS_DIR", tmp_path)
    monkeypatch.setattr(bulk_downloader.time, "sleep", lambda _s: None)
    monkeypatch.setattr(
        bulk_downloader, "_download", lambda url, dest: pedidas.append((url, dest.name)) or dest
    )

    bulk_downloader.download_month(
        2026, 9, url_template=agregadas.URL_ZIP_1044, prefijo="placsp_agregadas"
    )

    # El mismo patrón de URL que la 643.
    assert pedidas == [
        (
            "https://contrataciondelsectorpublico.gob.es/sindicacion/sindicacion_1044/"
            "PlataformasAgregadasSinMenores_202609.zip",
            "placsp_agregadas_202609.zip",
        )
    ]


def test_integration_el_historico_escribe_lo_que_falta_y_respeta_lo_que_hay(db, zip_1044):
    # La de Blanes ya la trajo el feed, con un título que el ZIP no tiene.
    db.upsert_licitaciones_with_history(
        [Licitacion(id_externo=_ID_BLANES, titulo="Versión del feed", fuente="placsp_agregadas")],
        source="placsp_agregadas",
    )

    resultado = run_connector(agregadas.PlacspAgregadasHistorico(2026, 10))

    assert resultado.parsed == 3
    with db.connect_read() as c:
        titulos = dict(c.execute("SELECT id_externo, titulo FROM licitaciones").fetchall())
    assert titulos[_ID_BLANES] == "Versión del feed"
    assert len(titulos) == 4
    assert db.get_cursor("placsp_agregadas") is None
