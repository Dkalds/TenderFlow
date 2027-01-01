"""Las etiquetas de tecnología se miden y se corrigen solas, contra Postgres.

El simulacro es ``test_simulacro_…``: se siembra una palabra de serie que falla, la
muestra semanal la mide, se apaga, las etiquetas que puso desaparecen, y al mejorar
vuelve. Solo se simulan lo que contesta NVIDIA, el clasificador y el paso de los días.
"""

from __future__ import annotations

import json
from collections.abc import Callable, Iterator
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from typing import Any
from unittest.mock import MagicMock

import pytest

from db import registros_mantenimiento as registros
from db.database import connect
from db.repositories.tecnologia_pliego import TechSignal, TecnologiaPliegoRepository
from db.repositories.tecnologias_keywords import TecnologiasKeywordsRepository
from scheduler.jobs.documentos_embeddings import _run_tech_signal_phase
from scheduler.jobs.informe_mensual import _etiquetas_tecnologia
from scraper.puerta_tecnologica import senal_tecnologica
from services import examen_nivel1 as examen
from services import lectura_pliego, muestra_tecnologias, sap_sin_mencion, tech_signal
from services import tecnologias_auto as auto
from services import tecnologias_diccionario as dicc
from services.ml.tech_classifier import TechnologyClassifier as _CLASIFICADOR
from shared.tender_facts import (
    EvidenceRef,
    TechnologyMention,
    TenderFactSheet,
    TenderFactSheetRecord,
)

_PAREJA = ("casa-a/uno", "casa-b/dos")
_CLAVE = "|".join(_PAREJA)
_RELLENO = "El contratista entregará los trabajos en el plazo que fije la dirección del contrato. "
_HOY = datetime.now(UTC).date()


