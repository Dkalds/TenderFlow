"""Tests del conector PSCP Catalunya (RFC 20260611-1)."""

from __future__ import annotations

import functools
from types import SimpleNamespace
from unittest.mock import Mock

import pytest
import requests

import db.database as database
from config import settings
from config.keywords import TECHNOLOGY_KEYWORDS
from db.repositories import organo_adscripcion
from db.upsert import UpsertResult
from scraper.connectors import base, pscp
from scraper.connectors.base import ConnectorRunResult
from scraper.connectors.pscp import (
    KEYWORDS_AMBIGUAS,
    MOTIVO_ADMITIDA,
    MOTIVO_AMBIGUA_SIN_CPV_TI,
    MOTIVO_CPV_TI,
    MOTIVO_SIN_SENAL,
    PscpConnector,
    _fase_to_estado,
    _field,
    _number,
    adscripcion_de_registro,
    senal_tecnologica,
)
from tests.conectores_comun import REGISTRO_PSCP, UUID_PSCP, parsear_pscp, respuesta

# ── parse ────────────────────────────────────────────────────────────────────


def test_pscp_parse_anuncio_licitacion():
    parsed = parsear_pscp(pressupost_licitacio_sense="1250000.50")

    lic = parsed.licitacion
    assert lic.id_externo == "pscp:CTTI-2026-00123"
    assert lic.fuente == "pscp"
    assert lic.estado == "PUB"
    assert lic.titulo.startswith("Implantació i suport de SAP")
    assert lic.organo_contratacion.startswith("Centre de Telecomunicacions")
    assert lic.importe == 1250000.50
    assert lic.cpv == "72000000"  # primer CPV de la lista
    assert lic.fecha_publicacion == "2026-05-20"
    assert lic.fecha_limite == "2026-06-15"
    assert lic.url == REGISTRO_PSCP["enllac_publicacio"]["url"]
    assert lic.nuts_code == "ES511"  # codi_nuts real de la fila
    assert lic.ccaa == "Cataluña"
    assert "SAP" in (lic.tecnologia or "")
    assert (lic.procedimiento, lic.tramitacion, lic.duracion_valor) == (None, None, None)
    assert parsed.adjudicaciones == []


def test_pscp_parse_procedimiento_tramitacion_y_descripcion():
    lic = parsear_pscp(
        procediment="Obert simplificat",
        tipus_tramitacio="Urgència",
        denominacio="Contracte de serveis TIC 2026",
    ).licitacion
    assert (lic.procedimiento, lic.tramitacion) == ("9", "2")
    assert lic.descripcion == "Contracte de serveis TIC 2026"

    # Muchos órganos repiten el objeto en la denominación: no es otra descripción.
    repetida = parsear_pscp(denominacio=REGISTRO_PSCP["objecte_contracte"])
    assert repetida.licitacion.descripcion is None


@pytest.mark.parametrize(
    ("campos", "esperado"),
    [
        ({"durada_contracte": "1 any"}, (1, "ANN", None, None)),
        ({"durada_contracte": "2 anys"}, (2, "ANN", None, None)),
        ({"durada_contracte": "4 anys 9 mesos"}, (57, "MON", None, None)),
        ({"durada_contracte": "8 mesos"}, (8, "MON", None, None)),
        ({"durada_contracte": "45 dies"}, (45, "DAY", None, None)),
        (
            {"durada_contracte": "01/01/2027 a 31/12/2027"},
            (None, None, "2027-01-01", "2027-12-31"),
        ),
        # No caben en una unidad sin redondear, o no son una duración.
        ({"durada_contracte": "8 mesos 7 dies"}, (None, None, None, None)),
        ({"durada_contracte": "31/12/2027 a 01/01/2027"}, (None, None, None, None)),
        ({"durada_contracte": "01/01/2027 a 31/11/2027"}, (None, None, None, None)),
        ({"durada_contracte": "31/02/2027 a 31/12/2027"}, (None, None, None, None)),
        ({"durada_contracte": "Segons plec"}, (None, None, None, None)),
        # La de un lote: si vale para el expediente lo decide el lote de escritura.
        ({"durada_contracte": "2 anys", "numero_lot": "1"}, (2, "ANN", None, None)),
    ],
)
def test_pscp_parse_duracion(campos, esperado):
    lic = parsear_pscp(**campos).licitacion
    assert (lic.duracion_valor, lic.duracion_unidad, lic.fecha_inicio, lic.fecha_fin) == esperado


