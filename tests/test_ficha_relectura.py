"""Las fichas «a revisar» y fallidas se releen solas; la calidad se mide cada semana (ADR-046)."""

from __future__ import annotations

import re
from datetime import UTC, datetime, timedelta
from types import ModuleType, SimpleNamespace
from typing import Any

import pytest

from config import settings
from db import registros_mantenimiento as registros
from db.repositories.tender_fact_sheets import FALLOS_DEL_PROVEEDOR, TenderFactSheetsRepository
from scheduler import worker
from scheduler.jobs import documentos_embeddings, informe_mensual
from scripts import releer_fichas
from services import calidad_fichas, jobs, modelos_llm
from services.modelos_llm import segundo_lector as _segundo_lector
from services.rag import fact_sheet
from shared.tender_facts import TenderFactSheet

_AHORA = datetime.now(UTC)


@pytest.fixture
def bd(tmp_db: Any) -> ModuleType:
    return tmp_db[0]


def _expediente(bd: ModuleType, id_externo: str, *, cierra_en: int, estado: str = "PUB") -> None:
    with bd.connect() as c:
        c.execute(
            "INSERT INTO licitaciones (id_externo, titulo, cpv, fuente, estado, fecha_limite, "
            "fecha_extraccion) VALUES (%s, 'Contrato', '72000000', 'placsp', %s, %s, %s)",
            (
                id_externo,
                estado,
                (_AHORA + timedelta(days=cierra_en)).isoformat(),
                _AHORA.isoformat(),
            ),
        )
        doc = c.execute(
            "INSERT INTO documentos (licitacion_id, tipo, uri, status) "
            "VALUES (%s, 'legal', %s, 'extracted') RETURNING id",
            (id_externo, f"https://example.com/{id_externo}.pdf"),
        ).fetchone()
        c.execute(
            "INSERT INTO documento_pages (documento_id, page_number, texto, start_offset, "
            "end_offset) VALUES (%s, 1, 'Pliego', 0, 6)",
            (doc[0],),
        )


def _ficha(
    bd: ModuleType,
    id_externo: str,
    estado: str,
    *,
    hace: int = 10,
    error: str | None = None,
    facts: dict[str, Any] | None = None,
) -> None:
    TenderFactSheetsRepository().upsert(
        licitacion_id=id_externo,
        status=estado,
        extraction_version=fact_sheet.EXTRACTION_VERSION,
        model="nvidia/nemotron-a",
        facts=facts or ({} if estado != "failed" else None),
        field_count=1,
        evidence_count=1,
        error_detail=error,
    )
    with bd.connect() as c:
        c.execute(
            "UPDATE tender_fact_sheets SET updated_at = %s WHERE licitacion_id = %s",
            ((_AHORA - timedelta(days=hace)).isoformat(), id_externo),
        )


def _releer(dentro_de: int = 0) -> list[str]:
    ahora = datetime.now(UTC) + timedelta(days=dentro_de)
    return TenderFactSheetsRepository().list_relecturas(limit=20, ahora=ahora)


def test_se_releen_las_abiertas_por_fecha_de_cierre(bd: ModuleType) -> None:
    casos = {
        "cierra-tarde": (30, "needs_review", None),
        "cierra-ya": (2, "failed", "El LLM no devolvió un objeto JSON"),
        "buena": (1, "extracted", None),
        "escaneada": (1, "failed", "No hay texto por página disponible para extraer la ficha"),
        "vencida": (-5, "needs_review", None),
    }
    for id_externo, (dias, estado, error) in casos.items():
        _expediente(bd, id_externo, cierra_en=dias)
        _ficha(bd, id_externo, estado, error=error)
    assert _releer() == ["cierra-ya", "cierra-tarde"]


def test_una_vencida_se_relee_solo_si_alguien_la_abre(bd: ModuleType) -> None:
    for id_externo in ("abierta-en-pantalla", "olvidada"):
        _expediente(bd, id_externo, cierra_en=-40)
        _ficha(bd, id_externo, "needs_review")
    _expediente(bd, "en-plazo", cierra_en=20)
    _ficha(bd, "en-plazo", "needs_review")
    ficha = fact_sheet.abrir_fact_sheet("abierta-en-pantalla")
    assert ficha is not None
    assert ficha.status == "extracted", "`needs_review` ya no sale de la API"
    assert _releer() == ["en-plazo", "abierta-en-pantalla"]