@pytest.fixture(autouse=True)
def _bd(tmp_db: Any, monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    """El clasificador no pone ninguna etiqueta: aquí todas salen del pliego."""
    _clasificador(monkeypatch, {"GIS": 0.01})
    dicc.invalidar()
    yield
    dicc.invalidar()


def _clasificador(monkeypatch: pytest.MonkeyPatch, scores: dict[str, float]) -> None:
    clf = MagicMock()
    clf.predict_batch.side_effect = lambda items: [
        {"scores": scores, "thresholds": dict.fromkeys(scores, 0.6)} for _ in items
    ]
    clase = MagicMock()
    clase.load.return_value = clf
    monkeypatch.setattr("services.ml.tech_classifier.TechnologyClassifier", clase)


def _contrato(
    id_: str,
    pliego: str | list[str] | None = None,
    *,
    titulo: str = "Servicio de apoyo",
    organo: str | None = None,
    tecnologia: str | None = None,
    ocr: bool = False,
    otro_documento: str | None = None,
    administrativo: str | list[str] | None = None,
    lote: str | None = None,
) -> None:
    """``pliego`` y ``administrativo``, como lista, son las páginas de su documento."""
    with connect() as c:
        c.execute(
            "INSERT INTO licitaciones (id_externo, titulo, cpv, organo_contratacion, tecnologia, "
            "fuente, fecha_extraccion) VALUES (%s, %s, '72000000', %s, %s, 'placsp', "
            "CURRENT_TIMESTAMP)",
            (id_, titulo, organo or f"Órgano de {id_}", tecnologia),
        )
        if otro_documento:
            c.execute(
                "INSERT INTO documentos (licitacion_id, tipo, uri, status) "
                "VALUES (%s, 'additional', %s, %s)",
                (id_, f"https://example.com/{id_}-anexo.pdf", otro_documento),
            )
        if lote:
            c.execute(
                "INSERT INTO lotes (licitacion_id, numero, titulo, fecha_extraccion) "
                "VALUES (%s, '1', %s, '2026-01-01')",
                (id_, lote),
            )
        for tipo, contenido in (("technical", pliego), ("legal", administrativo)):
            if contenido is None:
                continue
            doc = c.execute(
                "INSERT INTO documentos (licitacion_id, tipo, uri, status) "
                "VALUES (%s, %s, %s, 'extracted') RETURNING id",
                (id_, tipo, f"https://example.com/{id_}-{tipo}.pdf"),
            ).fetchone()
            assert doc is not None
            paginas = [contenido] if isinstance(contenido, str) else contenido
            for n, texto in enumerate(paginas, start=1):
                c.execute(
                    "INSERT INTO documento_pages (documento_id, page_number, texto, start_offset, "
                    "end_offset, ocr) VALUES (%s, %s, %s, 0, 10, %s)",
                    (doc[0], n, texto, ocr),
                )


def _confirma(id_: str, tecnologia: str) -> None:
    with connect() as c:
        c.execute(
            "INSERT INTO ml_feedback (expediente, relevante, nota, created_at, source, tecnologia) "
            "VALUES (%s, 1, '', '2026-12-01T00:00:00+00:00', 'revision_ti', %s)",
            (id_, tecnologia),
        )


def _etiquetas(id_: str) -> str | None:
    with connect() as c:
        fila = c.execute(
            "SELECT ml_tecnologias FROM licitaciones WHERE id_externo = %s", (id_,)
        ).fetchone()
    assert fila is not None
    return fila[0] or None


def _lector(
    monkeypatch: pytest.MonkeyPatch, contesta: Callable[[str, str], bool | None]
) -> list[str]:
    """Los dos lectores de siempre, con el control de «es TI» aprobado. Devuelve lo leído."""
    leidos: list[str] = []

    def _lee(texto: str, tecs: list[str], *, model: str) -> dict[str, bool | None]:
        if model == _PAREJA[0]:
            leidos.append(texto)
        return {t: contesta(t, texto.lower()) for t in tecs}

    monkeypatch.setattr(lectura_pliego, "leer_tecnologias", _lee)
    monkeypatch.setattr(
        examen,
        "pareja_controlada",
        lambda seguir, pasada, salvo=(): examen.Lector(_PAREJA, seguir, pasada),
    )
    return leidos


def _trimestre(hasta: date) -> None:
    for semana in reversed(range(muestra_tecnologias.SEMANAS)):
        pasada = muestra_tecnologias.ampliar(
            seguir=lambda: True, hoy=hasta - timedelta(weeks=semana)
        )
        assert pasada.completa, pasada


def _votos(
    *,
    titulo: dict[str, list[int]] | None = None,
    pliego: dict[str, list[int]] | None = None,
    control: tuple[int, int] = (40, 40),
    controles: int = 40,
    casos: int = 100,
) -> None:
    """Una semana ya leída. ``control``: aciertos de ``controles`` en cada clase."""
    recuento = muestra_tecnologias.Recuento(
        casos=casos,
        titulo=titulo or {},
        pliego=pliego or {},
        control={
            clase: [controles, controles, bien]
            for clase, bien in zip(("nombrada", "ajena"), control, strict=True)
        },
    )
    lunes = _HOY - timedelta(days=_HOY.weekday())
    muestra_tecnologias._guardar(f"{lunes}|{_CLAVE}", recuento, ok=True)


def _pasada() -> auto.ResumenPasada:
    dicc.invalidar()
    return auto.ejecutar()


def _pone_sap(texto: str) -> bool:
    return "SAP" in dicc.matches_technology(texto)[1]


# ── El simulacro ────────────────────────────────────────────────────────────


def test_simulacro_una_palabra_mala_se_apaga_se_quitan_sus_etiquetas_y_vuelve(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(muestra_tecnologias, "MIN_CASOS", 1)
    mala = f"Se citan Fiori, el Fiori y su Fiori. {_RELLENO * 50}"
    buena = f"Soporte de Salesforce. Salesforce está en uso. Usan Salesforce. {_RELLENO * 50}"
    ids = [f"M{i}" for i in range(50)] + [f"B{i}" for i in range(60)]
    for id_ in ids:
        _contrato(
            id_,
            mala if id_[0] == "M" else buena,
            titulo="Asistencia" if id_[0] == "M" else "Soporte de Salesforce",
            tecnologia=None if id_[0] == "M" else "SALESFORCE",
        )
    _run_tech_signal_phase(licitacion_ids=ids)
    assert _etiquetas("M0") == "SAP"

    acierta = {"SAP": False}
    _lector(
        monkeypatch,
        lambda tec, texto: acierta["SAP"] if tec == "SAP" else tec.lower() in texto,
    )
    _trimestre(_HOY)
    leido = muestra_tecnologias.ventana()
    assert len(leido.semanas_completas) == muestra_tecnologias.SEMANAS
    assert leido.aptos == [_CLAVE]
    assert leido.total.casos == len(ids), "un voto por órgano, y ninguno dos veces"
    assert leido.total.pliego["SAP|fiori"] == [0, 50]

    resumen = _pasada()
    assert resumen["apagadas"] == ["SAP:fiori (pliego)"]
    # En los títulos no se ha visto que falle.
    assert _pone_sap("Mantenimiento de Fiori")
    # Se vuelven a puntuar los pliegos donde sale, no los demás, y la etiqueta que nadie
    # sostiene se va.
    pendientes = TecnologiaPliegoRepository().list_licitaciones_pending_signal(
        signal_version=dicc.vigente_sin_automaticos()[1]
    )
    assert sorted(pendientes) == sorted(i for i in ids if i[0] == "M")
    _run_tech_signal_phase(licitacion_ids=pendientes)
    assert tech_signal.deshacer_etiquetas_sin_senal() == 50
    assert (_etiquetas("M0"), _etiquetas("B0")) == (None, "SALESFORCE")
    assert tech_signal.deshacer_etiquetas_sin_senal() == 0
    # Aunque ya no ponga la etiqueta, la palabra se sigue midiendo.
    (precision, _sap) = _etiquetas_tecnologia(datetime.now(UTC))
    assert "palabras apagadas: SAP:fiori (pliego)" in precision.nota
    assert _pasada()["apagadas"] == []

    acierta["SAP"] = True
    despues = _HOY + timedelta(weeks=muestra_tecnologias.SEMANAS)
    _trimestre(despues)
    ventana = muestra_tecnologias.ventana
    monkeypatch.setattr(muestra_tecnologias, "ventana", lambda: ventana(despues))
    assert _pasada()["encendidas"] == ["SAP:fiori"]
    _run_tech_signal_phase(licitacion_ids=ids)
    assert _etiquetas("M0") == "SAP"


# ── Cuándo se apaga y cuándo no ─────────────────────────────────────────────


def test_la_que_falla_en_los_titulos_se_apaga_en_todas_partes(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _votos(titulo={"SAP|fiori": [4, 20]}, pliego={"SAP|fiori": [0, 20]})
    assert _pasada()["apagadas"] == ["SAP:fiori (pliego)"], "la peor medida va primero"
    assert _pasada()["apagadas"] == ["SAP:fiori (todo)"]

    assert not _pone_sap("Mantenimiento de Fiori")
    assert _pone_sap("Mantenimiento de ABAP")
    assert senal_tecnologica("Mantenimiento de Fiori", "72000000").tecnologias == ()


def test_el_clasificador_guardado_tampoco_usa_la_apagada(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Sus palabras viajan en el ``.pkl``, que puede ser de antes de apagarla."""
    monkeypatch.setattr("services.ml.tech_classifier.TechnologyClassifier", _CLASIFICADOR)
    clf = _CLASIFICADOR()
    clf._fallback_keywords = {"SAP": ["Fiori", "abap", "ariba"]}
    clf.save(path=tmp_path / "m.pkl")
    # «ariba» solo falla en los pliegos, y el clasificador no los lee.
    _votos(titulo={"SAP|fiori": [0, 40]}, pliego={"SAP|ariba": [0, 40]})
    assert len(_pasada()["apagadas"]) == 2

    servido = _CLASIFICADOR.load(path=tmp_path / "m.pkl")
    assert servido._fallback_keywords["SAP"] == ["abap", "ariba"]


@pytest.mark.parametrize(
    ("votos", "control"),
    [
        # Cuatro de cuatro mal no es una medida.
        ([0, 4], (40, 40)),
        ([0, 15], (40, 40)),
        # Mala en la muestra, pero aún puede ser mejor que el corte.
        ([10, 20], (40, 40)),
        # Los lectores no aprueban su control en una de las dos clases.
        ([0, 40], (20, 40)),
        ([0, 40], (40, 20)),
    ],
)
def test_en_duda_no_se_apaga(votos: list[int], control: tuple[int, int]) -> None:
    _votos(titulo={"SAP|fiori": votos}, pliego={"SAP|fiori": votos}, control=control)
    assert _pasada()["apagadas"] == []
    assert _pone_sap("Mantenimiento de Fiori")


def test_apaga_cinco_por_semana_empezando_por_las_peores() -> None:
    palabras = ["fiori", "abap", "netweaver", "solman", "ariba", "hana"]
    _votos(titulo={f"SAP|{p}": [i, 40] for i, p in enumerate(palabras)})
    assert _pasada()["apagadas"] == [f"SAP:{p} (todo)" for p in palabras[:5]]
    assert _pasada()["apagadas"] == ["SAP:hana (todo)"]


def test_lo_que_diga_una_persona_manda() -> None:
    repo = TecnologiasKeywordsRepository()
    malas = {"SAP|fiori": [0, 40], "SAP|abap": [0, 40]}
    _votos(titulo=malas)
    assert len(_pasada()["apagadas"]) == 2

    # Una la da por retirada alguien, cuando aún manda la lista del código.
    assert repo.desactivar(tecnologia="SAP", keyword="abap")
    dicc.invalidar()
    assert not _pone_sap("Mantenimiento de ABAP")
    assert "abap" not in dicc.con_apagados()["SAP"]
    # La otra la vuelve a poner, como lo hace `/ops`.
    dicc.asegurar_copia_editable()
    repo.upsert(tecnologia="SAP", keyword="Fiori", origen="manual")
    assert repo.apagados() == {}
    assert _pasada()["apagadas"] == []
    assert _pone_sap("Mantenimiento de Fiori")
    assert not _pone_sap("Mantenimiento de ABAP")

    _votos(titulo={"SAP|fiori": [0, 40], "SAP|abap": [40, 40]})
    resumen = _pasada()
    assert (resumen["apagadas"], resumen["encendidas"]) == ([], [])


def test_copiar_la_lista_de_serie_no_enciende_lo_apagado() -> None:
    _votos(titulo={"SAP|fiori": [0, 40]}, pliego={"SAP|abap": [0, 40]})
    assert len(_pasada()["apagadas"]) == 2
    TecnologiasKeywordsRepository().sembrar(dicc.semilla())
    dicc.invalidar()

    assert not _pone_sap("Mantenimiento de Fiori")
    assert _pone_sap("Mantenimiento de ABAP")
    assert "abap" not in dicc.vigente_sin_automaticos()[0]["SAP"]

    _votos(titulo={"SAP|fiori": [40, 40]}, pliego={"SAP|abap": [40, 40]})
    assert sorted(_pasada()["encendidas"]) == ["SAP:abap", "SAP:fiori"]
    assert _pone_sap("Mantenimiento de Fiori")
    assert "abap" in dicc.vigente_sin_automaticos()[0]["SAP"]


@pytest.mark.parametrize("en_tabla", [False, True])
def test_la_que_se_recupera_en_los_titulos_no_vuelve_a_los_pliegos_si_alli_falla(
    en_tabla: bool,
) -> None:
    if en_tabla:
        TecnologiasKeywordsRepository().sembrar(dicc.semilla())
    _votos(titulo={"SAP|fiori": [0, 40]}, pliego={"SAP|fiori": [1, 40]})
    assert _pasada()["apagadas"] == ["SAP:fiori (todo)"]
    _votos(titulo={"SAP|fiori": [40, 40]}, pliego={"SAP|fiori": [0, 40]})
    resumen = _pasada()
    assert (resumen["apagadas"], resumen["encendidas"]) == ([], ["SAP:fiori (solo títulos)"])
    assert _pone_sap("Mantenimiento de Fiori")
    assert "fiori" not in [k.lower() for k in dicc.vigente_sin_automaticos()[0]["SAP"]]
    resumen = _pasada()
    assert (resumen["apagadas"], resumen["encendidas"]) == ([], [])


def test_lo_que_fallan_los_lectores_no_se_le_carga_a_la_palabra() -> None:
    """Una palabra que acierta el 75 %, leída por una pareja que ve el 85 % de lo que hay."""
    flojos = {"control": (340, 400), "controles": 400}
    _votos(titulo={"SAP|fiori": [640, 1000]}, **flojos)
    assert _pasada()["apagadas"] == []
    _votos(titulo={"SAP|fiori": [400, 1000]}, **flojos)
    assert _pasada()["apagadas"] == ["SAP:fiori (todo)"]
    # Con la misma cuenta puede volver.
    _votos(titulo={"SAP|fiori": [700, 1000]}, **flojos)
    assert _pasada()["encendidas"] == ["SAP:fiori"]


# ── Volver a puntuar ────────────────────────────────────────────────────────


def test_lo_que_no_se_ha_puntuado_nunca_va_delante_del_repaso() -> None:
    antiguas = [f"A{i}" for i in range(4)]
    for id_ in antiguas:
        _contrato(id_, _SIN_SAP)
    for id_ in ("A3", "A1", "A0", "A2"):
        _run_tech_signal_phase(licitacion_ids=[id_])
    _contrato("Z-nueva", _SIN_SAP)
    with connect() as c:
        c.execute(
            "UPDATE documentos SET fetched_at = '2999-01-01T00:00:00+00:00' "
            "WHERE licitacion_id = 'A2'"
        )
    pendientes = TecnologiaPliegoRepository().list_licitaciones_pending_signal(
        signal_version="otra"
    )
    # Después, la que tiene un documento nuevo, y el repaso por la más antigua.
    assert pendientes == ["Z-nueva", "A2", "A3", "A1", "A0"]


def _ficha_que_nombra(**citas: str) -> TenderFactSheetRecord:
    """La ficha de L1 con esas tecnologías, cada una con su cita."""
    return TenderFactSheetRecord(
        licitacion_id="L1",
        status="extracted",
        extraction_version="tender-facts-v6",
        facts=TenderFactSheet(
            technologies=[
                TechnologyMention(
                    name=nombre,
                    description=nombre,
                    confidence=0.9,
                    evidence=[EvidenceRef(documento_id=1, page_number=1, quote=cita)],
                )
                for nombre, cita in citas.items()
            ]
        ),
        updated_at="2026-12-31T00:00:00+00:00",
    )


@pytest.mark.parametrize(
    ("relectura", "quedan"),
    [
        ({"SAP": "Memoria técnica: hasta 40 puntos"}, None),
        ({}, None),
        ({"Salesforce": "soporte de Salesforce"}, "SALESFORCE"),
    ],
)
def test_lo_que_la_relectura_de_la_ficha_ya_no_sostiene_pierde_su_etiqueta(
    relectura: dict[str, str], quedan: str | None
) -> None:
    _contrato("L1", _SIN_SAP)
    tech_signal.ingest_llm_technologies(
        _ficha_que_nombra(SAP="soporte de SAP ERP", Salesforce="soporte de Salesforce")
    )
    assert _etiquetas("L1") == "SALESFORCE,SAP"

    tech_signal.ingest_llm_technologies(_ficha_que_nombra(**relectura))

    senales = TecnologiaPliegoRepository().list_for_licitacion("L1")
    assert [s["tecnologia"] for s in senales] == ([quedan] if quedan else [])
    assert tech_signal.deshacer_etiquetas_sin_senal() == 1
    assert _etiquetas("L1") == quedan
    assert tech_signal.deshacer_etiquetas_sin_senal() == 0


def test_la_relectura_de_la_ficha_no_quita_lo_que_dicen_las_palabras_del_pliego() -> None:
    _contrato("L1", f"{'Salesforce. ' * 3}{_SIN_SAP}")
    _run_tech_signal_phase(licitacion_ids=["L1"])
    tech_signal.ingest_llm_technologies(_ficha_que_nombra(Salesforce="soporte de Salesforce"))
    tech_signal.ingest_llm_technologies(_ficha_que_nombra())
    assert tech_signal.deshacer_etiquetas_sin_senal() == 0
    assert _etiquetas("L1") == "SALESFORCE"


def test_rehacer_conserva_lo_que_confirmo_una_persona() -> None:
    _contrato("L1", f"{'Fiori. ' * 3}{'Salesforce. ' * 3}{_SIN_SAP}")
    _run_tech_signal_phase(licitacion_ids=["L1"])
    assert _etiquetas("L1") == "SALESFORCE,SAP"
    _confirma("L1", "SAP")
    _votos(pliego={"SAP|fiori": [0, 40], "SALESFORCE|salesforce": [0, 40]})
    assert len(_pasada()["apagadas"]) == 2
    _run_tech_signal_phase(licitacion_ids=["L1"])
    assert tech_signal.deshacer_etiquetas_sin_senal() == 1
    assert _etiquetas("L1") == "SAP"


# ── La muestra ──────────────────────────────────────────────────────────────


def test_la_semana_sigue_donde_se_quedo_y_no_repite(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(muestra_tecnologias, "SEMANAS", 1)
    for i in range(12):
        # Dos contratos por órgano: solo cuenta uno.
        for j in range(2):
            _contrato(
                f"C{i}-{j}",
                f"Contrato {i}. Soporte de Salesforce. {_RELLENO * 50}",
                titulo="Soporte de Salesforce",
                organo=f"Órgano {i}",
                tecnologia="SALESFORCE",
            )
    leidos = _lector(monkeypatch, lambda tec, texto: tec == "SALESFORCE")
    turnos = iter([True] * 5 + [False])
    primera = muestra_tecnologias.ampliar(seguir=lambda: next(turnos), hoy=_HOY)
    assert (primera.casos, primera.completa) == (5, False)
    assert primera.corte is not None

    segunda = muestra_tecnologias.ampliar(seguir=lambda: True, hoy=_HOY)
    assert (segunda.casos, segunda.llevamos, segunda.completa) == (7, 12, True)
    assert len({t.split(".")[0] for t in leidos}) == len(leidos) == 12

    assert muestra_tecnologias.ampliar(seguir=lambda: True, hoy=_HOY).casos == 0
    (registro,) = registros.todos(registros.MUESTRA_TECNOLOGIAS, desde="2000-01-01")
    assert "C0" not in json.dumps(registro.datos), "se guardan recuentos, no contratos"


def test_el_control_que_falta_sale_de_los_organos_que_la_muestra_no_alcanza(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Al azar casi ningún contrato nombra a un fabricante: sin buscarlos no había veredicto."""
    monkeypatch.setattr(muestra_tecnologias, "SEMANAS", 1)
    monkeypatch.setattr(muestra_tecnologias, "CASOS", 4)
    monkeypatch.setattr(examen, "CONTROLES_POR_CLASE", 12)
    for i in range(20):
        _contrato(
            f"N{i}",
            f"Contrato N{i}. Soporte de Salesforce. {_RELLENO * 50}",
            titulo="Soporte de Salesforce",
            tecnologia="SALESFORCE",
        )
        # Ni el que no lo nombra en el pliego ni el que no lo nombra en el título.
        _contrato(
            f"P{i}",
            f"Contrato P{i}. Trabajos varios. {_RELLENO * 50}",
            titulo="Soporte de Salesforce",
            tecnologia="SALESFORCE",
        )
        _contrato(f"T{i}", f"Contrato T{i}. Salesforce. {_RELLENO * 50}", tecnologia="SALESFORCE")
        # El que nombra no está entre los primeros de su órgano: hay que ir a por él.
        for j in range(8):
            _contrato(f"N{i}-{j}", f"Limpieza. {_RELLENO * 50}", organo=f"Órgano de N{i}")
    leidos = _lector(monkeypatch, lambda tec, texto: tec == "SALESFORCE")

    primera = muestra_tecnologias.ampliar(seguir=lambda: len(leidos) < 6, hoy=_HOY)
    assert (primera.casos, primera.completa) == (4, False)
    segunda = muestra_tecnologias.ampliar(seguir=lambda: True, hoy=_HOY)
    assert (segunda.casos, segunda.completa) == (0, True)

    control = muestra_tecnologias.ventana().controles[_CLAVE]["nombrada"]
    assert (control.leidos, control.con_consenso, control.aciertos) == (12, 12, 12)
    # Un voto por órgano, y los del control no cuentan como muestra.
    assert len({t.split(".")[0] for t in leidos}) == len(leidos)
    assert all("Contrato N" in t for t in leidos[4:])
    (registro,) = registros.todos(registros.MUESTRA_TECNOLOGIAS)
    assert registro.datos["casos"] == 4
    assert registro.datos["control"]["ajena"][0] == 4
    assert sum(n for _, n in registro.datos["etiquetas"].values()) == 4
    assert muestra_tecnologias.ampliar(seguir=lambda: True, hoy=_HOY).controles == 0

    # Si la muestra se reanuda desde más atrás, no vuelve a los que ya leyó para el control.
    monkeypatch.setattr(muestra_tecnologias, "CASOS", 8)
    muestra_tecnologias._guardar(
        registro.periodo, muestra_tecnologias.Recuento(**registro.datos), ok=False
    )
    assert muestra_tecnologias.ampliar(seguir=lambda: True, hoy=_HOY).casos > 0
    assert len({t.split(".")[0] for t in leidos}) == len(leidos)


def test_no_se_pregunta_por_un_pliego_mal_extraido(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(muestra_tecnologias, "SEMANAS", 1)
    _contrato("ROTO", "xq zrt Salesforce " * 400, tecnologia="SALESFORCE")
    leidos = _lector(monkeypatch, lambda tec, texto: False)
    assert muestra_tecnologias.ampliar(seguir=lambda: True, hoy=_HOY).completa
    assert leidos == []


def test_si_la_pareja_suspende_prueba_otra_y_solo_despues_avisa(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(muestra_tecnologias, "SEMANAS", 1)
    for i in range(45):
        _contrato(
            f"C{i}",
            f"Soporte de Salesforce. {_RELLENO * 50}",
            titulo="Soporte de Salesforce",
            tecnologia="SALESFORCE",
        )
    parejas = [_PAREJA, ("casa-c/tres", "casa-d/cuatro")]
    monkeypatch.setattr(
        examen.modelos_llm,
        "lectores",
        lambda salvo=(): next((p for p in parejas if frozenset(p) not in salvo), None),
    )
    monkeypatch.setattr(examen, "parejas_aptas", lambda filas: ["|".join(p) for p in parejas])
    monkeypatch.setattr(examen.Lector, "control", lambda self, hechos: None)
    acierta: set[str] = set()
    monkeypatch.setattr(
        lectura_pliego,
        "leer_tecnologias",
        lambda texto, tecs, *, model: {
            t: model in acierta and t.lower() in texto.lower() for t in tecs
        },
    )

    def _noche() -> muestra_tecnologias.Pasada:
        return muestra_tecnologias.ampliar(seguir=lambda: True, hoy=_HOY)

    primera = _noche()
    assert (primera.lectores, primera.completa, primera.avisar) == (_CLAVE, True, False)
    assert _pasada()["apagadas"] == []
    # La otra lee la misma semana desde el principio, y también suspende: no quedan más.
    segunda = _noche()
    assert (segunda.lectores, segunda.casos, segunda.avisar) == ("|".join(parejas[1]), 45, False)
    assert _noche().avisar

    parejas.append(("casa-e/cinco", "casa-f/seis"))
    acierta.update(parejas[2])
    assert _noche().completa
    assert muestra_tecnologias.ventana().aptos == ["|".join(parejas[2])]
    assert (_noche().casos, _noche().avisar) == (0, False)


def test_una_semana_casi_vacia_no_cuenta(monkeypatch: pytest.MonkeyPatch) -> None:
    _votos(casos=muestra_tecnologias.MIN_CASOS - 1)
    (precision, _sap) = _etiquetas_tecnologia(datetime.now(UTC))
    assert not precision.cumple
    assert f"{muestra_tecnologias.MIN_CASOS - 1} contratos" in precision.nota
    _votos(casos=muestra_tecnologias.MIN_CASOS)
    (precision, _sap) = _etiquetas_tecnologia(datetime.now(UTC))
    assert precision.cumple


def test_no_se_pregunta_por_lo_que_no_se_ensena(monkeypatch: pytest.MonkeyPatch) -> None:
    """Con tantas tecnologías nombradas no caben todas: de esas no hay un «no»."""
    monkeypatch.setattr(muestra_tecnologias, "SEMANAS", 1)
    lejos = _RELLENO * 4
    vocabulario = muestra_tecnologias.Vocabulario()
    marcas = sorted(muestra_tecnologias.TECH_DEFINICIONES.keys() & vocabulario.patrones.keys())
    nombradas = "".join(f"{lejos}{k}. " for t in marcas for k in vocabulario.palabras[t][:3])
    _contrato("L1", f"Objeto del contrato. {_RELLENO * 60}{nombradas}")
    _run_tech_signal_phase(licitacion_ids=["L1"])
    preguntadas: list[str] = []

    def _dice_no(tec: str, texto: str) -> bool:
        patron = vocabulario.patrones[tec]
        assert patron.search(texto) or not patron.search(nombradas), tec
        preguntadas.append(tec)
        return False

    _lector(monkeypatch, _dice_no)
    assert muestra_tecnologias.ampliar(seguir=lambda: True, hoy=_HOY).casos == 1
    (registro,) = registros.todos(registros.MUESTRA_TECNOLOGIAS)
    votadas = {clave.split("|")[0] for clave in registro.datos["pliego"]}
    assert votadas == set(registro.datos["etiquetas"]) <= set(preguntadas)
    assert 0 < len(votadas) < len((_etiquetas("L1") or "").split(","))


def test_lo_que_reviso_una_persona_vale_mas_que_los_lectores() -> None:
    caso = muestra_tecnologias.Caso(
        fuentes={"SAP": ["pliego"]}, terminos={("pliego", "SAP"): ["fiori"]}, control={}
    )
    recuento = muestra_tecnologias.Recuento()
    recuento.anotar(caso, {"SAP": False})
    recuento.anotar(caso, {"SAP": False}, humana="SAP,ERP")
    recuento.anotar(caso, {"SAP": None})
    assert recuento.pliego == {"SAP|fiori": [1, 2]}
    assert (recuento.fuentes, recuento.dudosas) == ({"pliego": [1, 2]}, 1)


def test_un_si_sin_cita_del_pliego_no_vale(monkeypatch: pytest.MonkeyPatch) -> None:
    respuesta = {
        "tecnologias": [
            {"tecnologia": "SAP", "forma_parte": True, "cita": "módulos de SAP en uso"},
            {"tecnologia": "ORACLE", "forma_parte": True, "cita": "base de datos Oracle"},
            {"tecnologia": "IBM", "forma_parte": False, "cita": None},
        ]
    }
    monkeypatch.setattr(
        lectura_pliego, "stream_llm_response", lambda **_: iter([json.dumps(respuesta)])
    )
    dicho = lectura_pliego.leer_tecnologias(
        "Mantenimiento de los módulos de SAP en uso.",
        ["SAP", "ORACLE", "IBM", "INFOR"],
        model="casa-a/uno",
    )
    assert dicho == {"SAP": True, "ORACLE": None, "IBM": False, "INFOR": None}


def test_los_lectores_ven_lo_que_puso_la_etiqueta() -> None:
    lejos = "Objeto del contrato. " + _RELLENO * 200 + "Formato de Fiori en el anexo."
    pagina: Any = {"texto": lejos, "tipo": "technical"}
    patron = dicc.patrones()["SAP"]
    texto = lectura_pliego.texto_con_menciones([pagina], [patron])
    assert "Formato de Fiori" in texto
    assert len(texto) <= 7_500 < len(lejos)


def test_los_lectores_ven_la_palabra_que_se_juzga(monkeypatch: pytest.MonkeyPatch) -> None:
    """Fiori sale después de tres menciones de SAP: juzgarla por ellas no dice nada de ella."""
    monkeypatch.setattr(muestra_tecnologias, "SEMANAS", 1)
    lejos = _RELLENO * 8
    _contrato("L1", f"Objeto. {_RELLENO * 60}{f'{lejos}SAP. ' * 3}{lejos}El formato de Fiori.")
    _run_tech_signal_phase(licitacion_ids=["L1"])
    leido = _lector(monkeypatch, lambda tec, texto: False)
    assert muestra_tecnologias.ampliar(seguir=lambda: True, hoy=_HOY).casos == 1
    assert "formato de Fiori" in leido[0]
    (registro,) = registros.todos(registros.MUESTRA_TECNOLOGIAS)
    assert registro.datos["pliego"] == {"SAP|sap": [0, 1], "SAP|fiori": [0, 1]}


# ── SAP sin que nadie lo nombre ─────────────────────────────────────────────

_SIN_SAP = _RELLENO * 50
#: Lo único que se extrae de un escaneado que se firmó después.
_PIE = (
    "Documento firmado electrónicamente. Puede verificar su autenticidad en la sede electrónica "
    "del Ayuntamiento con el código seguro de verificación indicado. Página"
)


@pytest.mark.parametrize(
    ("contrato", "queda"),
    [
        ({"pliego": _SIN_SAP}, None),
        # Lo nombra el pliego, el anuncio, o de una forma que el diccionario no trae.
        ({"pliego": f"{_SIN_SAP} Módulos de SAP."}, "SAP"),
        ({"pliego": f"{_SIN_SAP} Desarrollo en ABAP."}, "SAP"),
        ({"pliego": f"{_SIN_SAP} Cliente SAPGUI."}, "SAP"),
        ({"pliego": _SIN_SAP, "titulo": "Licencias SAP"}, "SAP"),
        # En duda no se toca: sin pliego, a medias, escaneado, en blanco, corto o ilegible.
        ({}, "SAP"),
        ({"otro_documento": "pending"}, "SAP"),
        ({"pliego": _SIN_SAP, "otro_documento": "pending"}, "SAP"),
        ({"pliego": _SIN_SAP, "otro_documento": "sin_texto"}, "SAP"),
        ({"pliego": _SIN_SAP, "ocr": True}, "SAP"),
        ({"pliego": [_SIN_SAP, " \n"]}, "SAP"),
        ({"pliego": _RELLENO}, "SAP"),
        ({"pliego": "xq zrt kwp " * 900}, "SAP"),
        # Escaneado con un pie de firma, entero o a trozos.
        ({"pliego": [f"{_PIE} {n}" for n in range(1, 41)]}, "SAP"),
        ({"pliego": [_SIN_SAP, f"{_PIE} 2", f"{_PIE} 3"]}, "SAP"),
        # Un documento bueno no avala a otro.
        ({"pliego": _SIN_SAP, "administrativo": _SIN_SAP}, None),
        ({"pliego": _RELLENO, "administrativo": _SIN_SAP}, "SAP"),
        ({"pliego": _SIN_SAP, "administrativo": [_PIE] * 3}, "SAP"),
        ({"pliego": _SIN_SAP, "administrativo": []}, "SAP"),
        # Un lote también es el anuncio.
        ({"pliego": _SIN_SAP, "lote": "Mantenimiento de SAP"}, "SAP"),
    ],
)
def test_sap_se_quita_solo_si_es_seguro_que_nadie_lo_nombra(
    monkeypatch: pytest.MonkeyPatch, contrato: dict[str, Any], queda: str | None
) -> None:
    from services.ml.classifier_training import precompute_ml_tecnologias

    # La etiqueta se puso antes de leer el pliego.
    _contrato("L1", **contrato)
    with connect() as c:
        c.execute(
            "INSERT INTO licitacion_tecnologia_score VALUES "
            "('L1', 'SAP', 0.9, 0.6, '2026-01-01T00:00:00+00:00')"
        )
    assert _etiquetas("L1") == "SAP"
    _clasificador(monkeypatch, {"SAP": 0.9})

    assert sap_sin_mencion.quitar() == (queda is None)
    assert _etiquetas("L1") == queda
    # Volver a puntuar no la repone, y sin nada que quitar no se toca nada.
    precompute_ml_tecnologias(licitacion_ids=["L1"])
    assert _etiquetas("L1") == queda
    assert sap_sin_mencion.quitar() == 0


def test_sap_tampoco_vuelve_por_lo_que_dijo_un_modelo(monkeypatch: pytest.MonkeyPatch) -> None:
    _clasificador(monkeypatch, {"SAP": 0.9, "ERP": 0.9})
    _contrato("L1", _SIN_SAP)
    TecnologiaPliegoRepository().upsert_signals(
        "L1",
        method="llm_metadata",
        signal_version="v/m",
        scores={t: TechSignal(score=0.9, evidence=[]) for t in ("SAP", "ERP")},
    )
    tech_signal.merge_doc_signals(licitacion_ids=["L1"])
    assert _etiquetas("L1") == "ERP,SAP"
    assert sap_sin_mencion.quitar() == 1
    tech_signal.merge_doc_signals()
    assert _etiquetas("L1") == "ERP"


def test_sap_confirmado_por_una_persona_se_queda(monkeypatch: pytest.MonkeyPatch) -> None:
    from services.ml.classifier_training import precompute_ml_tecnologias

    _clasificador(monkeypatch, {"SAP": 0.9})
    _contrato("L1", _SIN_SAP)
    _confirma("L1", "SAP")
    precompute_ml_tecnologias(licitacion_ids=["L1"])
    assert sap_sin_mencion.quitar() == 0
    assert _etiquetas("L1") == "SAP"