def test_pscp_parse_adjudicacion_crea_adjudicacion():
    parsed = parsear_pscp(
        fase_publicacio="Adjudicació",
        denominacio_adjudicatari="Seidor Consulting SL",
        identificacio_adjudicatari="B-61420352",
        import_adjudicacio_sense="990000",
        ofertes_rebudes="4",
        data_adjudicacio_contracte="2026-08-01T00:00:00.000",
    )

    assert parsed.licitacion.estado == "ADJ"
    (adj,) = parsed.adjudicaciones
    assert adj.nombre == "Seidor Consulting SL"
    assert adj.nif == "B-61420352"
    assert adj.importe_adjudicado == 990000.0
    assert adj.n_ofertas_recibidas == 4
    assert adj.fecha_adjudicacion == "2026-08-01"
    assert adj.licitacion_id == "pscp:CTTI-2026-00123"


@pytest.mark.parametrize(
    ("nombres", "nifs", "importes", "esperado"),
    [
        # Forma real de la API (expediente CS/CC00/1101277967/22/AMUP).
        pytest.param(
            "3M ESPAÑA SL||BARD DE ESPAÑA SLU||B.BRAUN MEDICAL,S.A.",
            "B28078020||B08780249||A08092744",
            "443444.49||9412.87||1022225.19",
            [
                ("3M ESPAÑA SL", "B28078020", 443444.49),
                ("BARD DE ESPAÑA SLU", "B08780249", 9412.87),
                ("B.BRAUN MEDICAL,S.A.", "A08092744", 1022225.19),
            ],
            id="uno-por-empresa",
        ),
        # `||` sin cifras: la API publica así los acuerdos marco sin importe.
        pytest.param(
            "A SL||B SL", "B1||B2", "||", [("A SL", "B1", None), ("B SL", "B2", None)], id="vacios"
        ),
        # Un importe para dos empresas: repartirlo lo contaría dos veces.
        pytest.param(
            "A SL||B SL",
            "B1||B2",
            "1000",
            [("A SL", "B1", None), ("B SL", "B2", None)],
            id="importe-sin-alinear",
        ),
        pytest.param(
            "A SL||B SL||C SL",
            "B1||B2",
            "1||2||3",
            [("A SL", None, 1.0), ("B SL", None, 2.0), ("C SL", None, 3.0)],
            id="nif-sin-alinear",
        ),
    ],
)
def test_varios_adjudicatarios_en_una_fila(nombres, nifs, importes, esperado):
    adjs = parsear_pscp(
        denominacio_adjudicatari=nombres,
        identificacio_adjudicatari=nifs,
        import_adjudicacio_sense=importes,
        ofertes_rebudes="3",
    ).adjudicaciones

    assert [(a.nombre, a.nif, a.importe_adjudicado) for a in adjs] == esperado
    assert {a.n_ofertas_recibidas for a in adjs} == {3}


@pytest.mark.parametrize(
    ("fecha", "guardada", "implausibles"),
    [
        # El cero de la epoch de Excel es una celda vacía: cae a la publicación.
        ("1899-12-30T00:00:00.000", "2026-05-20", 1),
        ("2026-08-20T00:00:00.000", "2026-08-20", 0),
        ("2026-02-31T00:00:00.000", "2026-05-20", 0),
    ],
)
def test_la_fecha_de_adjudicacion_imposible_se_descarta(fecha, guardada, implausibles):
    conector = PscpConnector(dataset_id="t-t")
    parsed = parsear_pscp(
        conector, denominacio_adjudicatari="Empresa SL", data_adjudicacio_contracte=fecha
    )

    assert [a.fecha_adjudicacion for a in parsed.adjudicaciones] == [guardada]
    assert conector.contadores_de_descarte()["pscp_fechas_implausibles"] == implausibles


def test_pscp_parse_sin_titulo_descarta():
    assert parsear_pscp(objecte_contracte=None) is None


@pytest.mark.parametrize(
    ("fase", "estado"),
    [
        ("Anunci de licitació", "PUB"),
        ("Anunci previ", "PRE"),
        ("Adjudicació", "ADJ"),
        ("Formalització", "RES"),
        ("Anul·lació", "ANUL"),
        (None, None),
        # Sin equivalente en PLACSP.
        ("Publicació agregada de contractes menors", "AGR"),
        ("Execució", "EJEC"),
        ("Expedient en avaluació", "EV"),
        ("Alerta futura", "PRE"),
        ("Consulta preliminar del mercat", "CPM"),
        ("Eva", "EV"),
        # Lo específico gana a lo genérico: es AGR, no ADJ.
        ("Publicació agregada d'adjudicacions", "AGR"),
        # El dato ya ingerido llegó cortado a 20 caracteres: migración v91 e
        # ingesta tienen que coincidir sobre él.
        ("EXPEDIENT EN AVALUAC", "EV"),
        ("PUBLICACIÓ AGREGADA ", "AGR"),
        # Desconocida: entera, plegada y en mayúsculas.
        (
            "Fase larguísima que no reconoce nadie todavía ",
            "FASE LARGUISIMA QUE NO RECONOCE NADIE TODAVIA",
        ),
    ],
)
def test_fase_to_estado(fase, estado):
    assert _fase_to_estado(fase) == estado