def test_tres_relecturas_fallidas_y_se_deja(bd: ModuleType) -> None:
    """El fallo no pisa la ficha que había, pero cuenta: si no, volvería cada noche."""
    _expediente(bd, "terca", cierra_en=20)
    _ficha(bd, "terca", "needs_review")
    assert _releer() == ["terca"]
    for _ in range(3):
        assert _releer(dentro_de=4) == ["terca"]
        _ficha(bd, "terca", "failed", error="El LLM no devolvió un objeto JSON")
        assert _releer() == [], "no ocupa el lote de cada noche"
    assert _releer(dentro_de=4) == []
    guardada = TenderFactSheetsRepository().get("terca")
    assert guardada is not None and guardada["status"] == "needs_review"


@pytest.mark.parametrize("estado", ["needs_review", "failed"])
@pytest.mark.parametrize("error", FALLOS_DEL_PROVEEDOR)
def test_los_fallos_del_proveedor_no_agotan_las_relecturas(
    bd: ModuleType, estado: str, error: str
) -> None:
    _expediente(bd, "sin-suerte", cierra_en=20)
    _ficha(bd, "sin-suerte", estado, error=error if estado == "failed" else None)
    for _ in range(4):
        _ficha(bd, "sin-suerte", "failed", error=f"{error}: x")
    assert _releer() == []
    assert _releer(dentro_de=4) == ["sin-suerte"]


def test_una_buena_que_no_se_deja_mejorar_no_vuelve_cada_noche(bd: ModuleType) -> None:
    """Con una versión nueva del extractor, tres lecturas peores que la guardada bastan."""
    _expediente(bd, "buena", cierra_en=20)
    _ficha(bd, "buena", "extracted")
    repo = TenderFactSheetsRepository()

    def _pendientes(dentro_de: int = 0) -> list[str]:
        ahora = datetime.now(UTC) + timedelta(days=dentro_de)
        return repo.list_pending_licitaciones(extraction_version="nueva", ahora=ahora)

    assert _pendientes() == ["buena"], "la primera lectura con la pregunta nueva no espera"
    _ficha(bd, "buena", "failed", error=f"{FALLOS_DEL_PROVEEDOR[-1]}: no cuenta como intento")
    for _ in range(3):
        assert _pendientes() == [], "tampoco se repite cada noche"
        assert _pendientes(dentro_de=8) == ["buena"]
        _ficha(bd, "buena", "failed", error="La lectura nueva no casa con la guardada")
    assert _pendientes(dentro_de=8) == []
    with bd.connect() as c:
        c.execute("UPDATE documentos SET retirado_at = now() WHERE licitacion_id = 'buena'")
        c.execute(
            "INSERT INTO documentos (licitacion_id, tipo, uri, status) "
            "VALUES ('buena', 'legal', 'https://example.com/nuevo.pdf', 'extracted')"
        )
        c.execute(
            "INSERT INTO documento_pages (documento_id, page_number, texto, start_offset, "
            "end_offset) SELECT id, 1, 'Pliego', 0, 6 FROM documentos WHERE uri LIKE '%%nuevo.pdf'"
        )
    assert _pendientes() == ["buena"]


def test_abrir_una_vencida_la_relee_una_sola_vez(bd: ModuleType) -> None:
    """También si sigue «a revisar»: antes volvía cada tres días para siempre."""
    _expediente(bd, "vencida", cierra_en=-40)
    for guardado in ("needs_review", "failed"):
        _ficha(bd, "vencida", "needs_review")
        fact_sheet.abrir_fact_sheet("vencida")
        assert _releer(dentro_de=4) == ["vencida"]
        _ficha(bd, "vencida", guardado, error="x" if guardado == "failed" else None)
        assert _releer(dentro_de=4) == []