def test_field_candidates_y_number():
    record = {"pressupost_licitacio_amb": "1512500.61"}  # solo segundo candidato
    assert _field(record, "importe") == "1512500.61"
    assert _number({"pressupost_licitacio_sense": "1250000.50"}, "importe") == 1250000.50
    assert _number({"pressupost_licitacio_sense": "n/d"}, "importe") is None


def test_los_textos_llegan_sin_los_caracteres_que_xml_no_admite():
    lic = parsear_pscp(
        objecte_contracte="Suport\x0bSAP S/4HANA\x1f\ufffe",
        denominacio="Línia 1\nLínia\t2\x00",
    ).licitacion

    assert lic.titulo == "Suport SAP S/4HANA"
    assert lic.descripcion == "Línia 1\nLínia\t2"


@pytest.mark.parametrize("numero", ["NaN", "Infinity", "9" * 401, "1000000000000"])
def test_un_numero_ilegible_de_la_fila_queda_sin_informar(numero):
    parsed = parsear_pscp(
        denominacio_adjudicatari="Empresa SL",
        pressupost_licitacio_sense=numero,
        import_adjudicacio_sense=numero,
        ofertes_rebudes=numero,
    )

    (adj,) = parsed.adjudicaciones
    assert (parsed.licitacion.importe, parsed.licitacion.importe_base_sin_iva) == (None, None)
    assert (adj.importe_adjudicado, adj.n_ofertas_recibidas) == (None, None)


# ── La puerta tecnológica (C4.1 / D24): títulos reales con su CPV ────────────


@pytest.mark.parametrize(
    ("titulo", "cpv"),
    [
        ("Contracte del servei de manteniment correctiu i preventiu dels ascensors", "50750000-7"),
        (
            "COMPRA DE MATERIAL DE FERRETERIA PER A LA GERÈCNIA APICCC. CODI SAP 7107067",
            "44316000-8",
        ),
        ("SAP 30053588 MAQUINETA RASURAT 2 FULLA N/ESTÈRIL 1 ÚS", "33140000-3"),
        ("CABLE APPLE LIGHTNING USB-A 1m BLANC", "32000000-3"),
        # Con CPV de material informático (302): la corroboración es 48/72, no
        # «algo informático», precisamente por esto.
        ("Nou Apartat | Apple USB-C to Lightning Cable (1M) | Gastos de envio", "30230000-0"),
        ("ORDINADOR PORTÀTIL CODI SAP 7104412", "30213100-6"),
        (
            "Subministrament i instal·lació d'un teló (cortina) tallafocs tèxtil",
            "44480000-8||45343000-3",
        ),
        ("Subministrament a doll de PACS per al tractament de potabilització", "24312123-2"),
        ("api 20 enterobacterias.", "33696500-0"),
        ("Subministrament i posada en servei de bateries per ampliar el SAI del CPD", "31440000-2"),
        ("Subministrament de dos portasignatures corporatius per l'ICF", "30197000-6"),
    ],
)
def test_la_keyword_ambigua_con_cpv_ajeno_a_ti_no_entra(titulo, cpv):
    senal = senal_tecnologica(titulo, cpv)
    assert not senal.admitida
    assert senal.motivo == MOTIVO_AMBIGUA_SIN_CPV_TI


@pytest.mark.parametrize(
    ("titulo", "cpv", "tecnologia", "keyword"),
    [
        # Ambigua corroborada por un CPV 48/72 en cualquier posición de la lista.
        ("Servei manteniment mòduls Finances SAP", "72265000-0", "SAP", "sap"),
        (
            "Manteniment correctiu i evolutiu de l'aplicatiu d'inscripcions",
            "72212000-4",
            "DESARROLLO",
            "manteniment correctiu",
        ),
        (
            "Subministrament de quatre tallafocs de nova generació FortiGate",
            "30200000-1||30237130-9||48900000-7",
            "CIBERSEGURIDAD",
            "tallafocs",
        ),
        # O por el de equipo informático o su mantenimiento.
        ("Ampliació Cabina Backup del CPD de Cerdanyola", "30200000-1", "CLOUD_INFRA", "cpd"),
        ("Manteniment equipament hardware del CPD", "50312610-4", "CLOUD_INFRA", "cpd"),
        # Sin CPV no hay contradicción: conserva el beneficio de la duda.
        ("Manteniment SAP", None, "SAP", "sap"),
        # Una keyword no ambigua basta aunque el CPV sea absurdo (obra de puentes).
        (
            "renovació de subscripcions a Microsoft Office 365",
            "45221119-9",
            "MICROSOFT",
            "office 365",
        ),
        # `hana` no es ambigua: arrastra a `sap` con ella.
        ("Renovació emmagatzematge SAP HANA 2025", "30233180-6", "SAP", "sap"),
        # El apóstrofo curvo es como escribe la PSCP; el diccionario usa el recto.
        (
            "Servei de desenvolupament d\u2019aplicacions",
            "79000000-4",
            "DESARROLLO",
            "desenvolupament d'aplicacions",
        ),
    ],
)
def test_la_senal_legitima_sigue_entrando(titulo, cpv, tecnologia, keyword):
    senal = senal_tecnologica(titulo, cpv)
    assert senal.admitida
    assert senal.motivo == MOTIVO_ADMITIDA
    assert senal.tecnologias == (tecnologia,)
    assert keyword in senal.keywords


@pytest.mark.parametrize(
    ("titulo", "cpv", "motivo"),
    [
        # TI por CPV que no casa con el diccionario.
        ("Business starter anual i google workspace", "48218000-9", MOTIVO_CPV_TI),
        ("Programari factorial de l'1 de març a 1 d'abril", "48900000-7", MOTIVO_CPV_TI),
        ("MANTENIMENT LLIC XEN ORCHESTRA", "72267000-4", MOTIVO_CPV_TI),
        # El 48/72 puede no ir primero en la lista.
        ("Renovació anual", "30200000-1||72267000-4", MOTIVO_CPV_TI),
        # Sin CPV, limpieza y un portátil.
        ("Subministrament diversos", None, MOTIVO_SIN_SENAL),
        ("Subministrament diversos", "90910000-9", MOTIVO_SIN_SENAL),
        ("Subministrament diversos", "30213100-6", MOTIVO_SIN_SENAL),
    ],
)
def test_sin_keyword_solo_entra_por_cpv_ti_y_sin_etiquetas(titulo, cpv, motivo):
    senal = senal_tecnologica(titulo, cpv)
    assert senal.motivo == motivo
    assert senal.admitida == (motivo == MOTIVO_CPV_TI)
    assert (senal.tecnologias, senal.keywords) == ((), ())


def test_pscp_guarda_lote_en_adjudicaciones_y_acumula_varios_lotes() -> None:
    """Cada fila de lote de la PSCP conserva su ``lote_numero_raw`` y no pisa
    las adjudicaciones de los demás lotes del mismo expediente."""
    conector = PscpConnector(dataset_id="t-t")
    lote_pendiente = base._LoteDeIngesta(
        conector, ConnectorRunResult(source_id="pscp"), advances_incrementally=True
    )
    for numero, publicado in (("1", "Lot 1"), ("2", "Lote 2")):
        parsed = parsear_pscp(
            conector,
            numero_lot=publicado,
            denominacio=f"Lote {numero} SAP",
            denominacio_adjudicatari=f"Empresa {numero} S.L.",
            import_adjudicacio_sense="50000",
        )
        assert parsed.acumular_lotes is True
        assert [a.lote_numero_raw for a in parsed.adjudicaciones] == [numero]
        lote_pendiente.anadir(parsed)

    lic_id = parsed.licitacion.id_externo
    assert {lote.numero for lote in lote_pendiente.lotes_por_lic[lic_id]} == {"1", "2"}
    assert {a.lote_numero_raw for a in lote_pendiente.adj_por_lic[lic_id]} == {"1", "2"}


def test_cada_keyword_ambigua_existe_en_la_semilla() -> None:
    """Una keyword renombrada en el diccionario dejaría aquí una entrada muerta."""
    semilla = {kw.casefold() for kws in TECHNOLOGY_KEYWORDS.values() for kw in kws}
    assert not KEYWORDS_AMBIGUAS - semilla


@pytest.mark.parametrize(
    ("titulo", "cpv", "tecnologia", "sin_senal", "ambigua"),
    [
        ("Subministrament de reactius de laboratori", None, None, 1, 0),
        ("CABLE APPLE LIGHTNING USB-A 1m", "32000000-3", None, 0, 1),
        ("Llicencies de programari SAP", None, "SAP", 0, 0),
        # Se guarda el primer CPV, pero la puerta mira todos.
        ("Manteniment SAP", "50000000-5||72267000-4", "SAP", 0, 0),
    ],
)
def test_el_conector_acota_al_universo_tecnologico_y_cuenta_por_motivo(
    titulo, cpv, tecnologia, sin_senal, ambigua
):
    conector = PscpConnector(dataset_id="t-t")
    for _ in range(2):  # los contadores acumulan entre avisos
        parsed = parsear_pscp(conector, objecte_contracte=titulo, codi_cpv=cpv)

    assert (parsed and parsed.licitacion.tecnologia) == tecnologia
    contadores = conector.contadores_de_descarte()
    assert contadores["pscp_sin_senal_tecnologica"] == 2 * sin_senal
    assert contadores["pscp_keyword_ambigua_sin_cpv_ti"] == 2 * ambigua