def test_guardarla_a_revisar_no_borra_los_fallos_anteriores(bd: ModuleType) -> None:
    _expediente(bd, "a-medias", cierra_en=20)
    _ficha(bd, "a-medias", "needs_review")
    for estado in ("failed", "failed", "needs_review", "failed"):
        assert _releer(dentro_de=4) == ["a-medias"]
        _ficha(bd, "a-medias", estado, error="JSON roto" if estado == "failed" else None)
    assert _releer(dentro_de=4) == []


def test_un_fallo_reciente_espera_unos_dias(bd: ModuleType) -> None:
    _expediente(bd, "ayer", cierra_en=20)
    _ficha(bd, "ayer", "failed", hace=1, error="El LLM no devolvió un objeto JSON")
    assert _releer() == []


@pytest.fixture
def lote(bd: ModuleType, monkeypatch: pytest.MonkeyPatch) -> SimpleNamespace:
    """El lote nocturno con una IA que lo lee todo bien; ``gastado`` es lo del mes."""
    estado = SimpleNamespace(gastado=0.0, por_ficha=0.0, redis=True)
    monkeypatch.setattr(settings, "PLIEGO_FACTS_HILOS", 1)

    def _relee(id_externo: str, **_: object) -> Any:
        _ficha(bd, id_externo, "extracted", hace=0)
        estado.gastado += estado.por_ficha
        return fact_sheet.get_fact_sheet(id_externo)

    monkeypatch.setattr(settings, "PLIEGO_FACTS_ENABLED", True)
    monkeypatch.setattr(settings, "LLM_BUDGET_USD_MONTHLY", 100.0)
    monkeypatch.setattr(fact_sheet, "extract_fact_sheet", _relee)
    monkeypatch.setattr("services.tech_signal.ingest_llm_technologies", lambda *_a, **_k: None)
    guardia = SimpleNamespace(
        check=lambda: None,
        spent=lambda ventana: estado.gastado if ventana == "monthly" else 0.0,
        compartido=lambda: estado.redis,
    )
    monkeypatch.setattr("llm.budget.get_budget_guard", lambda: guardia)
    monkeypatch.setattr("services.modelos_llm.segundo_lector", lambda _tarea, _primero: "otro")
    return estado


def test_simulacro_el_lote_arregla_solo_una_ficha_a_revisar(bd: ModuleType, lote: Any) -> None:
    """Se siembra la ficha dudosa y una noche después está bien y no vuelve."""
    _expediente(bd, "dudosa", cierra_en=20)
    _ficha(bd, "dudosa", "needs_review")
    assert documentos_embeddings._run_relectura_phase({"procesadas": 3})["procesadas"] == 1
    assert _releer(dentro_de=4) == []


def test_la_relectura_para_al_gastar_medio_mes(bd: ModuleType, lote: Any) -> None:
    for i in range(3):
        _expediente(bd, f"dudosa-{i}", cierra_en=20)
        _ficha(bd, f"dudosa-{i}", "needs_review")
    lote.por_ficha = 30.0
    resumen = documentos_embeddings._run_relectura_phase({"procesadas": 3})
    assert (resumen["procesadas"], resumen["aplazados"]) == (2, 1)
    assert documentos_embeddings._run_relectura_phase({"procesadas": 3})["procesadas"] == 0


def test_sin_redis_no_se_relee(bd: ModuleType, lote: Any) -> None:
    """El tope de medio mes no frenaría nada: el gasto empieza de cero cada noche."""
    _expediente(bd, "dudosa", cierra_en=20)
    _ficha(bd, "dudosa", "needs_review")
    lote.redis = False
    resumen = documentos_embeddings._run_relectura_phase({"procesadas": 3})
    assert (resumen["procesadas"], resumen["aplazados"]) == (0, 1)