def test_el_conector_persiste_lo_de_cpv_ti_como_en_placsp() -> None:
    """Sin `tecnologia` y con el `inclusion_reason` de PLACSP: fuera del Radar."""
    conector = PscpConnector(dataset_id="t-t")
    lic = parsear_pscp(
        conector, objecte_contracte="Llicències Google Workspace", codi_cpv="48218000-9"
    ).licitacion

    assert lic.tecnologia is None
    assert lic.raw_keywords is None
    assert lic.inclusion_reason == "cpv_ti_universe"
    assert lic.analysis_universe == "pscp_observed"
    assert conector.contadores_de_descarte()["pscp_sin_senal_tecnologica"] == 0


def test_los_contadores_llegan_al_resumen_del_run(pasada) -> None:
    """`descartadas` no distingue el acotado deliberado de un parser roto."""
    conector, _ = _con_sesion(
        [
            _fila(
                "A",
                objecte_contracte="Subministrament de reactius de laboratori",
                codi_cpv="33696500-0",
            )
        ]
    )

    resumen = base.run_connector(conector).as_dict()

    assert resumen["descartadas"] == 1
    assert resumen["pscp_sin_senal_tecnologica"] == 1
    assert resumen["pscp_keyword_ambigua_sin_cpv_ti"] == 0
    assert resumen["pscp_fechas_implausibles"] == 0


# ── fetch: cursor y paginación ───────────────────────────────────────────────

#: Una republicación completa deja millones de filas con la misma marca: el
#: recorrido avanza por `:id`, donde un reintento mal hecho perdería o repetiría filas.
_MARCA = "2026-07-13T13:26:08.273Z"


def _fila(expediente: str, **campos) -> dict:
    """Una fila que pasa la puerta, con la marca y el id que ordenan el recorrido."""
    return {
        **REGISTRO_PSCP,
        "codi_expedient": expediente,
        ":updated_at": _MARCA,
        ":id": f"row-{expediente.lower()}",
        **campos,
    }


def _nids(expedientes: str) -> list[str]:
    """Los ids naturales que el fetch deriva de ``_fila`` para cada letra."""
    return [f"{UUID_PSCP}:{expediente}" for expediente in expedientes]


def _cursor_en(expediente: str) -> dict:
    return {"last_seen_updated": _MARCA, "last_entry_id": f"row-{expediente.lower()}"}


class _SesionConGuion:
    """Contesta cada petición con el siguiente paso del guion.

    Un paso es una página (lista de filas), un estado HTTP o la excepción con
    la que ``requests`` se queda sin respuesta. Agotado el guion contesta
    ``siempre``; sin él, una petición de más es un fallo del test.
    """

    def __init__(self, *guion, siempre=None):
        self._guion = guion
        self._siempre = siempre
        self.calls: list[dict] = []

    def get(self, url, *, params, headers, timeout):
        n = len(self.calls)
        self.calls.append(params)
        paso = self._guion[n] if n < len(self._guion) else self._siempre
        assert paso is not None, f"petición {n + 1} fuera del guion: {params['$where']}"
        if isinstance(paso, BaseException):
            raise paso
        return respuesta([], paso) if isinstance(paso, int) else respuesta(paso)


def _con_sesion(*guion, siempre=None) -> tuple[PscpConnector, _SesionConGuion]:
    sesion = _SesionConGuion(*guion, siempre=siempre)
    return PscpConnector(dataset_id="abcd-1234", session=sesion), sesion


@pytest.fixture()
def esperas(monkeypatch):
    """Páginas de dos filas y ninguna espera real; devuelve las que se habrían dormido."""
    dormidas: list[float] = []
    monkeypatch.setattr(pscp._pedir_pagina.retry, "sleep", dormidas.append)
    monkeypatch.setattr(pscp, "_PAGE_SIZE", 2)
    monkeypatch.setattr(pscp, "_PAGE_PAUSE_S", 0)
    return dormidas


def test_pscp_since_devuelve_cursor_sin_solape():
    connector = PscpConnector(dataset_id="t-t")
    assert connector._since({"last_seen_updated": "2026-06-10T08:00:00.000"}) == (
        "2026-06-10T08:00:00.000"
    )
    assert len(connector._since(None)) == 10  # lookback por defecto YYYY-MM-DD


def test_pscp_fetch_sin_dataset_falla_claro(monkeypatch):
    monkeypatch.setattr(settings, "PSCP_DATASET_ID", "")
    with pytest.raises(RuntimeError, match="PSCP_DATASET_ID"):
        list(PscpConnector(dataset_id="").fetch(None))


def test_pscp_dataset_default_validado():
    # ybgg-dgi6 = "Contractació pública: publicacions a la PSCP" (portal oficial)
    assert PscpConnector().dataset_id == "ybgg-dgi6"


def test_pscp_fetch_pagina_por_cursor_y_no_por_offset(esperas):
    """``$offset`` degrada con el recorrido; se pagina por (``:updated_at``, ``:id``)."""
    marca_c = "2026-07-14T09:00:00.000Z"
    connector, sesion = _con_sesion(
        [_fila("A"), _fila("B")], [_fila("C", **{":updated_at": marca_c})]
    )

    notices = list(connector.fetch({"last_seen_updated": "2026-07-13"}))

    assert [n.natural_id for n in notices] == _nids("ABC")
    # El timestamp completo, sin truncar a fecha.
    assert connector.new_cursor() == {"last_seen_updated": marca_c, "last_entry_id": "row-c"}
    primera, segunda = sesion.calls
    assert "$offset" not in {*primera, *segunda}
    # Socrata rechaza con 400 un campo de sistema antes del wildcard.
    assert primera["$select"] == "*, :updated_at, :id"
    assert ":updated_at >= '2026-07-13'" in primera["$where"]
    # Desempate: sin `:id`, las filas con la misma marca que la última vista se perderían.
    assert f":updated_at = '{_MARCA}'" in segunda["$where"]
    assert ":id > 'row-b'" in segunda["$where"]


def test_pscp_cursor_avanza_entre_runs_con_timestamps_repetidos():
    """Sin persistir ``last_entry_id``, cada run reconsultaba desde el mismo punto."""
    run1, _ = _con_sesion([_fila("A"), _fila("B")])
    assert [n.natural_id for n in run1.fetch({"last_seen_updated": "2026-07-13"})] == _nids("AB")
    cursor = run1.new_cursor()
    assert cursor == _cursor_en("B")

    run2, sesion = _con_sesion([_fila("C")])
    assert [n.natural_id for n in run2.fetch(cursor)] == _nids("C")
    assert f":updated_at = '{_MARCA}'" in sesion.calls[0]["$where"]
    assert ":id > 'row-b'" in sesion.calls[0]["$where"]


# ── fetch: reintento por página (issue #408) ─────────────────────────────────

#: El mensaje literal del issue: el de urllib3, que `requests` no retoca.
_READ_TIMEOUT = (
    "HTTPSConnectionPool(host='analisi.transparenciacatalunya.cat', port=443): "
    "Read timed out. (read timeout=60)"
)
_CORTE = requests.exceptions.ChunkedEncodingError(
    "Connection broken: IncompleteRead(8192 bytes read, 11817 more expected)"
)


@pytest.mark.parametrize(
    "tropiezo",
    [
        pytest.param(requests.ReadTimeout(_READ_TIMEOUT), id="read-timeout"),
        pytest.param(requests.ConnectTimeout("timed out."), id="connect-timeout"),
        pytest.param(requests.ConnectionError("Connection aborted."), id="conexion"),
        pytest.param(_CORTE, id="cuerpo-cortado"),
        429,
        500,
        502,
        503,
        504,
    ],
)
def test_un_tropiezo_en_una_pagina_se_reintenta_sin_perder_ni_repetir_avisos(esperas, tropiezo):
    conector, sesion = _con_sesion(
        [_fila("A"), _fila("B")], tropiezo, [_fila("C"), _fila("D")], [_fila("E")]
    )

    avisos = [n.natural_id for n in conector.fetch({"last_seen_updated": "2026-07-13"})]

    assert avisos == _nids("ABCDE")
    # El reintento pide la MISMA página: el cursor no se mueve hasta que se ha servido entera.
    assert len(sesion.calls) == 4
    assert sesion.calls[2] == sesion.calls[1]
    assert ":id > 'row-b'" in sesion.calls[1]["$where"]
    assert ":id > 'row-d'" in sesion.calls[3]["$where"]
    assert conector.new_cursor() == _cursor_en("E")
    assert len(esperas) == 1


def test_un_fallo_que_no_cede_agota_los_intentos_y_sale_el_error_original(esperas):
    caida = requests.ReadTimeout(_READ_TIMEOUT)
    conector, sesion = _con_sesion([_fila("A"), _fila("B")], siempre=caida)

    vistos = []
    with pytest.raises(requests.ReadTimeout) as fallo:
        for aviso in conector.fetch({"last_seen_updated": "2026-07-13"}):
            vistos.append(aviso.natural_id)

    # El error de siempre y no un ``RetryError`` que lo envuelva: ``run_connector``
    # lo registra con ``str(e)``, y ese texto es por el que se reconoce el fallo.
    assert fallo.value is caida
    assert len(sesion.calls) == 1 + 4
    # Lo servido antes de la caída ya salió, y el cursor se queda en ello.
    assert vistos == _nids("AB")
    assert conector.new_cursor() == _cursor_en("B")


@pytest.mark.parametrize("status", [400, 401, 403, 404])
def test_un_4xx_que_no_pide_esperar_se_pide_una_sola_vez(esperas, status):
    """Socrata contesta 400 a un SoQL mal formado: repetirlo da lo mismo."""
    conector, sesion = _con_sesion(siempre=status)

    with pytest.raises(requests.HTTPError) as fallo:
        list(conector.fetch(None))

    assert fallo.value.response.status_code == status
    assert len(sesion.calls) == 1
    assert esperas == []