def test_sin_examen_de_modelos_no_se_relee(
    bd: ModuleType, lote: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Con ``llm_modelos`` vacía, como nace, no hay segundo lector que confirme lo dudoso."""
    _expediente(bd, "dudosa", cierra_en=20)
    _ficha(bd, "dudosa", "needs_review")
    monkeypatch.setattr("services.modelos_llm.segundo_lector", _segundo_lector)
    modelos_llm.olvidar()
    assert documentos_embeddings._run_relectura_phase({"procesadas": 3}) == {"omitida": 1}
    assert _releer() == ["dudosa"]


def test_la_relectura_es_la_ultima_fase(monkeypatch: pytest.MonkeyPatch) -> None:
    """Una ficha larga se pasa del tope de su fase: no puede dejar a otra sin turno."""
    orden: list[str] = []
    fases = [n for n in vars(documentos_embeddings) if re.fullmatch(r"_run_\w+_phase", n)]
    for fase in fases:
        monkeypatch.setattr(
            documentos_embeddings, fase, lambda *_a, _f=fase, **_k: orden.append(_f) or {}
        )
    monkeypatch.setattr(documentos_embeddings, "_abiertas_que_casan_reglas", list)
    documentos_embeddings.run()
    assert sorted(orden) == sorted(fases)
    assert orden[-1] == "_run_relectura_phase"


def test_con_el_proveedor_caido_no_se_gasta_en_releer() -> None:
    caida = {"procesadas": 0, "error": 1, "credencial_rechazada": "401"}
    assert documentos_embeddings._run_relectura_phase(caida) == {"omitida": 1}


# ── releer a mano las que no cuadran ────────────────────────────────────────


@pytest.fixture
def por_releer(bd: ModuleType, monkeypatch: pytest.MonkeyPatch) -> list[str]:
    """Cuatro que no cuadran y las que no toca releer; devuelve lo que se va leyendo."""
    monkeypatch.setattr(releer_fichas, "_DESDE_EL_CAMBIO", _AHORA - timedelta(days=1))
    dos_lotes = {"lots": [{"description": "L", "lot_number": n, "confidence": 1} for n in "12"]}
    casos: dict[str, tuple[int, dict[str, Any]]] = {
        "corta": (2, _hechos(60)),
        "sin-pesos": (3, {}),
        "pasada": (4, _hechos(60, 40, 40)),
        "a-medias": (5, _hechos(50, 35)),
        "cuadra": (1, _hechos(60, 40)),
        "con-lotes": (1, _hechos(60, 40, 60, 40) | dos_lotes),
        "vencida": (-5, _hechos(60)),
        "reciente": (1, _hechos(60)),
        "version-vieja": (1, _hechos(60)),
    }
    for id_externo, (dias, facts) in casos.items():
        _expediente(bd, id_externo, cierra_en=dias)
        _ficha(bd, id_externo, "extracted", hace=0 if id_externo == "reciente" else 10, facts=facts)
    with bd.connect() as c:
        c.execute(
            "UPDATE tender_fact_sheets SET extraction_version = 'v1' "
            "WHERE licitacion_id = 'version-vieja'"
        )
        # Ya falló otra noche: un fallo del proveedor ahora no la deja fuera.
        c.execute("UPDATE tender_fact_sheets SET attempts = 1 WHERE licitacion_id = 'pasada'")
    leidas: list[str] = []

    errores = {"sin-pesos": "JSON roto", "pasada": FALLOS_DEL_PROVEEDOR[3]}

    def _lee(id_externo: str, *, ultimo_intento: bool, **_: object) -> Any:
        leidas.append(id_externo)
        error = errores.get(id_externo)
        TenderFactSheetsRepository().upsert(
            licitacion_id=id_externo,
            status="failed" if error else "extracted",
            extraction_version=fact_sheet.EXTRACTION_VERSION,
            model="nvidia/nemotron-a",
            facts=None if error else _hechos(60, 40),
            field_count=1,
            evidence_count=1,
            error_detail=error,
            cuenta_intento=ultimo_intento,
        )
        if error:
            raise ValueError(error)
        return fact_sheet.get_fact_sheet(id_externo)

    monkeypatch.setattr(fact_sheet, "extract_fact_sheet", _lee)
    monkeypatch.setattr("services.tech_signal.ingest_llm_technologies", lambda *_a, **_k: None)
    return leidas


def _atender_la_cola(bd: ModuleType) -> None:
    with bd.connect() as c:
        c.execute("UPDATE jobs SET run_after = run_after - interval '1 day'")
    while jobs.procesar_uno("test"):
        pass


def _esperas(bd: ModuleType) -> list[int]:
    """Minutos que faltan para cada relectura en cola, en orden."""
    with bd.connect() as c:
        filas = c.execute("SELECT run_after - now() FROM jobs ORDER BY run_after").fetchall()
    return [round(f[0].total_seconds() / 60) for f in filas]


def _guardadas(bd: ModuleType) -> list[Any]:
    with bd.connect() as c:
        return c.execute("SELECT * FROM tender_fact_sheets ORDER BY licitacion_id").fetchall()


def test_sin_aplicar_cuenta_las_que_no_cuadran_y_no_toca_nada(
    bd: ModuleType, por_releer: list[str], capsys: pytest.CaptureFixture[str]
) -> None:
    antes = _guardadas(bd)
    assert releer_fichas.main([]) == 0
    salida = capsys.readouterr().out
    assert "Fichas por releer: 4, unos 0.05 USD" in salida
    assert re.findall(r"ANTES (\S+):", salida) == ["corta", "sin-pesos", "pasada", "a-medias"]
    assert (_esperas(bd), _guardadas(bd)) == ([], antes)


def test_releer_por_tandas_no_repite_ninguna_ni_pierde_la_que_falla(
    bd: ModuleType, por_releer: list[str], capsys: pytest.CaptureFixture[str]
) -> None:
    assert releer_fichas.main(["--aplicar", "--cuantas", "2"]) == 0
    assert "ANTES corta: [60.0 Precio]" in capsys.readouterr().out
    for _ in range(2):  # antes de que se lea ninguna: detrás de las primeras, y una vez
        assert releer_fichas.main(["--aplicar"]) == 0
    assert _esperas(bd) == [0, 5, 10, 15]
    assert (
        jobs.job_activo(
            jobs.TIPO_FICHA_PLIEGO, campo="licitacion_id", valor="corta", anticipadas=False
        )
        is None
    ), "mientras espera, «Extraer ficha» sigue disponible"

    _atender_la_cola(bd)
    assert por_releer == ["corta", "sin-pesos", "pasada", "a-medias"]
    for id_externo, pesos in {"sin-pesos": [], "pasada": [60, 40, 40]}.items():
        guardada = TenderFactSheetsRepository().get(id_externo)
        assert guardada is not None and guardada["status"] == "extracted"
        leidos = [c["weight_pct"] for c in guardada["facts"].get("award_criteria", [])]
        assert leidos == pesos, "un fallo deja la que había"

    capsys.readouterr()
    assert releer_fichas.main([]) == 0
    salida = capsys.readouterr().out
    assert "RELEÍDA corta: [60.0] → [60.0, 40.0]" in salida
    assert "2  menos de 90 → de 90 a 100" in salida
    assert "2  falló y se queda la que había" in salida
    assert "FALLÓ sin-pesos: JSON roto" in salida
    assert re.findall(r"ANTES (\S+):", salida) == ["pasada"], "la que el proveedor no contestó"


def test_quien_pide_una_ficha_pasa_delante_de_las_relecturas(
    bd: ModuleType, por_releer: list[str]
) -> None:
    """Aunque se hayan juntado varias vencidas, como tras una hora con la API parada."""
    releer_fichas.main(["--aplicar"])
    with bd.connect() as c:
        c.execute("UPDATE jobs SET run_after = run_after - interval '1 day'")
    pedida = jobs.enqueue(jobs.TIPO_FICHA_PLIEGO, {"licitacion_id": "cuadra", "model": "m"})
    job = jobs.claim("test")
    assert job is not None and job.id == pedida


def test_un_despliegue_a_media_lectura_no_la_pierde_ni_la_repite(
    bd: ModuleType, por_releer: list[str]
) -> None:
    releer_fichas.main(["--aplicar", "--cuantas", "1"])
    assert jobs.claim("muere-antes-de-leer") is not None
    jobs.reclamar_caducados(ttl_segundos=0)
    job = jobs.claim("muere-sin-cerrar")
    assert job is not None
    worker.ejecutar_ficha_pliego(job)
    jobs.reclamar_caducados(ttl_segundos=0)
    _atender_la_cola(bd)
    assert por_releer == ["corta"]


def test_la_relectura_para_con_medio_mes_gastado(
    bd: ModuleType, por_releer: list[str], lote: Any, capsys: pytest.CaptureFixture[str]
) -> None:
    lote.gastado = 50.0
    releer_fichas.main(["--aplicar", "--cuantas", "1"])
    _atender_la_cola(bd)
    assert por_releer == []
    capsys.readouterr()
    releer_fichas.main([])
    assert "ANTES corta" in capsys.readouterr().out, "se puede volver a pedir"


# ── la medida semanal ───────────────────────────────────────────────────────


def _hechos(*pesos: float) -> dict[str, Any]:
    criterios = [
        {
            "name": "Precio" if i == 0 else f"Calidad {i}",
            "description": "Criterio",
            "criterion_type": "price" if i == 0 else "judgement",
            "weight_pct": peso,
            "confidence": 0.9,
        }
        for i, peso in enumerate(pesos)
    ]
    return TenderFactSheet.model_validate({"award_criteria": criterios}).model_dump(mode="json")


def _publicar(bd: ModuleType, id_externo: str, *pesos: float) -> None:
    with bd.connect() as c:
        for orden, peso in enumerate(pesos, 1):
            c.execute(
                "INSERT INTO licitacion_criterios_adjudicacion "
                "(licitacion_id, orden, descripcion, peso, peso_pct, es_precio, fecha_extraccion) "
                "VALUES (%s, %s, %s, %s, %s, %s, '2026-12-30')",
                (id_externo, orden, "Precio" if orden == 1 else "Memoria", peso, peso, orden == 1),
            )


def _precios(id_externo: str) -> list[float | None]:
    ficha = fact_sheet.get_fact_sheet(id_externo)
    assert ficha is not None and ficha.facts is not None
    return [c.weight_pct for c in ficha.facts.award_criteria if c.criterion_type == "price"]


def test_la_medida_semanal_cuenta_pesos_y_solo_anota_lo_que_contradice(bd: ModuleType) -> None:
    for id_externo, leidos in {"bien": (60, 40), "mal": (45, 40), "sin-anuncio": (50, 50)}.items():
        _expediente(bd, id_externo, cierra_en=20)
        _ficha(bd, id_externo, "extracted", facts=_hechos(*leidos))
        if id_externo != "sin-anuncio":
            _publicar(bd, id_externo, 60, 40)

    datos = calidad_fichas.revisar(_AHORA)
    assert datos is not None
    assert (datos["medida"], datos["comparadas"]) == (75.0, 2)
    assert datos["por_lector"] == {f"{fact_sheet.EXTRACTION_VERSION} · nvidia/nemotron-a": 75.0}
    assert datos["contradichos"] == 1
    assert datos["contradicciones"] == [
        {"expediente": "mal", "familia": "award_criteria", "leido": "Precio: 45 %"}
    ]
    guardada = TenderFactSheetsRepository().get("mal")
    assert guardada is not None
    assert [c["weight_pct"] for c in guardada["facts"]["award_criteria"]] == [45, 40]
    assert _precios("mal") == [], "lo quita la lectura"

    with bd.connect() as c:
        c.execute(
            "UPDATE licitacion_criterios_adjudicacion SET peso_pct = 45 "
            "WHERE licitacion_id = 'mal' AND es_precio"
        )
    assert _precios("mal") == [45], "si el órgano rectifica, el hecho vuelve"

    assert calidad_fichas.revisar(_AHORA + timedelta(days=6)) is None, "una vez por semana"
    assert calidad_fichas.revisar(_AHORA + timedelta(days=8)) is not None


def test_si_la_calidad_baja_queda_anotado(bd: ModuleType) -> None:
    registros.registrar(registros.CALIDAD_FICHAS, "2020-W01", ok=True, datos={"medida": 95.0})
    _expediente(bd, "floja", cierra_en=20)
    _ficha(bd, "floja", "extracted", facts=_hechos(60, 10))
    _publicar(bd, "floja", 60, 40)
    calidad_fichas.revisar(_AHORA + timedelta(days=8))
    ultimo = registros.ultimo(registros.CALIDAD_FICHAS)
    assert ultimo is not None
    assert (ultimo.ok, ultimo.datos["medida"]) == (False, 50.0)
    (linea,) = informe_mensual._fichas()
    assert (linea.valor, linea.cumple) == (50.0, False)
    assert "1 fichas con pesos oficiales" in linea.nota