def test_los_intentos_y_las_esperas_son_los_del_reintento_compartido(esperas):
    conector, sesion = _con_sesion(siempre=503)

    with pytest.raises(requests.HTTPError) as fallo:
        list(conector.fetch(None))

    assert fallo.value.response.status_code == 503
    assert len(sesion.calls) == 4
    # 2, 4 y 8 s, cada una con hasta 2 s de jitter.
    assert [minimo <= e <= minimo + 2 for e, minimo in zip(esperas, (2, 4, 8), strict=True)] == [
        True
    ] * 3


def test_un_cuerpo_que_siempre_se_corta_acaba_en_error_de_conexion(esperas):
    """``requests`` no da el corte a medio cuerpo como ``ConnectionError``; el conector sí."""
    conector, sesion = _con_sesion(siempre=_CORTE)

    with pytest.raises(requests.ConnectionError) as fallo:
        list(conector.fetch(None))

    assert fallo.value.__cause__ is _CORTE
    assert "IncompleteRead" in str(fallo.value)
    assert len(sesion.calls) == 4


# ── main() de punta a punta, sin Postgres ────────────────────────────────────


@pytest.fixture()
def pasada(monkeypatch, esperas):
    """``main()`` con el runner de verdad, y lo que habría escrito en Postgres.

    Lotes de tres con páginas de dos: un fallo en la tercera página pilla un
    aviso en memoria, que es el caso que interesa mirar.
    """
    escrito = SimpleNamespace(lotes=[], cursores=[], fallos=[])

    def upsert(licitaciones, *, source):
        ids = [lic.id_externo for lic in licitaciones]
        escrito.lotes.append(ids)
        return UpsertResult(inserted=ids, modified=[], unchanged=[])

    def record_failure(run_id, fuente, exc, **k):
        escrito.fallos.append((k["scope"], str(exc)))

    monkeypatch.setattr(database, "init_db", lambda: None)
    monkeypatch.setattr(database, "close_pool", lambda: None)
    monkeypatch.setattr(base, "get_cursor", lambda source_id: None)
    monkeypatch.setattr(base, "set_cursor", lambda source_id, **c: escrito.cursores.append(c))
    monkeypatch.setattr(base, "upsert_licitaciones_with_history", upsert)
    monkeypatch.setattr(base, "record_failure", record_failure)
    monkeypatch.setattr(base, "record_source_started", lambda source_id: None)
    monkeypatch.setattr(base, "_record_source_completed", lambda result: None)
    monkeypatch.setattr(base, "_post_ingestion", lambda *a, **k: None)
    monkeypatch.setattr(base, "run_connector", functools.partial(base.run_connector, batch_size=3))

    def ejecutar(sesion) -> int:
        """La invocación de ``scrape-daily.yml``.

        Con ``--desde`` es una relectura (``tests/test_relectura_pscp.py``): no escribe
        por lotes ni mueve el cursor.
        """
        monkeypatch.setattr(pscp, "PscpConnector", functools.partial(PscpConnector, session=sesion))
        return pscp.main(["--dataset", "abcd-1234"])

    escrito.ejecutar = ejecutar
    return escrito


def test_la_pasada_con_un_timeout_puntual_termina_bien_y_escribe_cada_aviso_una_vez(pasada):
    _, sesion = _con_sesion(
        [_fila("A"), _fila("B")],
        requests.ReadTimeout(_READ_TIMEOUT),
        [_fila("C"), _fila("D")],
        [_fila("E")],
    )

    assert pasada.ejecutar(sesion) == 0

    assert pasada.lotes == [[f"pscp:{n}" for n in _nids(lote)] for lote in ("ABC", "DE")]
    assert pasada.fallos == []
    assert pasada.cursores[-1] == _cursor_en("E")


def test_la_pasada_con_la_fuente_caida_sigue_fallando_y_conserva_lo_ya_escrito(pasada):
    """El cursor avanza con cada lote: el aviso que quedó en memoria se vuelve a pedir."""
    _, sesion = _con_sesion(
        [_fila("A"), _fila("B")],
        [_fila("C"), _fila("D")],
        siempre=requests.ReadTimeout(_READ_TIMEOUT),
    )

    assert pasada.ejecutar(sesion) == 1

    assert len(sesion.calls) == 2 + 4
    assert pasada.fallos == [("fetch", _READ_TIMEOUT)]
    assert pasada.lotes == [[f"pscp:{nid}" for nid in _nids("ABC")]]
    assert pasada.cursores == [_cursor_en("C")]


# ── id_externo estable: `codi_expedient` acotado por la ficha ────────────────

_OTRO_UUID = "9d8c7b6a-5f4e-4d3c-8b2a-1f0e9d8c7b6a"


def _ficha(uuid: str, publicacion: str) -> dict:
    return {"url": f"https://contractaciopublica.cat/ca/detall-publicacio/{uuid}/{publicacion}"}


@pytest.mark.parametrize(
    ("campos", "natural_id"),
    [
        # Texto libre de cada órgano: el Clínic escribió ahí el procedimiento.
        pytest.param({"codi_expedient": "Obert"}, f"{UUID_PSCP}:Obert", id="categorico"),
        # «2026/18» lo usan la UB y Viladecans.
        pytest.param(
            {"codi_expedient": "2026/18", "enllac_publicacio": _ficha(_OTRO_UUID, "300000001")},
            f"{_OTRO_UUID}:2026/18",
            id="mismo-codi-en-otro-organo",
        ),
        # Los menores agregados comparten ficha: el UUID solo no basta.
        pytest.param(
            {"codi_expedient": "INFORMA D&B"}, f"{UUID_PSCP}:INFORMA D&B", id="misma-ficha"
        ),
        # El número final es de la publicación: cada fase conserva el id del expediente.
        pytest.param(
            {
                "codi_expedient": "Obert",
                "fase_publicacio": "Adjudicació",
                "enllac_publicacio": _ficha(UUID_PSCP.upper(), "300099999"),
            },
            f"{UUID_PSCP}:Obert",
            id="otra-fase",
        ),
        pytest.param({"codi_expedient": ""}, UUID_PSCP, id="sin-codi"),
    ],
)
def test_el_id_es_el_codi_acotado_por_la_ficha(campos, natural_id):
    conector, _ = _con_sesion([_fila("X", **campos)])

    [aviso] = conector.fetch(None)

    assert aviso.natural_id == natural_id
    parsed = conector.parse(aviso)
    assert parsed is not None
    assert parsed.licitacion.id_externo == f"pscp:{natural_id}"


def test_sin_ficha_pscp_se_descarta_y_se_cuenta():
    conector, _ = _con_sesion([_fila("X", enllac_publicacio={"url": "https://example.cat/x"})])

    assert list(conector.fetch(None)) == []
    assert conector.contadores_de_descarte()["pscp_sin_identificador"] == 1


# ── De quién depende cada organismo ──────────────────────────────────────────

_GENERALITAT = "Departaments i sector públic de la Generalitat de Catalunya"
_VISTO = "2026-12-30T00:00:00+00:00"


@pytest.mark.parametrize(
    ("organo", "registro", "cadena", "sector"),
    [
        (
            "Institut Català de la Salut",
            {"nom_departament_ens": "Departament de Salut", "nom_ambit": _GENERALITAT},
            ("Departament de Salut", _GENERALITAT),
            "sanidad",
        ),
        (
            "Universitat Pompeu Fabra",
            {"nom_ambit": "Universitats"},
            ("Universitats",),
            "educacion",
        ),
    ],
    ids=["con_departamento", "sin_departamento"],
)
def test_adscripcion_pscp(organo, registro, cadena, sector):
    fila = adscripcion_de_registro({"nom_organ": organo, **registro}, _VISTO)
    assert fila.clave == f"pscp:{organo}"
    assert (fila.cadena, fila.ministerio, fila.sector) == (cadena, None, sector)


@pytest.mark.parametrize(
    "registro",
    [
        {"nom_unitat": "Una unitat", "nom_ambit": "Universitats"},  # el órgano salió de otro campo
        {"nom_organ": "Ajuntament de Reus"},  # nada que decir de él
    ],
)
def test_adscripcion_pscp_sin_datos_devuelve_none(registro):
    assert adscripcion_de_registro(registro, _VISTO) is None


def test_ingerir_pscp_guarda_de_quien_depende_su_organismo(db):
    conector = PscpConnector(dataset_id="test-test")
    parsed = parsear_pscp(conector, **{":updated_at": _MARCA, "nom_ambit": _GENERALITAT})

    assert parsed.adscripcion.clave == f"pscp:{parsed.licitacion.organo_contratacion}"
    assert parsed.adscripcion.visto_en == _MARCA

    base.escribir_relectura(conector, [parsed])
    assert organo_adscripcion.claves_pendientes() == set()


def test_leer_organismos_en_una_consulta_y_prefiere_la_fila_con_departamento():
    ics = {"nom_organ": "ICS", "nom_ambit": _GENERALITAT}
    sesion = Mock()
    sesion.get.return_value = respuesta(
        [{**ics, "nom_departament_ens": "Departament de Salut"}, ics, {"nom_ambit": _GENERALITAT}]
    )

    (fila,) = PscpConnector(
        dataset_id="test-test", domain="d.cat", session=sesion
    ).leer_organismos()

    assert fila.cadena == ("Departament de Salut", _GENERALITAT)
    campos = "nom_organ,nom_departament_ens,nom_ambit"
    sesion.get.assert_called_once()
    assert sesion.get.call_args.args == ("https://d.cat/resource/test-test.json",)
    assert sesion.get.call_args.kwargs["params"] == {
        "$select": campos,
        "$group": campos,
        "$limit": "50000",
    }
